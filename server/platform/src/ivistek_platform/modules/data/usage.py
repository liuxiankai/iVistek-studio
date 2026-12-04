"""Storage overview combines service-owned inventories with platform-owned records."""

import asyncio
import time
from datetime import UTC, datetime
from uuid import UUID

import grpc
from fastapi import APIRouter
from ivistek_contracts.v1 import storage_pb2 as messages
from ivistek_contracts.v1 import storage_pb2_grpc as protocol
from ivistek_runtime.config import Deployment, Remote, Role
from ivistek_runtime.rpc import connect, credentials
from pydantic import Field

from ..projects.models import Input, now
from ..projects.transfers import ProjectTransfers
from .recycle import RecycleBin


class ExportSelection(Input):
    transfer_ids: list[UUID] = Field(min_length=1, max_length=100)


def node_usage(role: Role, target: Remote) -> dict[str, object]:
    result: dict[str, object] = {"role": role, "service_id": target.service_id, "state": "unknown"}
    try:
        with connect(target.endpoint) as channel:
            reply = protocol.StorageStub(channel).Inspect(
                messages.StorageRequest(), metadata=credentials(target.endpoint), timeout=7
            )
        if reply.service_id != target.service_id or reply.role != role:
            result["state"] = "incompatible"
            return result
        result.update(
            state="available",
            directory=reply.data_directory,
            disk_free_bytes=reply.disk_free_bytes,
            total_bytes=reply.total_bytes,
            complete=reply.complete,
            skipped=reply.skipped,
            measured_at=reply.measured_at,
            buckets=[{"path": b.path, "files": b.files, "bytes": b.bytes} for b in reply.buckets],
        )
    except (grpc.RpcError, OSError, ValueError):
        pass
    return result


class StorageOverview:
    def __init__(self, recycle: RecycleBin, transfers: ProjectTransfers) -> None:
        self.recycle, self.transfers = recycle, transfers

    def records(self) -> dict[str, object]:
        db, files = self.recycle.data.db, self.recycle.data.files
        with db.connect() as connection:
            projects = [
                dict(row)
                for row in connection.execute(
                    "SELECT p.id,p.name,p.archived,count(i.id) AS images,coalesce(sum(i.size_bytes),0) AS original_bytes,"
                    "coalesce(sum(i.deleted_at IS NOT NULL),0) AS trashed,"
                    "(SELECT count(*) FROM dataset_versions d WHERE d.project_id=p.id) AS datasets,"
                    "(SELECT count(*) FROM model_versions m WHERE m.project_id=p.id) AS models,"
                    "(SELECT coalesce(sum(m.size_bytes),0) FROM model_versions m WHERE m.project_id=p.id) AS model_bytes "
                    "FROM projects p LEFT JOIN images i ON i.project_id=p.id GROUP BY p.id ORDER BY p.name"
                )
            ]
            # This is a reclaim estimate, not permission: purge always rechecks under a write transaction.
            reclaimable = connection.execute(
                "SELECT i.id FROM images i JOIN projects p ON p.id=i.project_id WHERE i.deleted_at IS NOT NULL AND p.archived=0 "
                "AND NOT EXISTS (SELECT 1 FROM image_references r WHERE r.image_id=i.id AND r.owner_type<>'annotation') "
                "AND NOT EXISTS (SELECT 1 FROM validation_results v WHERE v.image_id=i.id) "
                "AND NOT EXISTS (SELECT 1 FROM ai_items a WHERE a.image_id=i.id) "
                "AND NOT EXISTS (SELECT 1 FROM imports b WHERE b.project_id=i.project_id AND b.state IN ('uploading','queued','running')) LIMIT 10001"
            ).fetchall()
            evidence = dict(
                connection.execute(
                    "SELECT event_count,used_bytes,retention_days,max_storage_mb FROM detection_record_policy WHERE id=1"
                ).fetchone()
            )
            purges = [
                dict(row)
                for row in connection.execute(
                    "SELECT image_id,project_id,filename,state,released_bytes,error,created_at FROM image_purges ORDER BY created_at DESC LIMIT 50"
                )
            ]
            transfers = [
                dict(row)
                for row in connection.execute(
                    "SELECT id,name,project_id,direction,state,created_at FROM project_transfers ORDER BY created_at DESC LIMIT 100"
                )
            ]
        reclaim_bytes, unreadable = 0, 0
        for row in reclaimable[:10000]:
            for path in (files.original(row[0]), files.thumbnail(row[0])):
                try:
                    if path.is_file() and not path.is_symlink():
                        reclaim_bytes += path.stat().st_size
                except OSError:
                    unreadable += 1
        for item in transfers:
            path = self.transfers.folder(item["id"]) / (
                "project.zip" if item["direction"] == "export" else "input.zip"
            )
            item.update(bytes=0, exists=False, expired=False, expires_at=None)
            try:
                stat = path.stat()
                item.update(bytes=stat.st_size, exists=True)
                if item["direction"] == "export" and item["state"] == "succeeded":
                    item["expires_at"] = datetime.fromtimestamp(
                        stat.st_mtime + 86400, UTC
                    ).isoformat()
                    item["expired"] = time.time() - stat.st_mtime > 86400
            except FileNotFoundError:
                pass
            except OSError:
                item["bytes"] = None
                item["exists"] = None
        return {
            "measured_at": now(),
            "projects": projects,
            "evidence": evidence,
            "transfers": transfers,
            "purges": purges,
            "reclaimable_bytes": reclaim_bytes,
            "reclaimable_images": min(len(reclaimable), 10000),
            "reclaimable_complete": len(reclaimable) <= 10000 and not unreadable,
        }

    def clean_exports(self, identifiers: list[str]) -> dict[str, object]:
        results = []
        for identifier in dict.fromkeys(identifiers):
            path = self.transfers.folder(identifier) / "project.zip"
            try:
                with self.transfers.db.connect(write=True) as connection:
                    row = connection.execute(
                        "SELECT state,direction FROM project_transfers WHERE id=?", (identifier,)
                    ).fetchone()
                    if (
                        not row
                        or row["direction"] != "export"
                        or row["state"] not in ("succeeded", "expired")
                    ):
                        results.append(
                            {
                                "id": identifier,
                                "released_bytes": 0,
                                "reason": "任务不是已完成的导出包",
                            }
                        )
                        continue
                    if path.is_symlink() or any(
                        p.is_symlink() or p.is_junction() for p in path.parents
                    ):
                        raise OSError("Linked storage path")
                    stat = path.stat() if path.exists() else None
                    if stat and time.time() - stat.st_mtime <= 86400:
                        results.append(
                            {
                                "id": identifier,
                                "released_bytes": 0,
                                "reason": "导出包尚未过期，可能刚被下载",
                            }
                        )
                        continue
                    connection.execute(
                        "UPDATE project_transfers SET state='expired' WHERE id=?", (identifier,)
                    )
                    path.unlink(missing_ok=True)
                    results.append(
                        {
                            "id": identifier,
                            "released_bytes": stat.st_size if stat else 0,
                            "reason": "已清理",
                        }
                    )
            except OSError:
                results.append(
                    {"id": identifier, "released_bytes": 0, "reason": "文件清理失败，可重试"}
                )
        return {"results": results}


def storage_routes(service: StorageOverview, config: Deployment) -> APIRouter:
    router = APIRouter(prefix="/api/storage")

    @router.get("")
    async def overview() -> dict[str, object]:
        nodes = await asyncio.gather(
            *(asyncio.to_thread(node_usage, role, node) for role, node in config.targets().items())
        )
        return {"nodes": nodes, **await asyncio.to_thread(service.records)}

    @router.post("/clean-expired-exports")
    def cleanup(values: ExportSelection) -> dict[str, object]:
        return service.clean_exports([item.hex for item in values.transfer_ids])

    @router.post("/retry-purges")
    def retry() -> dict[str, str]:
        service.recycle.recover()
        return {"state": "checked"}

    return router
