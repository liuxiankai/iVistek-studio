"""Recoverable image removal and journalled reclamation of unreferenced owned files."""

import sqlite3
import threading
import time
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Query
from fastapi.responses import FileResponse
from ivistek_runtime.file_cleanup import plain_path
from pydantic import Field

from ..projects.models import BusinessError, Input, now
from ..projects.repository import require_project
from .references import UNREFERENCED, link
from .service import DataService


class ImageSelection(Input):
    image_ids: list[UUID] = Field(min_length=1, max_length=200)


Retention = Literal["all", "reclaimable", "retained", "blocked"]
HISTORY = """
EXISTS (SELECT 1 FROM dataset_images d WHERE d.image_id=i.id)
OR EXISTS (SELECT 1 FROM image_references r WHERE r.image_id=i.id AND r.owner_type='dataset_version')
OR EXISTS (SELECT 1 FROM validation_results v WHERE v.image_id=i.id)
OR EXISTS (SELECT 1 FROM ai_items a WHERE a.image_id=i.id)
"""


def retention(refs: list[dict[str, str]], importing: bool, archived: bool) -> tuple[str, str]:
    historical = [r for r in refs if r["kind"] in {"dataset_version", "validation", "ai"}]
    if historical:
        first = historical[0]
        reason = (
            f"数据集「{first['name']}」仍在使用原图"
            if first["kind"] == "dataset_version"
            else f"「{first['name']}」仍需保留原图"
        )
        return "retained", reason
    if archived:
        return "blocked", "项目已归档，恢复项目后再清理"
    if importing:
        return "blocked", "项目正在导入，完成后重新检查"
    if refs:
        labels = {
            "dataset-export": "数据集正在打包",
            "project-transfer": "项目正在导出",
            "assistance": "模型辅助标注正在执行",
            "ai_assistance": "AI 辅助标注任务占用中",
        }
        return "blocked", labels.get(refs[0]["kind"], "仍有任务占用，结束后重新检查")
    return "reclaimable", "无历史引用，可永久删除原图及当前标注"


class RecycleBin:
    def __init__(self, data: DataService) -> None:
        self.data = data
        self.lock = threading.Lock()

    @staticmethod
    def references(connection: sqlite3.Connection, image_id: str) -> list[dict[str, str]]:
        references = [
            dict(row)
            for row in connection.execute(
                "SELECT r.owner_type AS kind,r.owner_id AS id,coalesce(d.name,'') AS name "
                "FROM image_references r LEFT JOIN dataset_versions d ON r.owner_type='dataset_version' AND d.id=r.owner_id "
                "WHERE r.image_id=? AND r.owner_type<>'annotation'",
                (image_id,),
            )
        ]
        references.extend(
            {"kind": "dataset_version", "id": row["id"], "name": row["name"]}
            for row in connection.execute(
                "SELECT d.id,d.name FROM dataset_versions d JOIN dataset_images i ON i.version_id=d.id WHERE i.image_id=? "
                "AND NOT EXISTS(SELECT 1 FROM image_references r WHERE r.image_id=i.image_id AND r.owner_type='dataset_version' AND r.owner_id=d.id)",
                (image_id,),
            )
        )
        for kind, query in (
            (
                "validation",
                "SELECT DISTINCT r.id,r.name FROM validation_results v JOIN validation_runs r ON r.id=v.run_id WHERE v.image_id=?",
            ),
            (
                "ai",
                "SELECT DISTINCT job_id AS id,'AI 候选记录' AS name FROM ai_items WHERE image_id=?",
            ),
        ):
            references.extend(
                {"kind": kind, "id": row["id"], "name": row["name"]}
                for row in connection.execute(query, (image_id,))
            )
        names = {
            "dataset_version": "数据集版本引用",
            "dataset-export": "数据集打包任务",
            "project-transfer": "项目导出任务",
            "assistance": "模型辅助标注任务",
            "ai_assistance": "AI 辅助标注任务",
        }
        for item in references:
            if not item["name"]:
                item["name"] = names.get(item["kind"], "其他任务占用")
        return sorted(
            references,
            key=lambda item: (item["kind"] != "dataset_version", item["kind"], item["id"]),
        )

    def listing(
        self,
        project_id: str,
        page: int,
        size: int,
        reclaimable: bool = False,
        search: str = "",
        status: Retention = "all",
    ) -> dict[str, object]:
        with self.data.db.connect() as connection:
            project = require_project(connection, project_id)
            importing = bool(
                connection.execute(
                    "SELECT 1 FROM imports WHERE project_id=? AND state IN ('uploading','queued','running')",
                    (project_id,),
                ).fetchone()
            )
            summary = dict(
                connection.execute(
                    f"SELECT count(*) AS images,coalesce(sum(i.size_bytes),0) AS bytes,coalesce(sum({UNREFERENCED}),0) AS unreferenced,coalesce(sum({HISTORY}),0) AS retained FROM images i WHERE i.project_id=? AND i.deleted_at IS NOT NULL",
                    (project_id,),
                ).fetchone()
            )
            summary["reclaimable"] = (
                0 if importing or project["archived"] else summary["unreferenced"]
            )
            summary["blocked"] = summary["images"] - summary["retained"] - summary["reclaimable"]
            where = " FROM images i WHERE i.project_id=? AND i.deleted_at IS NOT NULL"
            where += " AND instr(lower(i.filename),lower(?))>0"
            if status == "all" and reclaimable:
                status = "reclaimable"
            if status == "reclaimable":
                where += (
                    " AND EXISTS(SELECT 1 FROM projects p WHERE p.id=i.project_id AND p.archived=0)"
                )
                where += f" AND {UNREFERENCED} AND NOT EXISTS(SELECT 1 FROM imports b WHERE b.project_id=i.project_id AND b.state IN ('uploading','queued','running'))"
            elif status == "retained":
                where += f" AND ({HISTORY})"
            elif status == "blocked":
                where += f" AND NOT ({HISTORY})"
                if not importing and not project["archived"]:
                    where += f" AND NOT ({UNREFERENCED})"
            total = connection.execute(
                "SELECT count(*)" + where,
                (project_id, search),
            ).fetchone()[0]
            items = []
            for row in connection.execute(
                "SELECT i.id,i.filename,i.size_bytes,i.deleted_at"
                + where
                + " ORDER BY i.deleted_at DESC,i.id LIMIT ? OFFSET ?",
                (project_id, search, size, (page - 1) * size),
            ):
                refs = self.references(connection, row["id"])
                state, reason = retention(refs, importing, bool(project["archived"]))
                items.append(
                    dict(row)
                    | {
                        "references": [
                            r | {"href": link(r["kind"], project_id, r["id"])} for r in refs
                        ],
                        "can_purge": not refs and not importing and not project["archived"],
                        "retention": state,
                        "reason": reason,
                    }
                )
            return {
                "items": items,
                "total": total,
                "page": page,
                "page_size": size,
                "summary": summary,
                "importing": importing,
            }

    def preview(self, project_id: str, identifiers: list[str]) -> dict[str, object]:
        eligible: list[str] = []
        skipped: list[dict[str, str]] = []
        counts = {"retained": 0, "blocked": 0}
        with self.data.db.connect() as connection:
            project = require_project(connection, project_id)
            importing = bool(
                connection.execute(
                    "SELECT 1 FROM imports WHERE project_id=? AND state IN ('uploading','queued','running')",
                    (project_id,),
                ).fetchone()
            )
            for identifier in dict.fromkeys(identifiers):
                row = connection.execute(
                    "SELECT filename,deleted_at FROM images WHERE id=? AND project_id=?",
                    (identifier, project_id),
                ).fetchone()
                if row is None or row["deleted_at"] is None:
                    counts["blocked"] += 1
                    skipped.append(
                        {
                            "id": identifier,
                            "filename": row["filename"] if row else "图片已不存在或不属于本项目",
                            "reason": "图片已恢复或不在当前回收站",
                        }
                    )
                    continue
                refs = self.references(connection, identifier)
                state, reason = retention(refs, importing, bool(project["archived"]))
                if state == "reclaimable":
                    eligible.append(identifier)
                else:
                    counts[state] += 1
                    skipped.append(
                        {"id": identifier, "filename": row["filename"], "reason": reason}
                    )
        estimated = 0
        complete = True
        started = time.monotonic()
        for identifier in eligible:
            if time.monotonic() - started > 3:
                complete = False
                break
            for path in (
                self.data.files.original(identifier),
                self.data.files.thumbnail(identifier),
            ):
                try:
                    plain_path(path)
                    if path.is_file():
                        estimated += path.stat().st_size
                except OSError:
                    complete = False
        return {
            "selected_count": len(set(identifiers)),
            "eligible_ids": eligible,
            "retained_count": counts["retained"],
            "blocked_count": counts["blocked"],
            "estimated_bytes": estimated,
            "estimate_complete": complete,
            "skipped": skipped,
        }

    def restore(self, project_id: str, identifiers: list[str]) -> dict[str, object]:
        restored, skipped = [], []
        with self.data.db.connect(write=True) as connection:
            require_project(connection, project_id, editable=True)
            for identifier in dict.fromkeys(identifiers):
                row = connection.execute(
                    "SELECT * FROM images WHERE id=? AND project_id=?", (identifier, project_id)
                ).fetchone()
                if not row:
                    skipped.append({"id": identifier, "reason": "图片不存在或已永久删除"})
                    continue
                if not self.data.files.original(identifier).is_file():
                    skipped.append({"id": identifier, "reason": "原图缺失，无法恢复"})
                    continue
                connection.execute("UPDATE images SET deleted_at=NULL WHERE id=?", (identifier,))
                restored.append(identifier)
        return {"restored_ids": restored, "skipped": skipped}

    def purge(self, project_id: str, identifiers: list[str]) -> dict[str, object]:
        accepted, skipped = [], []
        with self.data.db.connect(write=True) as connection:
            require_project(connection, project_id, editable=True)
            if connection.execute(
                "SELECT 1 FROM imports WHERE project_id=? AND state IN ('uploading','queued','running')",
                (project_id,),
            ).fetchone():
                raise BusinessError(409, "项目仍有导入任务，请结束后再释放图片文件")
            for identifier in dict.fromkeys(identifiers):
                previous = connection.execute(
                    "SELECT 1 FROM image_purges WHERE image_id=? AND project_id=?",
                    (identifier, project_id),
                ).fetchone()
                if previous:
                    accepted.append(identifier)
                    continue
                row = connection.execute(
                    "SELECT * FROM images WHERE id=? AND project_id=?", (identifier, project_id)
                ).fetchone()
                if not row or row["deleted_at"] is None:
                    skipped.append({"id": identifier, "reason": "请先移入回收站"})
                    continue
                references = self.references(connection, identifier)
                if references:
                    skipped.append(
                        {
                            "id": identifier,
                            "reason": "仍被引用："
                            + "、".join(item["name"] for item in references[:10]),
                        }
                    )
                    continue
                connection.execute(
                    "INSERT INTO image_purges(image_id,project_id,filename,created_at) VALUES (?,?,?,?)",
                    (identifier, project_id, row["filename"], now()),
                )
                connection.execute("DELETE FROM image_references WHERE image_id=?", (identifier,))
                connection.execute("DELETE FROM images WHERE id=?", (identifier,))
                accepted.append(identifier)
        # File operations happen after the durable journal commits; failures are retryable.
        self.recover()
        with self.data.db.connect() as connection:
            results = [
                dict(
                    connection.execute(
                        "SELECT image_id,state,released_bytes,error FROM image_purges WHERE image_id=?",
                        (identifier,),
                    ).fetchone()
                )
                for identifier in accepted
            ]
        return {"results": results, "skipped": skipped}

    def recover(self) -> None:
        with self.lock:
            with self.data.db.connect() as connection:
                ids = [
                    row[0]
                    for row in connection.execute(
                        "SELECT image_id FROM image_purges WHERE state<>'completed'"
                    )
                ]
            for identifier in ids:
                identifier = UUID(identifier).hex
                try:
                    for path in (
                        self.data.files.original(identifier),
                        self.data.files.thumbnail(identifier),
                    ):
                        if (
                            path.is_symlink()
                            or path.is_junction()
                            or any(
                                parent.is_symlink() or parent.is_junction()
                                for parent in path.parents
                            )
                        ):
                            raise OSError("Linked storage path")
                        # Commit each unlink accounting separately. A crash can undercount,
                        # never claim bytes for files whose deletion failed.
                        with self.data.db.connect(write=True) as connection:
                            size = path.stat().st_size if path.exists() else 0
                            path.unlink(missing_ok=True)
                            connection.execute(
                                "UPDATE image_purges SET released_bytes=released_bytes+? WHERE image_id=?",
                                (size, identifier),
                            )
                    with self.data.db.connect(write=True) as connection:
                        connection.execute(
                            "UPDATE image_purges SET state='completed',error='' WHERE image_id=?",
                            (identifier,),
                        )
                except OSError:
                    with self.data.db.connect(write=True) as connection:
                        connection.execute(
                            "UPDATE image_purges SET state='failed',error='文件清理失败，将在重启或重试时继续' WHERE image_id=?",
                            (identifier,),
                        )


def recycle_routes(service: RecycleBin) -> APIRouter:
    router = APIRouter(prefix="/api/projects/{project_id}/recycle-bin")

    @router.get("")
    def listing(
        project_id: UUID,
        page: int = Query(1, ge=1),
        page_size: int = Query(48, ge=1, le=100),
        reclaimable: bool = False,
        search: str = Query("", max_length=240),
        status: Retention = "all",
    ) -> dict[str, object]:
        return service.listing(project_id.hex, page, page_size, reclaimable, search, status)

    @router.post("/purge-preview")
    def preview(project_id: UUID, values: ImageSelection) -> dict[str, object]:
        return service.preview(project_id.hex, [item.hex for item in values.image_ids])

    @router.get("/{image_id}/thumbnail")
    def thumbnail(project_id: UUID, image_id: UUID) -> FileResponse:
        with service.data.db.connect() as connection:
            require_project(connection, project_id.hex)
            if not connection.execute(
                "SELECT 1 FROM images WHERE project_id=? AND id=? AND deleted_at IS NOT NULL",
                (project_id.hex, image_id.hex),
            ).fetchone():
                raise BusinessError(404, "回收站图片不存在")
        return FileResponse(
            service.data.files.thumbnail(image_id.hex),
            media_type="image/jpeg",
            headers={"Cache-Control": "no-store"},
        )

    @router.post("/restore")
    def restore(project_id: UUID, values: ImageSelection) -> dict[str, object]:
        return service.restore(project_id.hex, [item.hex for item in values.image_ids])

    @router.post("/purge")
    def purge(project_id: UUID, values: ImageSelection) -> dict[str, object]:
        return service.purge(project_id.hex, [item.hex for item in values.image_ids])

    return router
