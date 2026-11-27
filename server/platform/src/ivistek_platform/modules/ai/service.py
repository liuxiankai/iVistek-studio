"""Durable single-worker tasks, explicit retries, transactional human review."""

import hashlib
import json
import logging
import sqlite3
import threading
from uuid import uuid4

from ..annotations.assistance import overlap
from ..annotations.service import AnnotationInput, Annotations, Box
from ..projects.models import BusinessError, now
from ..projects.repository import require_project
from .models import JobInput, ReviewInput, Settings
from .provider import CompatibleProvider, Provider, image_bytes
from .resources import Resources

logger = logging.getLogger(__name__)


class AIAssistance:
    def __init__(self, resources: Resources, provider: Provider | None = None) -> None:
        self.resources, self.db = resources, resources.db
        self.provider = provider or CompatibleProvider()
        self.stop = threading.Event()
        self.wake = threading.Event()
        self.thread: threading.Thread | None = None

    def policy(self, project: str) -> dict:
        with self.db.connect() as connection:
            require_project(connection, project)
            row = connection.execute(
                "SELECT allowed FROM ai_project_policy WHERE project_id=?", (project,)
            ).fetchone()
            return {"allowed": bool(row and row[0])}

    def set_policy(self, project: str, allowed: bool) -> dict:
        with self.db.connect(write=True) as connection:
            require_project(connection, project, editable=True)
            connection.execute(
                "INSERT INTO ai_project_policy VALUES (?,?) ON CONFLICT(project_id) DO UPDATE SET allowed=excluded.allowed",
                (project, int(allowed)),
            )
            if not allowed:
                jobs = connection.execute(
                    "SELECT id FROM ai_jobs WHERE project_id=? AND state IN ('queued','running')",
                    (project,),
                ).fetchall()
                for job in jobs:
                    self.cancel_in(connection, job[0])
        self.wake.set()
        return {"allowed": allowed}

    def create(self, project: str, values: JobInput) -> dict:
        digest = hashlib.sha256(values.model_dump_json().encode()).hexdigest()
        with self.db.connect(write=True) as connection:
            require_project(connection, project, editable=True)
            previous = connection.execute(
                "SELECT id,request_hash FROM ai_jobs WHERE project_id=? AND request_id=?",
                (project, values.request_id.hex),
            ).fetchone()
            if previous:
                if previous["request_hash"] != digest:
                    raise BusinessError(409, "任务请求编号已用于不同内容")
                return {"id": previous["id"]}
            policy = connection.execute(
                "SELECT allowed FROM ai_project_policy WHERE project_id=?", (project,)
            ).fetchone()
            if not policy or not policy[0]:
                raise BusinessError(409, "请先允许本项目向所配置 AI 服务发送图片和类别样例")
            settings = self.resources.settings(connection)
            if not settings.enabled or settings.revision != values.settings_revision:
                raise BusinessError(409, "AI 服务未启用或配置已变化，请重新载入")
            if (
                connection.execute(
                    "SELECT count(*) FROM ai_jobs WHERE state IN ('queued','running')"
                ).fetchone()[0]
                >= 10
            ):
                raise BusinessError(429, "AI 任务队列已满，请完成或取消后再提交")
            snapshot = {
                "settings": settings.model_dump(),
                "categories": self.resources.snapshot(
                    connection, project, [v.hex for v in values.category_ids]
                ),
            }
            identifier = uuid4().hex
            connection.execute(
                "INSERT INTO ai_jobs VALUES (?,?,?,?,?,'queued',?)",
                (identifier, project, values.request_id.hex, digest, json.dumps(snapshot), now()),
            )
            for image in values.image_ids:
                Annotations.require_image(connection, project, image.hex)
                revision = Annotations.document(connection, image.hex)["revision"]
                connection.execute(
                    "INSERT INTO ai_items(id,job_id,image_id,revision,state) VALUES (?,?,?,?,'queued')",
                    (uuid4().hex, identifier, image.hex, revision),
                )
                connection.execute(
                    "INSERT INTO image_references VALUES (?,'ai_assistance',?)",
                    (image.hex, identifier),
                )
        self.wake.set()
        return {"id": identifier}

    def list_jobs(self, project: str, image: str | None = None) -> list[dict]:
        with self.db.connect() as connection:
            require_project(connection, project)
            where = (
                " AND EXISTS(SELECT 1 FROM ai_items WHERE job_id=j.id AND image_id=?)"
                if image
                else ""
            )
            parameters = (project, image) if image else (project,)
            return [
                dict(r)
                for r in connection.execute(
                    "SELECT j.id,j.state,j.created_at,(SELECT count(*) FROM ai_items WHERE job_id=j.id) total,(SELECT count(*) FROM ai_items WHERE job_id=j.id AND state NOT IN ('queued','running')) completed FROM ai_jobs j WHERE j.project_id=?"
                    + where
                    + " ORDER BY created_at DESC LIMIT 50",
                    parameters,
                )
            ]

    def detail(self, project: str, job: str) -> dict:
        with self.db.connect() as connection:
            require_project(connection, project)
            row = connection.execute(
                "SELECT * FROM ai_jobs WHERE id=? AND project_id=?", (job, project)
            ).fetchone()
            if not row:
                raise BusinessError(404, "AI 任务不存在")
            snapshot = json.loads(row["snapshot_json"])
            stale_categories = []
            for category in snapshot["categories"]:
                current = connection.execute(
                    "SELECT c.name,c.description,coalesce(p.revision,0) revision FROM categories c LEFT JOIN ai_category_profiles p ON p.category_id=c.id WHERE c.id=? AND c.project_id=?",
                    (category["id"], project),
                ).fetchone()
                if not current or any(
                    current[key] != category[key] for key in ("name", "description", "revision")
                ):
                    stale_categories.append(category["name"])
            items = []
            for item in connection.execute(
                "SELECT i.*,m.filename,m.width,m.height FROM ai_items i JOIN images m ON m.id=i.image_id WHERE job_id=? ORDER BY i.rowid",
                (job,),
            ):
                items.append(
                    {
                        k: item[k]
                        for k in (
                            "id",
                            "image_id",
                            "revision",
                            "state",
                            "error",
                            "attempts",
                            "filename",
                            "width",
                            "height",
                        )
                    }
                    | {
                        "result": json.loads(item["result_json"]),
                        "reviewed": bool(item["review_json"]),
                    }
                )
            return {
                "id": row["id"],
                "state": row["state"],
                "created_at": row["created_at"],
                "model": snapshot["settings"]["model"],
                "stale_categories": stale_categories,
                "base_url": snapshot["settings"]["base_url"],
                "categories": [
                    {k: v for k, v in c.items() if k != "references"}
                    for c in snapshot["categories"]
                ],
                "items": items,
            }

    @staticmethod
    def cancel_in(connection: sqlite3.Connection, job: str) -> None:
        connection.execute(
            "UPDATE ai_jobs SET state='cancelled' WHERE id=? AND state IN ('queued','running')",
            (job,),
        )
        connection.execute(
            "UPDATE ai_items SET state='cancelled',error='任务已取消' WHERE job_id=? AND state='queued'",
            (job,),
        )
        # A running request owns its image until it has returned.
        connection.execute(
            "DELETE FROM image_references WHERE owner_type='ai_assistance' AND owner_id=? AND image_id NOT IN (SELECT image_id FROM ai_items WHERE job_id=? AND state='running')",
            (job, job),
        )

    def cancel(self, project: str, job: str) -> dict:
        self.detail(project, job)
        with self.db.connect(write=True) as connection:
            self.cancel_in(connection, job)
        return self.detail(project, job)

    def retry(self, project: str, job: str, item_id: str) -> dict:
        with self.db.connect(write=True) as connection:
            require_project(connection, project, editable=True)
            row = connection.execute(
                "SELECT i.*,j.snapshot_json FROM ai_items i JOIN ai_jobs j ON j.id=i.job_id WHERE i.id=? AND i.job_id=? AND j.project_id=?",
                (item_id, job, project),
            ).fetchone()
            if not row or row["state"] not in ("failed", "interrupted"):
                raise BusinessError(409, "只有失败或中断的图片可以重试")
            settings = self.resources.settings(connection)
            if (
                settings.revision != json.loads(row["snapshot_json"])["settings"]["revision"]
                or not settings.enabled
            ):
                raise BusinessError(409, "AI 配置已变化，请重新创建任务")
            policy = connection.execute(
                "SELECT allowed FROM ai_project_policy WHERE project_id=?", (project,)
            ).fetchone()
            if not policy or not policy[0]:
                raise BusinessError(409, "项目未允许 AI 图片发送")
            Annotations.require_image(connection, project, row["image_id"])
            connection.execute("UPDATE ai_items SET state='queued',error='' WHERE id=?", (item_id,))
            connection.execute("UPDATE ai_jobs SET state='queued' WHERE id=?", (job,))
            connection.execute(
                "INSERT OR IGNORE INTO image_references VALUES (?,'ai_assistance',?)",
                (row["image_id"], job),
            )
        self.wake.set()
        return self.detail(project, job)

    def review(self, project: str, job: str, item_id: str, values: ReviewInput) -> dict:
        with self.db.connect(write=True) as connection:
            require_project(connection, project, editable=True)
            row = connection.execute(
                "SELECT i.*,j.snapshot_json FROM ai_items i JOIN ai_jobs j ON j.id=i.job_id WHERE i.id=? AND i.job_id=? AND j.project_id=?",
                (item_id, job, project),
            ).fetchone()
            if not row or row["state"] != "succeeded":
                raise BusinessError(409, "尚无可审核的候选结果")
            receipt = values.model_dump_json()
            if row["review_json"]:
                if row["review_json"] != receipt:
                    raise BusinessError(409, "本次结果已经审核，请在标注页修改正式标注")
                return Annotations.document(connection, row["image_id"])
            Annotations.require_image(connection, project, row["image_id"])
            document = Annotations.document(connection, row["image_id"])
            if document["revision"] != values.revision:
                raise BusinessError(409, "标注已变化，请重新打开审核后对照当前标注")
            # Existing annotations are never edited through AI review. Incoming boxes
            # must retain candidate identity, while geometry/category may be corrected.
            candidate_ids = {b["id"] for b in json.loads(row["result_json"]).get("boxes", [])}
            if any(b.id.hex not in candidate_ids for b in values.boxes):
                raise BusinessError(422, "审核包含未知候选框")
            objects = document["objects"]
            assert isinstance(objects, list)
            existing = [Box.model_validate(b) for b in objects]
            categories = {
                r[0]
                for r in connection.execute(
                    "SELECT id FROM categories WHERE project_id=?", (project,)
                )
            }
            if any(b.category_id.hex not in categories for b in values.boxes):
                raise BusinessError(409, "候选类别已删除，请改为当前类别或拒绝该候选")
            merged = list(existing)
            for box in values.boxes:
                if not any(
                    box.category_id == b.category_id and overlap(box, b) >= 0.8 for b in merged
                ):
                    merged.append(box)
            if len(merged) > 2000:
                raise BusinessError(422, "目标数量超过图片上限")
            if len(merged) != len(existing):
                document = Annotations(self.db).save_in_connection(
                    connection,
                    project,
                    row["image_id"],
                    AnnotationInput(
                        revision=values.revision,
                        mutation_id=values.mutation_id,
                        state="completed",
                        objects=merged,
                    ),
                )
            connection.execute("UPDATE ai_items SET review_json=? WHERE id=?", (receipt, item_id))
            return document

    def recover(self) -> None:
        with self.db.connect(write=True) as connection:
            # Never automatically resend an in-flight request: remote billing is unknown.
            connection.execute(
                "UPDATE ai_items SET state='interrupted',error='服务重启中断，远端可能已计费；请检查后手动重试' WHERE state='running'"
            )
            connection.execute(
                "DELETE FROM image_references WHERE owner_type='ai_assistance' AND NOT EXISTS(SELECT 1 FROM ai_items WHERE job_id=owner_id AND ai_items.image_id=image_references.image_id AND state='queued')"
            )
            for row in connection.execute(
                "SELECT id FROM ai_jobs WHERE state IN ('queued','running')"
            ).fetchall():
                self.finish(connection, row[0])

    @staticmethod
    def finish(connection: sqlite3.Connection, job: str) -> None:
        states = [
            r[0] for r in connection.execute("SELECT state FROM ai_items WHERE job_id=?", (job,))
        ]
        if not any(s in ("queued", "running") for s in states):
            state = (
                "succeeded"
                if all(s == "succeeded" for s in states)
                else "partial"
                if "succeeded" in states
                else "failed"
            )
            connection.execute(
                "UPDATE ai_jobs SET state=? WHERE id=? AND state<>'cancelled'", (state, job)
            )

    def process_one(self) -> bool:
        with self.db.connect(write=True) as connection:
            row = connection.execute(
                "SELECT i.*,j.project_id,j.snapshot_json FROM ai_items i JOIN ai_jobs j ON j.id=i.job_id WHERE i.state='queued' AND j.state IN ('queued','running') ORDER BY j.created_at,i.rowid LIMIT 1"
            ).fetchone()
            if not row:
                return False
            connection.execute("UPDATE ai_items SET state='running' WHERE id=?", (row["id"],))
            connection.execute("UPDATE ai_jobs SET state='running' WHERE id=?", (row["job_id"],))
        result: dict = {}
        state, error = "succeeded", ""
        try:
            snapshot = json.loads(row["snapshot_json"])
            settings = Settings.model_validate(snapshot["settings"])
            with self.db.connect() as connection:
                require_project(connection, row["project_id"], editable=True)
                Annotations.require_image(connection, row["project_id"], row["image_id"])
                source = connection.execute(
                    "SELECT sha256 FROM images WHERE id=?", (row["image_id"],)
                ).fetchone()
            path = self.resources.files.original(row["image_id"])
            if path.stat().st_size > 25 * 1024**2:
                raise BusinessError(422, "图片超过 25 MB，请选择较小图片")
            raw = path.read_bytes()
            if hashlib.sha256(raw).hexdigest() != source[0]:
                raise BusinessError(409, "图片内容已变化，请检查原图")
            jpeg = image_bytes(raw)
            with self.db.connect(write=True) as connection:
                status = connection.execute(
                    "SELECT state FROM ai_jobs WHERE id=?", (row["job_id"],)
                ).fetchone()
                if self.stop.is_set() or not status or status[0] == "cancelled":
                    raise BusinessError(409, "任务已取消或服务正在停止")
                current = self.resources.settings(connection)
                if current.revision != settings.revision or not current.enabled:
                    raise BusinessError(409, "AI 配置已变化，请重新创建任务")
                # Count each attempt in a durable separate ledger, including retries.
                count = connection.execute(
                    "SELECT count(*) FROM ai_requests WHERE created_at>=?", (now()[:10],)
                ).fetchone()[0]
                if count >= settings.daily_requests:
                    raise BusinessError(
                        429, "已达到每日 AI 请求上限；失败请求也可能计费，请次日手动重试"
                    )
                key = self.resources.key(settings.base_url)
                connection.execute("INSERT INTO ai_requests VALUES (?,?)", (uuid4().hex, now()))
                connection.execute(
                    "UPDATE ai_items SET attempts=attempts+1,attempted_at=? WHERE id=?",
                    (now(), row["id"]),
                )
            prediction, usage = self.provider.predict(settings, key, snapshot["categories"], jpeg)
            ids = {c["id"] for c in snapshot["categories"]}
            if any(b.category_id.hex not in ids for b in prediction.boxes):
                raise BusinessError(502, "AI 返回了任务范围以外的类别，结果已拒绝")
            boxes: list[Box] = []
            for candidate in prediction.boxes:
                box = Box(id=uuid4(), **candidate.model_dump())
                if not any(
                    box.category_id == b.category_id and overlap(box, b) >= 0.8 for b in boxes
                ):
                    boxes.append(box)
            result = {
                "outcome": prediction.outcome,
                "note": prediction.note,
                "usage": usage,
                "boxes": [
                    b.model_dump(mode="json") | {"id": b.id.hex, "category_id": b.category_id.hex}
                    for b in boxes
                ],
            }
        except BusinessError as failure:
            state, error = "failed", failure.message
        except Exception:
            # Provider exceptions may contain credentials, response text or image data.
            state, error = "failed", "AI 处理失败，请检查服务和图片；原有标注未改变"
            logger.warning("AI item failed: %s", row["id"])
        with self.db.connect(write=True) as connection:
            status = connection.execute(
                "SELECT state FROM ai_jobs WHERE id=?", (row["job_id"],)
            ).fetchone()
            if status and status[0] == "cancelled":
                state, error, result = "cancelled", "任务已取消；已发送的请求仍可能计费", {}
            connection.execute(
                "UPDATE ai_items SET state=?,error=?,result_json=? WHERE id=?",
                (state, error, json.dumps(result), row["id"]),
            )
            connection.execute(
                "DELETE FROM image_references WHERE image_id=? AND owner_type='ai_assistance' AND owner_id=?",
                (row["image_id"], row["job_id"]),
            )
            self.finish(connection, row["job_id"])
        return True

    def start(self) -> None:
        self.recover()
        self.thread = threading.Thread(target=self.run, name="ai-assistance", daemon=True)
        self.thread.start()

    def run(self) -> None:
        while not self.stop.is_set():
            try:
                if self.process_one():
                    continue
            except Exception:
                logger.warning("AI queue temporarily unavailable")
                try:
                    self.recover()
                except Exception:
                    logger.warning("AI queue recovery will retry after storage becomes available")
            self.wake.wait(1)
            self.wake.clear()

    def close(self) -> None:
        self.stop.set()
        self.wake.set()
        if self.thread:
            self.thread.join(timeout=65)
