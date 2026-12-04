"""Human review queue; results remain frozen and current annotations retain their own revision."""

import json
import sqlite3
from typing import Literal
from uuid import UUID

from pydantic import Field

from ...infrastructure.database import Database
from ..annotations.service import Annotations, Box, box_contents
from ..datasets.models import SnapshotImage
from ..projects.models import BusinessError, Input, now
from ..projects.repository import require_project
from .comparison import NEW_ISSUES, PAIRED_RESULTS, require_model_pair
from .service import Validations

ReviewFilter = Literal["all", "pending", "resolved", "confirmed", "corrected"]


class ReviewAdd(Input):
    kind: Literal["problems", "false_positive", "false_negative"] = "problems"
    category: UUID | None = None
    image_id: UUID | None = None


class ReviewUpdate(Input):
    version: int = Field(ge=1)
    annotation_revision: int = Field(ge=0)
    status: Literal["pending", "confirmed", "corrected"]
    note: str = Field(default="", max_length=1000)


PENDING = "(q.status='pending' OR q.annotation_revision<>coalesce(a.revision,0))"
JOIN = " FROM validation_reviews q JOIN validation_runs r ON r.id=q.run_id JOIN validation_results v ON v.run_id=q.run_id AND v.image_id=q.image_id JOIN images i ON i.id=q.image_id LEFT JOIN annotations a ON a.image_id=i.id JOIN dataset_images d ON d.version_id=r.dataset_id AND d.image_id=i.id"
SELECT = "SELECT i.*,q.run_id,q.status AS review_status,q.annotation_revision AS reviewed_revision,q.note,q.version AS review_version,q.updated_at AS reviewed_at,r.name AS run_name,r.context_json,v.fp,v.fn,coalesce(a.revision,0) AS annotation_revision,coalesce(a.state,'unannotated') AS annotation_state,json_extract(d.snapshot_json,'$.revision') AS source_revision"


def review_item(row: sqlite3.Row) -> dict[str, object]:
    stale = (
        row["review_status"] != "pending" and row["reviewed_revision"] != row["annotation_revision"]
    )
    context = json.loads(row["context_json"])
    return {
        key: row[key]
        for key in (
            "id",
            "project_id",
            "filename",
            "width",
            "height",
            "batch_id",
            "size_bytes",
            "created_at",
            "annotation_state",
        )
    } | {
        "review": {
            "run_id": row["run_id"],
            "run_name": row["run_name"],
            "model_name": context["model_name"],
            "dataset_name": context["dataset_name"],
            "status": "pending" if stale else row["review_status"],
            "stale": stale,
            "version": row["review_version"],
            "annotation_revision": row["annotation_revision"],
            "source_revision": row["source_revision"],
            "note": row["note"],
            "fp": row["fp"],
            "fn": row["fn"],
            "updated_at": row["reviewed_at"],
        }
    }


class Reviews:
    def __init__(self, db: Database) -> None:
        self.db = db

    def add(self, project_id: str, run_id: str, values: ReviewAdd) -> dict[str, int]:
        with self.db.connect(write=True) as connection:
            require_project(connection, project_id, editable=True)
            run = Validations.require(connection, project_id, run_id)
            if run["state"] != "succeeded" or run["completed"] != run["total"]:
                raise BusinessError(409, "请等待验证成功结束后再加入复核")
            condition = {
                "problems": "(fp>0 OR fn>0)",
                "false_positive": "fp>0",
                "false_negative": "fn>0",
            }[values.kind]
            args: list[object] = [run_id]
            if values.category:
                category_condition = {
                    "problems": "(json_extract(c.value,'$.fp')>0 OR json_extract(c.value,'$.fn')>0)",
                    "false_positive": "json_extract(c.value,'$.fp')>0",
                    "false_negative": "json_extract(c.value,'$.fn')>0",
                }[values.kind]
                condition += f" AND EXISTS (SELECT 1 FROM json_each(result_json,'$.counts') c WHERE c.key=? AND {category_condition})"
                args.append(values.category.hex)
            if values.image_id:
                condition += " AND image_id=?"
                args.append(values.image_id.hex)
            images = connection.execute(
                f"SELECT image_id FROM validation_results WHERE run_id=? AND {condition} ORDER BY image_id",
                args,
            ).fetchall()
            if not images:
                raise BusinessError(409, "当前条件下没有可加入复核的问题图片")
            added = 0
            timestamp = now()
            for image in images:
                added += connection.execute(
                    "INSERT OR IGNORE INTO validation_reviews(run_id,image_id,status,created_at,updated_at) VALUES (?,?,'pending',?,?)",
                    (run_id, image[0], timestamp, timestamp),
                ).rowcount
            return {"added": added, "existing": len(images) - added, "total": len(images)}

    def add_new_issues(self, project_id: str, run_id: str, baseline_id: str) -> dict[str, int]:
        with self.db.connect(write=True) as connection:
            require_project(connection, project_id, editable=True)
            require_model_pair(connection, project_id, run_id, baseline_id)
            selection = "SELECT c.image_id" + PAIRED_RESULTS + " AND " + NEW_ISSUES
            pair = (run_id, baseline_id)
            totals = connection.execute(
                "SELECT count(*) AS total,count(*) FILTER (WHERE i.deleted_at IS NULL) AS active "
                f"FROM images i WHERE i.id IN ({selection})",
                pair,
            ).fetchone()
            stamp = now()
            added = connection.execute(
                """INSERT INTO validation_reviews(run_id,image_id,status,created_at,updated_at)
                   SELECT ?,i.id,'pending',?,? FROM images i WHERE i.deleted_at IS NULL """
                f"AND i.id IN ({selection}) ON CONFLICT(run_id,image_id) DO NOTHING",
                (run_id, stamp, stamp, *pair),
            ).rowcount
            return {
                "added": added,
                "existing": totals["active"] - added,
                "trashed": totals["total"] - totals["active"],
                "total": totals["total"],
            }

    def list(
        self,
        project_id: str,
        page: int,
        status: ReviewFilter,
        run_id: str | None,
        search: str,
        focus: str | None = None,
        page_size: int = 48,
        new_issues_baseline: str | None = None,
    ) -> dict[str, object]:
        with self.db.connect() as connection:
            require_project(connection, project_id)
            args: list[object] = [project_id]
            baseline_name = None
            where = " WHERE r.project_id=? AND i.deleted_at IS NULL"
            if new_issues_baseline:
                if not run_id:
                    raise BusinessError(422, "查看新增问题需要指定当前验证记录")
                _, baseline = require_model_pair(
                    connection, project_id, run_id, new_issues_baseline
                )
                baseline_name = baseline["name"]
                where += (
                    " AND q.image_id IN (SELECT c.image_id"
                    + PAIRED_RESULTS
                    + " AND "
                    + NEW_ISSUES
                    + ")"
                )
                args.extend((run_id, new_issues_baseline))
            elif run_id:
                Validations.require(connection, project_id, run_id)
            if run_id:
                where += " AND q.run_id=?"
                args.append(run_id)
            if search:
                where += " AND instr(lower(i.filename),lower(?))>0"
                args.append(search)
            totals = connection.execute(
                f"SELECT count(*) AS total,count(*) FILTER (WHERE {PENDING}) AS pending, "
                f"count(*) FILTER (WHERE NOT {PENDING} AND q.status='corrected') AS corrected"
                + JOIN
                + where,
                args,
            ).fetchone()
            if status != "all":
                where += " AND " + (PENDING if status == "pending" else f"NOT {PENDING}")
            if status in ("confirmed", "corrected"):
                where += " AND q.status=?"
                args.append(status)
            if focus:
                if not run_id:
                    raise BusinessError(422, "定位复核图片时必须指定来源验证")
                location = connection.execute(
                    "SELECT ordinal FROM (SELECT q.image_id,row_number() OVER (ORDER BY q.created_at,q.run_id,q.image_id) AS ordinal"
                    + JOIN
                    + where
                    + ") WHERE image_id=?",
                    (*args, focus),
                ).fetchone()
                if not location:
                    raise BusinessError(404, "此图片不在当前复核列表中")
                page = (location[0] - 1) // page_size + 1
            resolved = totals["total"] - totals["pending"]
            counts = dict(totals) | {
                "resolved": resolved,
                "confirmed": resolved - totals["corrected"],
            }
            rows = connection.execute(
                SELECT
                + JOIN
                + where
                + " ORDER BY q.created_at,q.run_id,q.image_id LIMIT ? OFFSET ?",
                (*args, page_size, (page - 1) * page_size),
            )
            return {
                "items": [review_item(row) for row in rows],
                "total": counts["total" if status == "all" else status],
                "page": page,
                "page_size": page_size,
                "counts": counts,
                "new_issues_baseline_name": baseline_name,
            }

    @staticmethod
    def require(
        connection: sqlite3.Connection, project_id: str, run_id: str, image_id: str
    ) -> sqlite3.Row:
        row = connection.execute(
            SELECT
            + JOIN
            + " WHERE r.project_id=? AND q.run_id=? AND q.image_id=? AND i.deleted_at IS NULL",
            (project_id, run_id, image_id),
        ).fetchone()
        if not row:
            raise BusinessError(404, "复核图片不存在或不属于当前项目")
        return row

    def get(self, project_id: str, run_id: str, image_id: str) -> dict[str, object]:
        with self.db.connect() as connection:
            return review_item(self.require(connection, project_id, run_id, image_id))

    def update(
        self, project_id: str, run_id: str, image_id: str, values: ReviewUpdate
    ) -> dict[str, object]:
        with self.db.connect(write=True) as connection:
            require_project(connection, project_id, editable=True)
            row = self.require(connection, project_id, run_id, image_id)
            if row["annotation_revision"] != values.annotation_revision:
                raise BusinessError(409, "标注已发生变化，请重新载入标注后复核")
            if (
                row["review_version"] == values.version + 1
                and row["review_status"] == values.status
                and row["note"] == values.note
                and (
                    values.status == "pending"
                    or row["reviewed_revision"] == values.annotation_revision
                )
            ):
                return review_item(row)
            if row["review_version"] != values.version:
                raise BusinessError(409, "复核记录已被更新，请刷新后重试")
            if values.status != "pending" and row["annotation_state"] not in {"completed", "empty"}:
                raise BusinessError(409, "请先保存目标标注，或明确标记为无目标，再完成复核")
            if values.status != "pending":
                snapshot = connection.execute(
                    "SELECT d.snapshot_json FROM dataset_images d JOIN validation_runs r ON r.dataset_id=d.version_id WHERE r.id=? AND d.image_id=?",
                    (run_id, image_id),
                ).fetchone()
                frozen = SnapshotImage.model_validate_json(snapshot[0])
                document = Annotations.document(connection, image_id)
                objects = document["objects"]
                assert isinstance(objects, list)
                same_labels = frozen.state == document["state"] and box_contents(
                    frozen.objects
                ) == box_contents([Box.model_validate(box) for box in objects])
                if same_labels and values.status == "corrected":
                    raise BusinessError(409, "标注尚未修改，确认原标注正确时请选择“标注无误”")
                if not same_labels and values.status == "confirmed":
                    raise BusinessError(409, "当前标注与来源快照不同，请核对后选择“标注已修正”")
            connection.execute(
                "UPDATE validation_reviews SET status=?,annotation_revision=?,note=?,version=version+1,updated_at=? WHERE run_id=? AND image_id=?",
                (
                    values.status,
                    values.annotation_revision if values.status != "pending" else None,
                    values.note,
                    now(),
                    run_id,
                    image_id,
                ),
            )
            return review_item(self.require(connection, project_id, run_id, image_id))
