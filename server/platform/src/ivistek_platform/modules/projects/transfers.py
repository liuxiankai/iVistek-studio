"""Durable, bounded project transfers; import publication is one database transaction."""

import hashlib
import json
import logging
import os
import shutil
import sqlite3
import threading
import time
import zipfile
from datetime import datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid5

from ...infrastructure.database import Database
from ..accounts.service import Actor, event, project_role
from ..annotations.service import Annotations
from ..data.storage import ImageFiles
from ..data.uploads import safe_filename
from .models import BusinessError, now
from .repository import require_project
from .transfer_models import (
    MAX_IMAGES,
    MAX_MANIFEST_BYTES,
    MAX_PACKAGE_BYTES,
    ProjectPackage,
    TransferInput,
)

logger = logging.getLogger(__name__)
ACTIVE = ("uploading", "queued", "running")


class ProjectTransfers:
    def __init__(self, db: Database, files: ImageFiles, root: Path) -> None:
        self.db, self.files, self.root = db, files, root
        self.stop = threading.Event()
        self.wake = threading.Event()
        self.thread: threading.Thread | None = None

    def folder(self, identifier: str) -> Path:
        return self.root / UUID(identifier).hex

    def get(self, identifier: str) -> dict[str, object]:
        with self.db.connect() as connection:
            row = connection.execute(
                "SELECT * FROM project_transfers WHERE id=?", (identifier,)
            ).fetchone()
            if not row:
                raise BusinessError(404, "项目传输任务不存在")
            return {key: row[key] for key in row.keys() if key not in {"input_json", "sha256"}}

    def list(self, actor: Actor | None = None) -> list[dict[str, object]]:
        workspace = actor.workspace if actor else "default"
        scope = " WHERE workspace_id=?"
        args = [workspace]
        if actor and not actor.manages:
            scope += " AND project_id IN (SELECT project_id FROM project_members WHERE user_id=? AND role='lead')"
            args.append(actor.user)
        with self.db.connect() as connection:
            ids = [
                r[0]
                for r in connection.execute(
                    "SELECT id FROM project_transfers"
                    + scope
                    + " ORDER BY CASE WHEN state IN ('uploading','queued','running') THEN 0 ELSE 1 END,created_at DESC LIMIT 30",
                    args,
                )
            ]
        return [self.get(identifier) for identifier in ids]

    def create(self, values: TransferInput, actor: Actor | None = None) -> dict[str, object]:
        identifier, stamp = values.request_id.hex, now()
        workspace = actor.workspace if actor else "default"
        with self.db.connect(write=True) as connection:
            if actor:
                if values.project_id:
                    if project_role(connection, actor, values.project_id.hex) != "lead":
                        raise BusinessError(403, "需要项目负责人权限")
                elif not actor.manages:
                    raise BusinessError(403, "需要空间管理权限")
            previous = connection.execute(
                "SELECT input_json,workspace_id FROM project_transfers WHERE id=?", (identifier,)
            ).fetchone()
            if previous:
                if previous["workspace_id"] != workspace or previous[0] != values.model_dump_json():
                    raise BusinessError(409, "请求编号已用于其他项目传输")
            else:
                if (
                    connection.execute(
                        "SELECT count(*) FROM project_transfers WHERE state IN ('uploading','queued','running')"
                    ).fetchone()[0]
                    >= 4
                ):
                    raise BusinessError(429, "请先完成或取消已有项目传输任务")
                project_id = values.project_id.hex if values.project_id else ""
                name = (
                    require_project(connection, project_id)["name"] if project_id else values.name
                )
                if (
                    not project_id
                    and connection.execute(
                        "SELECT 1 FROM projects WHERE name_key=? AND workspace_id=?",
                        (name.casefold(), workspace),
                    ).fetchone()
                ):
                    raise BusinessError(409, "项目名称已存在，请使用其他名称")
                connection.execute(
                    "INSERT INTO project_transfers(id,input_json,direction,project_id,name,state,created_at,updated_at,workspace_id) VALUES (?,?,?,?,?,?,?,?,?)",
                    (
                        identifier,
                        values.model_dump_json(),
                        values.direction,
                        project_id,
                        name,
                        "queued" if project_id else "uploading",
                        stamp,
                        stamp,
                        workspace,
                    ),
                )
                if actor:
                    event(
                        connection,
                        actor,
                        "导出项目" if project_id else "导入项目",
                        project_id or identifier,
                    )
        self.wake.set()
        return self.get(identifier)

    def accept(self, identifier: str, temporary: Path, sha256: str) -> dict[str, object]:
        with self.db.connect(write=True) as connection:
            row = connection.execute(
                "SELECT * FROM project_transfers WHERE id=?", (identifier,)
            ).fetchone()
            if not row or row["direction"] != "import":
                raise BusinessError(404, "导入任务不存在")
            if row["state"] != "uploading":
                if row["sha256"] != sha256 or row["state"] not in (
                    "queued",
                    "running",
                    "succeeded",
                ):
                    raise BusinessError(409, "此任务不能接收该文件，请新建导入任务")
            else:
                folder = self.folder(identifier)
                folder.mkdir(parents=True, exist_ok=True)
                os.replace(temporary, folder / "input.zip")
                connection.execute(
                    "UPDATE project_transfers SET state='queued',sha256=?,updated_at=? WHERE id=?",
                    (sha256, now(), identifier),
                )
        self.wake.set()
        return self.get(identifier)

    def cancel(self, identifier: str) -> dict[str, object]:
        self.get(identifier)
        with self.db.connect(write=True) as connection:
            connection.execute(
                "UPDATE project_transfers SET cancel_requested=1 WHERE id=? AND state IN ('uploading','queued','running')",
                (identifier,),
            )
        self.wake.set()
        return self.get(identifier)

    def start(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        for path in self.root.glob("*.part"):
            path.unlink(missing_ok=True)
        with self.db.connect(write=True) as connection:
            connection.execute(
                "UPDATE project_transfers SET state='failed',error='服务重启，传输已中断，请重新操作',updated_at=? WHERE state='running'",
                (now(),),
            )
            connection.execute("DELETE FROM image_references WHERE owner_type='project-transfer'")
            ids = [
                r[0]
                for r in connection.execute(
                    "SELECT id FROM project_transfers WHERE state IN ('failed','cancelled','succeeded','expired')"
                )
            ]
        for identifier in ids:
            self.cleanup(identifier)
        self.thread = threading.Thread(target=self.work, name="project-transfer", daemon=False)
        self.thread.start()

    def close(self) -> None:
        self.stop.set()
        self.wake.set()
        if self.thread:
            self.thread.join()

    def check(self, identifier: str) -> None:
        if self.stop.is_set() or self.get(identifier)["cancel_requested"]:
            raise BusinessError(409, "项目传输已取消或服务正在停止")

    def progress(self, identifier: str, completed: int, total: int) -> None:
        self.check(identifier)
        with self.db.connect(write=True) as connection:
            connection.execute(
                "UPDATE project_transfers SET completed=?,total=?,updated_at=? WHERE id=?",
                (completed, total, now(), identifier),
            )

    def cleanup(self, identifier: str) -> None:
        folder = self.folder(identifier)
        journal = folder / "published.json"
        if journal.exists():
            ids = [UUID(value).hex for value in json.loads(journal.read_text())]
            with self.db.connect() as connection:
                for image_id in ids:
                    if not connection.execute(
                        "SELECT 1 FROM images WHERE id=?", (image_id,)
                    ).fetchone():
                        self.files.original(image_id).unlink(missing_ok=True)
                        self.files.thumbnail(image_id).unlink(missing_ok=True)
            journal.unlink()
        with self.db.connect(write=True) as connection:
            connection.execute(
                "DELETE FROM image_references WHERE owner_type='project-transfer' AND owner_id=?",
                (identifier,),
            )
        row = self.get(identifier)
        if row["state"] == "succeeded" and row["direction"] == "export":
            return
        if folder.exists():
            shutil.rmtree(folder)

    def work(self) -> None:
        next_cleanup = 0.0
        while not self.stop.is_set():
            try:
                if time.monotonic() >= next_cleanup:
                    self.expire()
                    next_cleanup = time.monotonic() + 60
                if not self.process_one():
                    self.wake.wait(2)
                    self.wake.clear()
            except Exception:
                logger.exception("Project transfer worker failed")
                self.stop.wait(2)

    def process_one(self) -> bool:
        with self.db.connect(write=True) as connection:
            row = connection.execute(
                "SELECT * FROM project_transfers WHERE state IN ('queued','uploading') AND (state='queued' OR cancel_requested=1) ORDER BY created_at LIMIT 1"
            ).fetchone()
            if not row:
                return False
            identifier = row["id"]
            connection.execute(
                "UPDATE project_transfers SET state='running',updated_at=? WHERE id=?",
                (now(), identifier),
            )
        try:
            self.check(identifier)
            self.folder(identifier).mkdir(parents=True, exist_ok=True)
            if row["direction"] == "export":
                self.export(identifier, row["project_id"])
                self.check(identifier)
                with self.db.connect(write=True) as connection:
                    connection.execute(
                        "UPDATE project_transfers SET state='succeeded',updated_at=? WHERE id=?",
                        (now(), identifier),
                    )
            else:
                self.import_project(identifier, row["name"])
        except Exception as error:
            logger.exception("Project transfer %s failed", identifier)
            message = (
                error.message
                if isinstance(error, BusinessError)
                else (
                    "文件存储失败，请检查磁盘空间"
                    if isinstance(error, OSError)
                    else "项目包损坏或格式不符合要求，请重新导出后导入"
                )
            )
            with self.db.connect(write=True) as connection:
                connection.execute(
                    "UPDATE project_transfers SET state=?,error=?,updated_at=? WHERE id=?",
                    (
                        "cancelled" if self.get(identifier)["cancel_requested"] else "failed",
                        message,
                        now(),
                        identifier,
                    ),
                )
        finally:
            self.cleanup(identifier)
        return True

    def snapshot(self, identifier: str, project_id: str) -> ProjectPackage:
        with self.db.connect(write=True) as connection:
            project = require_project(connection, project_id)
            images = connection.execute(
                "SELECT i.*,(SELECT timestamp_seconds FROM video_frames WHERE item_id=i.id) AS timestamp_seconds FROM images i WHERE project_id=? AND deleted_at IS NULL ORDER BY created_at,id LIMIT ?",
                (project_id, MAX_IMAGES + 1),
            ).fetchall()
            if len(images) > MAX_IMAGES:
                raise BusinessError(422, "单个项目包最多包含 20,000 张图片，请拆分项目后导出")
            categories = [
                dict(row)
                for row in connection.execute(
                    "SELECT id,name,description,color FROM categories WHERE project_id=? ORDER BY created_at,id",
                    (project_id,),
                )
            ]
            batch_ids = {row["batch_id"] for row in images}
            batches = [
                dict(row)
                for row in connection.execute(
                    "SELECT id,name,created_at FROM imports WHERE project_id=? ORDER BY created_at,id",
                    (project_id,),
                )
                if row["id"] in batch_ids
            ]
            items = []
            for batch in batches:
                video = connection.execute(
                    "SELECT filename,sha256,size_bytes,duration_seconds,interval_seconds,start_seconds,end_seconds FROM video_imports WHERE batch_id=?",
                    (batch["id"],),
                ).fetchone()
                batch["video"] = dict(video) if video else None
            for row in images:
                annotation = Annotations.document(connection, row["id"])
                annotation.pop("updated_at", None)
                annotation["mutation_id"] = row["id"]
                items.append(
                    {
                        key: row[key]
                        for key in (
                            "id",
                            "batch_id",
                            "filename",
                            "sha256",
                            "size_bytes",
                            "width",
                            "height",
                            "created_at",
                            "timestamp_seconds",
                        )
                    }
                    | {"annotation": annotation}
                )
            package = ProjectPackage.model_validate(
                {
                    "project": {key: project[key] for key in ("name", "description", "task")},
                    "categories": categories,
                    "batches": batches,
                    "images": items,
                }
            )
            connection.executemany(
                "INSERT INTO image_references VALUES (?,'project-transfer',?)",
                [(image.id.hex, identifier) for image in package.images],
            )
        return package

    def export(self, identifier: str, project_id: str) -> None:
        package = self.snapshot(identifier, project_id)
        manifest = package.model_dump_json().encode()
        if len(manifest) > MAX_MANIFEST_BYTES:
            raise BusinessError(422, "项目标注清单过大，请拆分项目后导出")
        total_bytes = sum(item.size_bytes for item in package.images)
        if total_bytes + len(manifest) + (len(package.images) + 1) * 512 > MAX_PACKAGE_BYTES:
            raise BusinessError(422, "项目包超过 8 GB，请拆分项目后导出")
        if shutil.disk_usage(self.root).free < total_bytes + len(manifest) + 256 * 1024**2:
            raise BusinessError(507, "磁盘空间不足以生成项目包")
        target = self.folder(identifier) / "project.zip"
        self.progress(identifier, 0, len(package.images))
        with zipfile.ZipFile(
            target, "w", compression=zipfile.ZIP_STORED, allowZip64=True
        ) as archive:
            archive.writestr("project.json", manifest)
            for index, item in enumerate(package.images):
                self.check(identifier)
                digest = hashlib.sha256()
                size = 0
                with (
                    self.files.original(item.id.hex).open("rb") as source,
                    archive.open(f"images/{item.id.hex}", "w", force_zip64=True) as output,
                ):
                    while chunk := source.read(1024**2):
                        self.check(identifier)
                        size += len(chunk)
                        digest.update(chunk)
                        output.write(chunk)
                if size != item.size_bytes or digest.hexdigest() != item.sha256:
                    raise BusinessError(422, f"原图校验失败：{item.filename}")
                self.progress(identifier, index + 1, len(package.images))

    def read_package(self, archive: zipfile.ZipFile) -> ProjectPackage:
        members = archive.infolist()
        names = [entry.filename for entry in members]
        if len(members) > MAX_IMAGES + 1 or len(set(names)) != len(names):
            raise ValueError("Duplicate or excessive ZIP entries")
        manifest = archive.getinfo("project.json")
        if manifest.file_size > MAX_MANIFEST_BYTES:
            raise ValueError("Manifest too large")
        if any(
            entry.flag_bits & 1
            or entry.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
            or entry.is_dir()
            for entry in members
        ):
            raise ValueError("Unsupported ZIP entries")
        package = ProjectPackage.model_validate_json(archive.read(manifest))
        expected = {"project.json", *(f"images/{item.id.hex}" for item in package.images)}
        if set(names) != expected:
            raise ValueError("Unexpected or missing files in project package")
        for item in package.images:
            if archive.getinfo(f"images/{item.id.hex}").file_size != item.size_bytes:
                raise ValueError("Image size mismatch")
        return package

    def import_project(self, identifier: str, name: str) -> None:
        folder = self.folder(identifier)
        staged = ImageFiles(folder / "decoded")
        staged.prepare()

        def mapped(value: UUID) -> str:
            return uuid5(UUID(identifier), value.hex).hex

        with zipfile.ZipFile(folder / "input.zip") as archive:
            package = self.read_package(archive)
            total_bytes = sum(item.size_bytes for item in package.images)
            if shutil.disk_usage(folder).free < total_bytes + 256 * 1024**2:
                raise BusinessError(507, "磁盘空间不足以导入项目")
            self.progress(identifier, 0, len(package.images))
            media: dict[str, str] = {}
            for index, item in enumerate(package.images):
                self.check(identifier)
                image_id = mapped(item.id)
                with (
                    archive.open(f"images/{item.id.hex}") as source,
                    staged.staged(image_id).open("xb") as output,
                ):
                    shutil.copyfileobj(source, output, 1024**2)
                decoded = staged.decode(image_id, item.sha256)
                if (decoded.width, decoded.height) != (item.width, item.height):
                    raise ValueError("Image dimensions mismatch")
                media[image_id] = decoded.media_type
                self.progress(identifier, index + 1, len(package.images))
        # Publish the cleanup journal durably before moving any owned image files.
        journal = folder / "published.part"
        with journal.open("w", encoding="utf-8") as stream:
            json.dump([mapped(i.id) for i in package.images], stream)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(journal, folder / "published.json")
        self.check(identifier)
        stamp = now()
        try:
            with self.db.connect(write=True) as connection:
                if connection.execute(
                    "SELECT cancel_requested FROM project_transfers WHERE id=?", (identifier,)
                ).fetchone()[0]:
                    raise BusinessError(409, "项目导入已取消")
                connection.execute(
                    "INSERT INTO projects(id,name,name_key,description,task,created_at,updated_at,workspace_id) VALUES (?,?,?,?,?,?,?,(SELECT workspace_id FROM project_transfers WHERE id=?))",
                    (
                        identifier,
                        name,
                        name.casefold(),
                        package.project.description,
                        package.project.task,
                        stamp,
                        stamp,
                        identifier,
                    ),
                )
                for index, category in enumerate(package.categories):
                    connection.execute(
                        "INSERT INTO categories(id,project_id,name,name_key,color,created_at,description) VALUES (?,?,?,?,?,?,?)",
                        (
                            mapped(category.id),
                            identifier,
                            category.name,
                            category.name.casefold(),
                            category.color,
                            (
                                datetime.fromisoformat(stamp) + timedelta(microseconds=index)
                            ).isoformat(),
                            category.description,
                        ),
                    )
                for batch in package.batches:
                    connection.execute(
                        "INSERT INTO imports VALUES (?,?,?,?,?,?)",
                        (
                            mapped(batch.id),
                            identifier,
                            batch.name,
                            "completed",
                            batch.created_at.isoformat(),
                            stamp,
                        ),
                    )
                for batch in package.batches:
                    if batch.video is not None:
                        video = batch.video
                        frames = [
                            i.timestamp_seconds
                            for i in package.images
                            if i.batch_id == batch.id and i.timestamp_seconds is not None
                        ]
                        connection.execute(
                            "INSERT INTO video_imports(batch_id,interval_seconds,start_seconds,end_seconds,filename,sha256,size_bytes,status,duration_seconds,position_seconds,extracted) VALUES (?,?,?,?,?,?,?,'completed',?,?,?)",
                            (
                                mapped(batch.id),
                                video.interval_seconds,
                                video.start_seconds,
                                video.end_seconds,
                                safe_filename(video.filename),
                                video.sha256,
                                video.size_bytes,
                                video.duration_seconds,
                                max(frames, default=0),
                                len(frames),
                            ),
                        )
                for item in package.images:
                    image_id = mapped(item.id)
                    os.replace(staged.original(image_id), self.files.original(image_id))
                    os.replace(staged.thumbnail(image_id), self.files.thumbnail(image_id))
                    connection.execute(
                        "INSERT INTO images(id,project_id,batch_id,filename,sha256,size_bytes,width,height,media_type,created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                        (
                            image_id,
                            identifier,
                            mapped(item.batch_id),
                            safe_filename(item.filename),
                            item.sha256,
                            item.size_bytes,
                            item.width,
                            item.height,
                            media[image_id],
                            item.created_at.isoformat(),
                        ),
                    )
                    connection.execute(
                        "INSERT INTO import_items(id,batch_id,filename,sha256,size_bytes,state,image_id,created_at) VALUES (?,?,?,?,?,'succeeded',?,?)",
                        (
                            image_id,
                            mapped(item.batch_id),
                            safe_filename(item.filename),
                            item.sha256,
                            item.size_bytes,
                            image_id,
                            item.created_at.isoformat(),
                        ),
                    )
                    if item.timestamp_seconds is not None:
                        connection.execute(
                            "INSERT INTO video_frames VALUES (?,?)",
                            (image_id, item.timestamp_seconds),
                        )
                    annotation = item.annotation
                    state = (
                        "completed"
                        if annotation.objects
                        else "empty"
                        if annotation.state == "empty"
                        else "unannotated"
                    )
                    connection.execute(
                        "INSERT INTO annotations VALUES (?,?,?,?,?,?,?)",
                        (image_id, "detect", state, 1, image_id, "", stamp),
                    )
                    connection.executemany(
                        "INSERT INTO annotation_boxes VALUES (?,?,?,?,?,?,?,?)",
                        [
                            (
                                image_id,
                                mapped(box.id),
                                mapped(box.category_id),
                                box.x,
                                box.y,
                                box.width,
                                box.height,
                                ordinal,
                            )
                            for ordinal, box in enumerate(annotation.objects)
                        ],
                    )
                    if state != "unannotated":
                        connection.execute(
                            "INSERT INTO image_references VALUES (?,'annotation',?)",
                            (image_id, image_id),
                        )
                connection.execute(
                    "UPDATE project_transfers SET state='succeeded',project_id=?,updated_at=? WHERE id=?",
                    (identifier, stamp, identifier),
                )
        except sqlite3.IntegrityError as error:
            raise BusinessError(409, "项目名称已存在或数据冲突，请更换名称重新导入") from error

    def download(self, identifier: str) -> Path:
        path = self.folder(identifier) / "project.zip"
        with self.db.connect(write=True) as connection:
            row = connection.execute(
                "SELECT direction,state FROM project_transfers WHERE id=?", (identifier,)
            ).fetchone()
            if (
                not row
                or row["direction"] != "export"
                or row["state"] != "succeeded"
                or not path.is_file()
            ):
                raise BusinessError(409, "项目包尚未生成或已清理，请重新导出")
            os.utime(path, None)
        return path

    def expire(self) -> None:
        """Explicit maintenance, retaining downloadable packages for at least one day."""
        with self.db.connect() as connection:
            ids = [
                r[0]
                for r in connection.execute(
                    "SELECT id FROM project_transfers WHERE direction='export' AND state='succeeded'"
                )
            ]
        for identifier in ids:
            path = self.folder(identifier) / "project.zip"
            expired = False
            with self.db.connect(write=True) as connection:
                if path.exists() and time.time() - path.stat().st_mtime > 86400:
                    connection.execute(
                        "UPDATE project_transfers SET state='expired' WHERE id=?", (identifier,)
                    )
                    expired = True
            if expired:
                self.cleanup(identifier)
