"""Local video extraction with bounded output and restart-stable frame identities."""

import hashlib
import math
import sqlite3
import threading
from contextlib import ExitStack
from pathlib import Path
from time import monotonic
from uuid import NAMESPACE_URL, uuid5

import av
from pydantic import Field, model_validator

from ...infrastructure.database import Database
from ..projects.models import BusinessError, Input, now
from ..projects.repository import require_project
from .storage import MAX_FILE_BYTES, MAX_PIXELS, ImageFiles

MAX_VIDEO_BYTES = 2 * 1024**3
MAX_FRAMES = 5000
MAX_SECONDS = 7200
MAX_OUTPUT_BYTES = 2 * 1024**3


class VideoOptions(Input):
    interval_seconds: float = Field(default=1, ge=0.1, le=3600, allow_inf_nan=False)
    start_seconds: float = Field(default=0, ge=0, lt=MAX_SECONDS, allow_inf_nan=False)
    end_seconds: float | None = Field(default=None, gt=0, le=MAX_SECONDS, allow_inf_nan=False)

    @model_validator(mode="after")
    def valid_range(self) -> "VideoOptions":
        if self.end_seconds is not None:
            if self.end_seconds <= self.start_seconds:
                raise ValueError("结束时间必须晚于开始时间")
            if (
                math.ceil((self.end_seconds - self.start_seconds) / self.interval_seconds)
                > MAX_FRAMES
            ):
                raise ValueError("抽帧数量不能超过 5000 张")
        return self


class VideoImports:
    def __init__(self, db: Database, files: ImageFiles, stop: threading.Event) -> None:
        self.db, self.files, self.stop = db, files, stop

    def source(self, batch_id: str) -> Path:
        return self.files.staging / f"{batch_id}.video"

    def accept(
        self, project_id: str, batch_id: str, filename: str, sha: str, size: int, temporary: Path
    ) -> None:
        with self.db.connect(write=True) as connection:
            require_project(connection, project_id, editable=True)
            row = connection.execute(
                "SELECT v.*,i.state FROM video_imports v JOIN imports i ON i.id=v.batch_id WHERE i.id=? AND i.project_id=?",
                (batch_id, project_id),
            ).fetchone()
            if row is None:
                raise BusinessError(404, "视频批次不存在")
            if row["state"] != "uploading":
                raise BusinessError(409, "该批次已结束上传")
            if row["sha256"]:
                if row["sha256"] == sha and row["filename"] == filename:
                    return
                raise BusinessError(409, "每个视频批次只能上传一个视频，请创建新批次")
            temporary.replace(self.source(batch_id))
            connection.execute(
                "UPDATE video_imports SET filename=?,sha256=?,size_bytes=? WHERE batch_id=?",
                (filename, sha, size, batch_id),
            )

    def active(self, batch_id: str) -> bool:
        if self.stop.is_set():
            return False
        with self.db.connect() as connection:
            row = connection.execute("SELECT state FROM imports WHERE id=?", (batch_id,)).fetchone()
            return bool(row and row["state"] in ("queued", "running"))

    def clean_sources(self) -> None:
        for path in self.files.staging.glob("*.video"):
            # Serialize with accept(): a new upload must not be removed using a stale snapshot.
            with self.db.connect(write=True) as connection:
                active = connection.execute(
                    "SELECT 1 FROM imports i JOIN video_imports v ON i.id=v.batch_id "
                    "WHERE i.id=? AND i.state IN ('uploading','queued','running') AND v.status='pending'",
                    (path.stem,),
                ).fetchone()
                if not active:
                    path.unlink(missing_ok=True)

    def extract(self, batch_id: str, video: sqlite3.Row) -> None:
        try:
            self._extract(batch_id, video)
        except (av.FFmpegError, OSError, ValueError, EOFError) as error:
            detail = (
                str(error)
                if isinstance(error, ValueError) and not isinstance(error, av.FFmpegError)
                else "视频读取或解码失败，请检查文件完整性和磁盘空间后重新导入"
            )
            with self.db.connect(write=True) as connection:
                connection.execute(
                    "UPDATE video_imports SET status='failed',error=? WHERE batch_id=?",
                    (detail, batch_id),
                )
        finally:
            self.clean_sources()

    def _extract(self, batch_id: str, video: sqlite3.Row) -> None:
        source_digest = hashlib.sha256()
        with self.source(batch_id).open("rb") as source:
            for chunk in iter(lambda: source.read(1024 * 1024), b""):
                if not self.active(batch_id):
                    return
                source_digest.update(chunk)
        if source_digest.hexdigest() != video["sha256"]:
            raise ValueError("视频内容校验失败，请重新导入")
        # Restrict formats and protocols: importing a local file must never open URLs or playlists.
        open_options = {
            "protocol_whitelist": "file",
            "format_whitelist": "mov,matroska,webm,avi",
        }
        with ExitStack() as stack:
            container = stack.enter_context(
                av.open(str(self.source(batch_id)), options=open_options)
            )
            if not container.streams.video:
                raise ValueError("文件中没有可解码的视频画面")
            stream = container.streams.video[0]
            stream.codec_context.thread_count = 2
            if stream.codec_context.width * stream.codec_context.height > MAX_PIXELS:
                raise ValueError("视频画面超过 4000 万像素，请缩小后导入")
            duration = (
                float(stream.duration * stream.time_base)
                if stream.duration is not None and stream.time_base is not None
                else float(container.duration / av.time_base)
                if container.duration
                else None
            )
            start, interval = video["start_seconds"], video["interval_seconds"]
            end = video["end_seconds"]
            if duration is not None:
                if duration <= start:
                    raise ValueError("开始时间已超出视频时长")
                end = min(end, duration) if end is not None else duration
            if end is not None:
                if end > MAX_SECONDS:
                    raise ValueError("请设置抽帧结束时间，最大支持视频前 2 小时")
                if math.ceil((end - start) / interval) > MAX_FRAMES:
                    raise ValueError("预计超过 5000 张，请增大抽帧间隔或缩短时间范围")
            with self.db.connect(write=True) as connection:
                connection.execute(
                    "UPDATE video_imports SET duration_seconds=? WHERE batch_id=?",
                    (duration, batch_id),
                )
                existing = {
                    row[0]
                    for row in connection.execute(
                        "SELECT id FROM import_items WHERE batch_id=?", (batch_id,)
                    )
                }
                output_size = connection.execute(
                    "SELECT coalesce(sum(size_bytes),0) FROM import_items WHERE batch_id=?",
                    (batch_id,),
                ).fetchone()[0]
            origin = float((stream.start_time or 0) * stream.time_base) if stream.time_base else 0.0
            if start > 0 and stream.time_base:
                try:
                    # Decode from the preceding keyframe; keep exact timestamp filtering
                    # below so frame identities and restart/dedup behaviour stay stable.
                    container.seek(
                        math.floor((start + origin) / stream.time_base),
                        stream=stream,
                        backward=True,
                        any_frame=False,
                    )
                except av.FFmpegError:
                    # Some accepted files have no usable seek index. Reopen cleanly
                    # and retain sequential extraction rather than rejecting them.
                    container.close()
                    container = stack.enter_context(
                        av.open(str(self.source(batch_id)), options=open_options)
                    )
                    stream = container.streams.video[0]
                    stream.codec_context.thread_count = 2
            sample = 0
            next_time = start
            last_position = -1.0
            last_progress = monotonic()
            for frame in container.decode(stream):
                if not self.active(batch_id):
                    return
                if frame.pts is None or frame.time_base is None:
                    raise ValueError("视频缺少时间戳，无法按时间间隔抽帧，请先转码")
                position = float(frame.pts * frame.time_base) - origin
                if not math.isfinite(position) or position + 0.001 < last_position:
                    raise ValueError("视频时间戳异常，请先转码后导入")
                last_position = position
                # Report decoding even while skipping toward the start or the next sample.
                # Bound writes to twice per second for long ranges / sparse extraction.
                if monotonic() - last_progress >= 0.5:
                    with self.db.connect(write=True) as connection:
                        connection.execute(
                            "UPDATE video_imports SET position_seconds=? WHERE batch_id=?",
                            (max(0.0, position), batch_id),
                        )
                    last_progress = monotonic()
                if end is not None and position >= end - 0.000001:
                    break
                if position >= MAX_SECONDS:
                    raise ValueError("视频超过 2 小时，请设置抽帧时间范围")
                if frame.width * frame.height > MAX_PIXELS:
                    raise ValueError("视频画面超过 4000 万像素")
                if position + 0.000001 < next_time:
                    continue
                # Missing/VFR timestamps do not cause a burst of adjacent catch-up frames.
                next_time = (
                    start + (math.floor((position - start + 0.000001) / interval) + 1) * interval
                )
                if sample >= MAX_FRAMES:
                    raise ValueError("抽帧超过 5000 张，请增大间隔或缩短时间范围")
                identifier = uuid5(NAMESPACE_URL, f"ivistek:{batch_id}:{sample}").hex
                sample += 1
                if identifier in existing:
                    continue
                temporary = self.files.staging / f"{identifier}.part"
                try:
                    with frame.to_image() as image:
                        if frame.rotation:
                            with image.rotate(frame.rotation, expand=True) as oriented:
                                oriented.save(temporary, format="JPEG", quality=95)
                        else:
                            image.save(temporary, format="JPEG", quality=95)
                    size = temporary.stat().st_size
                    if size > MAX_FILE_BYTES or output_size + size > MAX_OUTPUT_BYTES:
                        raise ValueError(
                            "抽帧图片超过单张 25 MB 或本批 2 GB 上限，请缩短范围或降低视频分辨率"
                        )
                    digest = hashlib.sha256(temporary.read_bytes()).hexdigest()
                    filename = (
                        f"{Path(video['filename']).stem[:160]}_{position:.3f}s_{sample:05d}.jpg"
                    )
                    with self.db.connect(write=True) as connection:
                        state = connection.execute(
                            "SELECT state FROM imports WHERE id=?", (batch_id,)
                        ).fetchone()[0]
                        if state == "cancelled" or self.stop.is_set():
                            return
                        temporary.replace(self.files.staged(identifier))
                        connection.execute(
                            "INSERT INTO import_items(id,batch_id,filename,sha256,size_bytes,state,created_at) VALUES (?,?,?,?,?,'pending',?)",
                            (identifier, batch_id, filename, digest, size, now()),
                        )
                        connection.execute(
                            "INSERT INTO video_frames VALUES (?,?)", (identifier, position)
                        )
                        connection.execute(
                            "UPDATE video_imports SET extracted=?,position_seconds=? WHERE batch_id=?",
                            (sample, position, batch_id),
                        )
                    output_size += size
                finally:
                    temporary.unlink(missing_ok=True)
            if not sample:
                raise ValueError("所选时间范围内没有可提取的画面")
            with self.db.connect(write=True) as connection:
                connection.execute(
                    "UPDATE video_imports SET status='completed' WHERE batch_id=?", (batch_id,)
                )
