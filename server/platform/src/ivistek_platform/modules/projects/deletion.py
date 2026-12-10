"""Atomic project removal with durable, retryable cleanup of platform-owned files."""

import json
import logging
import shutil
import threading
import time
from pathlib import Path
from uuid import UUID

from fastapi import APIRouter
from pydantic import Field

from ...infrastructure.database import Database
from .models import BusinessError, Input, now
from .repository import require_project

logger = logging.getLogger(__name__)
TERMINAL = "('succeeded','failed','cancelled','interrupted')"
PROJECT_JOBS = (
    ("imports", "('completed','cancelled','failed')", "图片或视频导入"),
    ("training_tasks", TERMINAL, "模型训练"),
    ("validation_runs", TERMINAL, "模型验证"),
    ("model_exports", TERMINAL, "模型导出"),
    ("ai_jobs", "('succeeded','partial','failed','cancelled')", "AI 辅助标注"),
    ("project_transfers", "('succeeded','failed','cancelled','expired')", "项目导入或导出"),
)


class DeleteProjectInput(Input):
    name: str = Field(min_length=1, max_length=80)


class ProjectDeletion:
    def __init__(self, db: Database, root: Path) -> None:
        self.db, self.root = db, root
        self.stop = threading.Event()
        self.wake = threading.Event()
        self.thread: threading.Thread | None = None

    def delete(self, project_id: str, name: str) -> dict[str, str]:
        with self.db.connect(write=True) as connection:
            previous = connection.execute(
                "SELECT name,state FROM project_deletions WHERE project_id=?", (project_id,)
            ).fetchone()
            if previous:
                if previous["name"] != name:
                    raise BusinessError(409, "项目名称不匹配")
                return {"state": previous["state"]}
            project = require_project(connection, project_id)
            if project["name"] != name:
                raise BusinessError(409, "项目名称不匹配，请输入完整项目名称；名称变化时请刷新")
            if connection.execute(
                """WITH in_use(setup) AS (
                       SELECT r.body FROM inspection_apps a JOIN inspection_devices d ON d.id=a.device_id
                       JOIN inspection_releases r ON r.app_id=a.id WHERE d.workspace_id=? AND a.published>0
                       AND (r.version=a.published OR r.version=json_extract(d.report,'$.applied."'||a.id||'"'))
                       UNION ALL
                       SELECT setup FROM inspection_cycles WHERE workspace_id=? AND version>0 AND state='open' AND updated>=?
                   ), used_models(id) AS (
                       SELECT json_extract(cond.value,'$.model_id') FROM in_use,json_each(in_use.setup,'$.definition.rules') rule,
                           json_each(rule.value,'$.conditions') cond
                       UNION ALL
                       SELECT json_extract(n.value,'$.model_id') FROM in_use,json_each(in_use.setup,'$.definition.workflow.nodes') n
                           WHERE json_extract(n.value,'$.kind')='detect'
                   )
                   SELECT 1 FROM used_models JOIN model_versions m ON m.id=used_models.id
                   WHERE m.project_id=? LIMIT 1""",
                (project["workspace_id"], project["workspace_id"], time.time() - 86400, project_id),
            ).fetchone():
                raise BusinessError(
                    409,
                    "现场检测正在使用本项目模型，请先结束工件，并在设备管理中撤回发布或切换到其他项目的模型",
                )
            for table, states, label in PROJECT_JOBS:
                if connection.execute(
                    f"SELECT 1 FROM {table} WHERE project_id=? AND state NOT IN {states} LIMIT 1",
                    (project_id,),
                ).fetchone():
                    raise BusinessError(409, f"还有未结束的{label}任务，请完成或取消后再删除项目")
            if connection.execute(
                "SELECT 1 FROM assistant_actions WHERE project_id=? AND state='executing' LIMIT 1",
                (project_id,),
            ).fetchone():
                raise BusinessError(409, "助手正在提交操作，请完成后再删除项目")
            images = "SELECT id FROM images WHERE project_id=?"
            if connection.execute(
                f"SELECT 1 FROM image_references WHERE image_id IN ({images}) AND owner_type NOT IN ('annotation','dataset_version') LIMIT 1",
                (project_id,),
            ).fetchone():
                raise BusinessError(409, "项目图片仍被其他操作占用，请稍后重试")
            # Store only generated IDs and known relative paths, never user-provided filenames.
            paths: list[str] = []
            for row in connection.execute(images, (project_id,)):
                identifier = UUID(row[0]).hex
                paths.extend(
                    (f"images/originals/{identifier}", f"images/thumbnails/{identifier}.jpg")
                )
            for row in connection.execute(
                "SELECT id FROM import_items WHERE batch_id IN (SELECT id FROM imports WHERE project_id=?)",
                (project_id,),
            ):
                identifier = UUID(row[0]).hex
                paths.extend(
                    (
                        f"images/staging/{identifier}.upload",
                        f"images/originals/{identifier}",
                        f"images/thumbnails/{identifier}.jpg",
                    )
                )
            for row in connection.execute(
                "SELECT id FROM imports WHERE project_id=?", (project_id,)
            ):
                paths.append(f"images/staging/{UUID(row[0]).hex}.video")
            for row in connection.execute(
                "SELECT id FROM training_tasks WHERE project_id=?", (project_id,)
            ):
                identifier = UUID(row[0]).hex
                paths.extend(
                    (f"training/models/{identifier}.pt", f"training/packages/{identifier}.zip")
                )
            for row in connection.execute(
                "SELECT id FROM dataset_versions WHERE project_id=?", (project_id,)
            ):
                identifier = UUID(row[0]).hex
                paths.extend(
                    (
                        f"training/packages/v2-{identifier}.zip",
                        f"training/packages/v2-{identifier}.sha256",
                    )
                )
            for row in connection.execute(
                "SELECT id FROM model_exports WHERE project_id=?", (project_id,)
            ):
                paths.append(f"training/exports/{UUID(row[0]).hex}.onnx")
            for row in connection.execute(
                "SELECT id FROM project_transfers WHERE project_id=?", (project_id,)
            ):
                paths.append(f"project-transfers/{UUID(row[0]).hex}")
            stamp = now()
            connection.execute(
                "INSERT INTO project_deletions(project_id,name,files_json,created_at,updated_at) VALUES (?,?,?,?,?)",
                (project_id, name, json.dumps(paths), stamp, stamp),
            )
            for statement in (
                "DELETE FROM validation_reviews WHERE run_id IN (SELECT id FROM validation_runs WHERE project_id=?)",
                "DELETE FROM validation_results WHERE run_id IN (SELECT id FROM validation_runs WHERE project_id=?)",
                "DELETE FROM validation_runs WHERE project_id=?",
                "DELETE FROM model_exports WHERE project_id=?",
                "UPDATE training_tasks SET base_model_id=NULL WHERE project_id=?",
                "DELETE FROM model_versions WHERE project_id=?",
                "DELETE FROM training_tasks WHERE project_id=?",
                "UPDATE dataset_versions SET base_version_id=NULL WHERE project_id=?",
                "DELETE FROM dataset_versions WHERE project_id=?",
                f"DELETE FROM image_references WHERE image_id IN ({images})",
                "DELETE FROM images WHERE project_id=?",
                "DELETE FROM video_frames WHERE item_id IN (SELECT id FROM import_items WHERE batch_id IN (SELECT id FROM imports WHERE project_id=?))",
                "DELETE FROM import_items WHERE batch_id IN (SELECT id FROM imports WHERE project_id=?)",
                "DELETE FROM video_imports WHERE batch_id IN (SELECT id FROM imports WHERE project_id=?)",
                "DELETE FROM imports WHERE project_id=?",
                "DELETE FROM categories WHERE project_id=?",
                "DELETE FROM projects WHERE id=?",
            ):
                connection.execute(statement, (project_id,))
            connection.execute(
                "UPDATE project_transfers SET state='expired',error='项目已删除，传输文件不再可用',updated_at=? WHERE project_id=?",
                (stamp, project_id),
            )
        self.wake.set()
        return {"state": "pending"}

    def cleanup(self) -> None:
        with self.db.connect() as connection:
            jobs = connection.execute(
                "SELECT * FROM project_deletions WHERE state<>'completed'"
            ).fetchall()
        for job in jobs:
            if self.stop.is_set():
                return
            error = ""
            try:
                for relative in json.loads(job["files_json"]):
                    if self.stop.is_set():
                        return
                    path = self.root / relative
                    if (
                        not path.resolve().is_relative_to(self.root.resolve())
                        or path.resolve() == self.root.resolve()
                    ):
                        raise ValueError("清理路径超出平台数据目录")
                    if path.is_dir():
                        shutil.rmtree(path)
                    else:
                        path.unlink(missing_ok=True)
            except (OSError, ValueError) as cause:
                logger.warning(
                    "Project file cleanup will retry: %s", job["project_id"], exc_info=True
                )
                error = str(cause)[:1000]
            with self.db.connect(write=True) as connection:
                connection.execute(
                    "UPDATE project_deletions SET state=?,error=?,updated_at=? WHERE project_id=?",
                    ("pending" if error else "completed", error, now(), job["project_id"]),
                )

    def run(self) -> None:
        while not self.stop.is_set():
            try:
                self.cleanup()
            except Exception:
                logger.exception("Project cleanup failed; retrying")
            self.wake.wait(30)
            self.wake.clear()

    def start(self) -> None:
        self.thread = threading.Thread(target=self.run, name="project-cleanup", daemon=False)
        self.thread.start()

    def close(self) -> None:
        self.stop.set()
        self.wake.set()
        if self.thread:
            self.thread.join()


def deletion_routes(service: ProjectDeletion) -> APIRouter:
    router = APIRouter(prefix="/api/projects")

    @router.delete("/{project_id}", status_code=202)
    def delete(project_id: UUID, values: DeleteProjectInput) -> dict[str, str]:
        return service.delete(project_id.hex, values.name)

    return router
