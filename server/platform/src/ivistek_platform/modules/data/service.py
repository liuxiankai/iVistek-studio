"""Durable import queue. One worker limits decoding memory; file uploads remain independent."""

import logging
import sqlite3
import threading
from pathlib import Path

from ...infrastructure.database import Database
from ..annotations.service import STATE_SQL, TINY_SQL
from ..projects.models import BusinessError, new_id, now
from ..projects.repository import require_project
from .storage import ImageFiles
from .video import VideoImports, VideoOptions

logger = logging.getLogger(__name__)
ACTIVE = ("uploading", "queued", "running")


class DataService:
    def __init__(self, database: Database, files: ImageFiles) -> None:
        self.db = database
        self.files = files
        self.stop = threading.Event()
        self.videos = VideoImports(database, files, self.stop)
        self.wake = threading.Event()
        self.cleanup_needed = threading.Event()
        self.thread: threading.Thread | None = None

    def start(self) -> None:
        with self.db.connect(write=True) as connection:
            # The instance lock guarantees no request from a prior process still owns a lease.
            connection.execute(
                "DELETE FROM image_references WHERE owner_type IN ('assistance','dataset-export')"
            )
            connection.execute("UPDATE imports SET state='queued' WHERE state='running'")
            connection.execute("UPDATE import_items SET state='pending' WHERE state='running'")
        # Startup owns the instance lock: no request can still be writing these partial files.
        for path in self.files.staging.glob("*.part"):
            path.unlink(missing_ok=True)
        self.cleanup_needed.set()
        self.thread = threading.Thread(target=self._work, name="image-import", daemon=False)
        self.thread.start()

    def close(self) -> None:
        self.stop.set()
        self.wake.set()
        if self.thread:
            self.thread.join()

    def create_batch(
        self, project_id: str, name: str, video: VideoOptions | None = None
    ) -> dict[str, object]:
        identifier, timestamp = new_id(), now()
        with self.db.connect(write=True) as connection:
            require_project(connection, project_id, editable=True)
            count = connection.execute(
                "SELECT count(*) FROM imports WHERE state IN ('uploading','queued','running')"
            ).fetchone()[0]
            if count >= 8:
                raise BusinessError(429, "当前导入任务较多，请完成或取消已有批次后重试")
            connection.execute(
                "INSERT INTO imports VALUES (?,?,?,?,?,?)",
                (identifier, project_id, name, "uploading", timestamp, timestamp),
            )
            if video is not None:
                connection.execute(
                    "INSERT INTO video_imports(batch_id,interval_seconds,start_seconds,end_seconds) VALUES (?,?,?,?)",
                    (identifier, video.interval_seconds, video.start_seconds, video.end_seconds),
                )
        return self.batch(project_id, identifier)

    def _batch(self, connection: sqlite3.Connection, project_id: str, batch_id: str) -> sqlite3.Row:
        row = connection.execute(
            "SELECT * FROM imports WHERE id=? AND project_id=?", (batch_id, project_id)
        ).fetchone()
        if row is None:
            raise BusinessError(404, "导入批次不存在")
        return row

    def batch(self, project_id: str, batch_id: str) -> dict[str, object]:
        with self.db.connect() as connection:
            row = dict(self._batch(connection, project_id, batch_id))
            counts = {
                r["state"]: r["count"]
                for r in connection.execute(
                    "SELECT state,count(*) count FROM import_items WHERE batch_id=? GROUP BY state",
                    (batch_id,),
                )
            }
            row.update(
                total=sum(counts.values()),
                succeeded=counts.get("succeeded", 0),
                duplicate=counts.get("duplicate", 0),
                failed=counts.get("failed", 0),
                pending=counts.get("pending", 0) + counts.get("running", 0),
            )
            video = connection.execute(
                "SELECT * FROM video_imports WHERE batch_id=?", (batch_id,)
            ).fetchone()
            row["video"] = dict(video) if video else None
            return row

    def batches(self, project_id: str) -> list[dict[str, object]]:
        with self.db.connect() as connection:
            require_project(connection, project_id)
            ids = [
                row[0]
                for row in connection.execute(
                    "SELECT id FROM imports WHERE project_id=? ORDER BY "
                    "CASE WHEN state IN ('uploading','queued','running') THEN 0 ELSE 1 END, "
                    "created_at DESC LIMIT 50",
                    (project_id,),
                )
            ]
        return [self.batch(project_id, identifier) for identifier in ids]

    def issues(
        self, project_id: str, batch_id: str, page: int, page_size: int = 50
    ) -> dict[str, object]:
        with self.db.connect() as connection:
            self._batch(connection, project_id, batch_id)
            where = " FROM import_items WHERE batch_id=? AND state IN ('failed','duplicate')"
            total = connection.execute("SELECT count(*)" + where, (batch_id,)).fetchone()[0]
            rows = connection.execute(
                "SELECT id,filename,state,error"
                + where
                + " ORDER BY created_at,id LIMIT ? OFFSET ?",
                (batch_id, page_size, (page - 1) * page_size),
            ).fetchall()
            return {"items": [dict(row) for row in rows], "total": total}

    def accept(
        self,
        project_id: str,
        batch_id: str,
        item_id: str,
        filename: str,
        sha: str,
        size: int,
        temporary: Path,
    ) -> None:
        with self.db.connect(write=True) as connection:
            require_project(connection, project_id, editable=True)
            batch = self._batch(connection, project_id, batch_id)
            if connection.execute(
                "SELECT 1 FROM video_imports WHERE batch_id=?", (batch_id,)
            ).fetchone():
                raise BusinessError(409, "视频批次不接受图片上传")
            existing = connection.execute(
                "SELECT * FROM import_items WHERE id=?", (item_id,)
            ).fetchone()
            if existing:
                if (
                    existing["batch_id"] == batch_id
                    and existing["sha256"] == sha
                    and existing["filename"] == filename
                ):
                    return
                raise BusinessError(409, "上传编号已用于其他文件")
            if batch["state"] != "uploading":
                raise BusinessError(409, "该批次已结束上传，请创建新批次")
            count = connection.execute(
                "SELECT count(*) FROM import_items WHERE batch_id=?", (batch_id,)
            ).fetchone()[0]
            if count >= 5000:
                raise BusinessError(422, "每个批次最多 5000 张图片")
            temporary.replace(self.files.staged(item_id))
            connection.execute(
                "INSERT INTO import_items(id,batch_id,filename,sha256,size_bytes,state,created_at) VALUES (?,?,?,?,?,'pending',?)",
                (item_id, batch_id, filename, sha, size, now()),
            )

    def submit(self, project_id: str, batch_id: str) -> dict[str, object]:
        with self.db.connect(write=True) as connection:
            require_project(connection, project_id, editable=True)
            row = self._batch(connection, project_id, batch_id)
            if row["state"] == "uploading":
                video = connection.execute(
                    "SELECT sha256 FROM video_imports WHERE batch_id=?", (batch_id,)
                ).fetchone()
                count = connection.execute(
                    "SELECT count(*) FROM import_items WHERE batch_id=?", (batch_id,)
                ).fetchone()[0]
                if (video is not None and not video["sha256"]) or (video is None and not count):
                    raise BusinessError(422, "请先完成文件上传")
                connection.execute(
                    "UPDATE imports SET state='queued',updated_at=? WHERE id=?", (now(), batch_id)
                )
            elif row["state"] == "cancelled":
                raise BusinessError(409, "该批次已取消")
        self.wake.set()
        return self.batch(project_id, batch_id)

    def cancel(self, project_id: str, batch_id: str) -> dict[str, object]:
        with self.db.connect(write=True) as connection:
            require_project(connection, project_id, editable=True)
            row = self._batch(connection, project_id, batch_id)
            if row["state"] in ACTIVE:
                connection.execute(
                    "UPDATE imports SET state='cancelled',updated_at=? WHERE id=?",
                    (now(), batch_id),
                )
                connection.execute(
                    "UPDATE import_items SET state='cancelled' WHERE batch_id=? AND state IN ('pending','running')",
                    (batch_id,),
                )
        self.cleanup_needed.set()
        self.wake.set()
        return self.batch(project_id, batch_id)

    def _work(self) -> None:
        while not self.stop.is_set():
            self.wake.clear()
            try:
                if self.process_one():
                    continue
                if self.cleanup_needed.is_set():
                    self.cleanup_needed.clear()
                    try:
                        self._clean_cancelled()
                    except OSError:
                        self.cleanup_needed.set()
                        raise
            except Exception:
                logger.exception("Image import worker failed; retrying after backoff")
            self.wake.wait(1)

    def _clean_cancelled(self) -> None:
        self.videos.clean_sources()
        with self.db.connect() as connection:
            rows = connection.execute(
                "SELECT id FROM import_items WHERE state='cancelled'"
            ).fetchall()
        for row in rows:
            self.files.staged(row["id"]).unlink(missing_ok=True)
            self.files.original(row["id"]).unlink(missing_ok=True)
            self.files.thumbnail(row["id"]).unlink(missing_ok=True)

    def process_one(self) -> bool:
        with self.db.connect(write=True) as connection:
            batch = connection.execute(
                "SELECT * FROM imports WHERE state IN ('queued','running') ORDER BY created_at LIMIT 1"
            ).fetchone()
            if not batch:
                return False
            batch_id, project_id = batch["id"], batch["project_id"]
            video = connection.execute(
                "SELECT * FROM video_imports WHERE batch_id=?", (batch_id,)
            ).fetchone()
            extracting = video is not None and video["status"] == "pending"
            item = connection.execute(
                "SELECT * FROM import_items WHERE batch_id=? AND state IN ('pending','running') ORDER BY created_at,id LIMIT 1",
                (batch_id,),
            ).fetchone()
            if item is None and not extracting:
                connection.execute(
                    "UPDATE imports SET state=?,updated_at=? WHERE id=?",
                    (
                        "failed" if video and video["status"] == "failed" else "completed",
                        now(),
                        batch_id,
                    ),
                )
                return True
            connection.execute(
                "UPDATE imports SET state='running',updated_at=? WHERE id=?", (now(), batch_id)
            )
            if not extracting:
                connection.execute(
                    "UPDATE import_items SET state='running' WHERE id=?", (item["id"],)
                )
        if extracting:
            try:
                self.videos.extract(batch_id, video)
            finally:
                self.cleanup_needed.set()
            return True
        identifier = item["id"]
        try:
            with self.db.connect() as connection:
                duplicate = connection.execute(
                    "SELECT id,deleted_at FROM images WHERE project_id=? AND sha256=?",
                    (project_id, item["sha256"]),
                ).fetchone()
            # A committed item is idempotent even if the process stopped before the next iteration.
            if duplicate:
                decoded = None
            else:
                decoded = self.files.decode(identifier, item["sha256"])
            with self.db.connect(write=True) as connection:
                current = self._batch(connection, project_id, batch_id)
                if current["state"] == "cancelled":
                    return True
                if decoded is None:
                    # Reimport restores the existing identity, annotations and version links.
                    if not self.files.original(duplicate["id"]).is_file():
                        raise ValueError("已有图片原文件缺失，请先检查存储完整性")
                    connection.execute(
                        "UPDATE images SET deleted_at=NULL WHERE id=?", (duplicate["id"],)
                    )
                    connection.execute(
                        "UPDATE import_items SET state=?,image_id=?,error=? WHERE id=?",
                        (
                            "succeeded" if duplicate["deleted_at"] else "duplicate",
                            duplicate["id"],
                            "已恢复回收站图片及原标注"
                            if duplicate["deleted_at"]
                            else "与项目中已有图片内容相同",
                            identifier,
                        ),
                    )
                else:
                    connection.execute(
                        "INSERT INTO images(id,project_id,batch_id,filename,sha256,size_bytes,width,height,media_type,created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                        (
                            identifier,
                            project_id,
                            batch_id,
                            item["filename"],
                            item["sha256"],
                            item["size_bytes"],
                            decoded.width,
                            decoded.height,
                            decoded.media_type,
                            now(),
                        ),
                    )
                    connection.execute(
                        "UPDATE import_items SET state='succeeded',image_id=? WHERE id=?",
                        (identifier, identifier),
                    )
                    connection.execute(
                        "UPDATE projects SET updated_at=? WHERE id=?", (now(), project_id)
                    )
        except (ValueError, OSError, SyntaxError, EOFError) as error:
            message = (
                str(error) if isinstance(error, ValueError) else "文件读取或解码失败，请重新导入"
            )
            with self.db.connect(write=True) as connection:
                connection.execute(
                    "UPDATE import_items SET state='failed',error=? WHERE id=? AND state='running'",
                    (message, identifier),
                )
        finally:
            # Keep published originals for crash recovery and soft deletion; never expose staging.
            with self.db.connect() as connection:
                row = connection.execute(
                    "SELECT state FROM import_items WHERE id=?", (identifier,)
                ).fetchone()
            if not row or row["state"] != "running":
                self.files.staged(identifier).unlink(missing_ok=True)
                if not row or row["state"] in ("cancelled", "failed"):
                    self.files.original(identifier).unlink(missing_ok=True)
                    self.files.thumbnail(identifier).unlink(missing_ok=True)
        return True

    def images(
        self,
        project_id: str,
        search: str,
        batch_id: str,
        page: int,
        size: int,
        annotation_state: str = "",
        quality: str = "",
    ) -> dict[str, object]:
        with self.db.connect() as connection:
            require_project(connection, project_id)
            where = " FROM images WHERE project_id=? AND deleted_at IS NULL AND instr(lower(filename),lower(?))>0"
            params: list[str | int] = [project_id, search]
            if batch_id:
                where += " AND batch_id=?"
                params.append(batch_id)
            if annotation_state:
                where += f" AND {STATE_SQL}=?"
                params.append(annotation_state)
            if quality == "tiny":
                where += f" AND {TINY_SQL}"
            total = connection.execute("SELECT count(*)" + where, params).fetchone()[0]
            rows = connection.execute(
                f"SELECT *, {STATE_SQL} AS annotation_state, (SELECT timestamp_seconds FROM video_frames WHERE item_id=images.id) AS timestamp_seconds, "
                "coalesce((SELECT revision FROM annotations WHERE image_id=images.id),0) AS annotation_revision, "
                "(SELECT filename FROM video_imports WHERE batch_id=images.batch_id) AS source_video"
                + where
                # Keep each video together, then follow its numeric presentation time.
                # IDs break ties so pagination is deterministic even after a resumed import.
                + " ORDER BY (SELECT created_at FROM imports WHERE id=images.batch_id) DESC,"
                "batch_id DESC,timestamp_seconds ASC,created_at DESC,id LIMIT ? OFFSET ?",
                (*params, size, (page - 1) * size),
            ).fetchall()
            return {
                "items": [dict(row) for row in rows],
                "total": total,
                "page": page,
                "page_size": size,
            }

    def image(self, project_id: str, image_id: str) -> dict[str, object]:
        with self.db.connect() as connection:
            row = connection.execute(
                "SELECT *, (SELECT timestamp_seconds FROM video_frames WHERE item_id=images.id) AS timestamp_seconds, "
                "(SELECT filename FROM video_imports WHERE batch_id=images.batch_id) AS source_video "
                "FROM images WHERE id=? AND project_id=? AND deleted_at IS NULL",
                (image_id, project_id),
            ).fetchone()
            if row is None:
                raise BusinessError(404, "图片不存在或已删除")
            return dict(row)

    def delete_image(self, project_id: str, image_id: str) -> None:
        with self.db.connect(write=True) as connection:
            require_project(connection, project_id, editable=True)
            self._delete_image(connection, project_id, image_id)

    @staticmethod
    def _delete_image(connection: sqlite3.Connection, project_id: str, image_id: str) -> None:
        row = connection.execute(
            "SELECT id,deleted_at FROM images WHERE id=? AND project_id=?",
            (image_id, project_id),
        ).fetchone()
        if row is None:
            raise BusinessError(404, "图片不存在或已删除")
        if row["deleted_at"] is not None:
            return
        if connection.execute(
            "SELECT 1 FROM image_references WHERE image_id=? AND owner_type NOT IN ('annotation','dataset_version') LIMIT 1",
            (image_id,),
        ).fetchone():
            raise BusinessError(409, "图片正在被任务使用，请等待任务结束后移入回收站")
        connection.execute("UPDATE images SET deleted_at=? WHERE id=?", (now(), image_id))

    def delete_images(self, project_id: str, image_ids: list[str]) -> dict[str, object]:
        if not 1 <= len(image_ids) <= 200:
            raise BusinessError(422, "每次请选择 1 至 200 张图片")
        deleted, already_deleted = [], []
        skipped = []
        # Check references and mark deletions within the same write transaction.
        # Only explicit image IDs are accepted, never a mutable search predicate.
        with self.db.connect(write=True) as connection:
            require_project(connection, project_id, editable=True)
            for image_id in dict.fromkeys(image_ids):
                row = connection.execute(
                    "SELECT filename,deleted_at FROM images WHERE id=? AND project_id=?",
                    (image_id, project_id),
                ).fetchone()
                if row is not None and row["deleted_at"] is not None:
                    already_deleted.append(image_id)
                    continue
                try:
                    self._delete_image(connection, project_id, image_id)
                except BusinessError as error:
                    skipped.append(
                        {
                            "id": image_id,
                            "filename": row["filename"] if row else "",
                            "reason": error.message,
                        }
                    )
                else:
                    deleted.append(image_id)
        return {"deleted_ids": deleted, "already_deleted_ids": already_deleted, "skipped": skipped}
