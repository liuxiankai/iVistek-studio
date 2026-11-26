"""Build YOLO archives from frozen snapshots, verifying source bytes before export."""

import hashlib
import io
import json
import tempfile
import threading
import zipfile
from collections.abc import Callable, Iterator
from typing import BinaryIO, cast
from uuid import uuid4

from PIL import Image, ImageOps

from ..projects.models import BusinessError
from .models import SnapshotCategory, SnapshotImage
from .service import Datasets

MAX_EXPORT_BYTES = 10 * 1024**3


class DatasetExport:
    def __init__(self, datasets: Datasets) -> None:
        self.datasets = datasets
        self.slot = threading.BoundedSemaphore(1)

    def build(
        self,
        project_id: str,
        version_id: str,
        *,
        cancelled: Callable[[], bool] = lambda: False,
        progress: Callable[[int, int], None] = lambda done, total: None,
    ) -> BinaryIO:
        if not self.slot.acquire(blocking=False):
            raise BusinessError(429, "已有数据集正在打包，请稍后重试")
        try:
            archive = cast(BinaryIO, tempfile.TemporaryFile(mode="w+b"))
        except BaseException:
            self.slot.release()
            raise
        operation_id = uuid4().hex
        try:
            with self.datasets.db.connect(write=True) as connection:
                version = self.datasets.summary(
                    self.datasets.require_version(connection, project_id, version_id)
                )
                categories = [
                    SnapshotCategory.model_validate_json(row[0])
                    for row in connection.execute(
                        "SELECT snapshot_json FROM dataset_categories WHERE version_id=? ORDER BY class_index",
                        (version_id,),
                    )
                ]
                rows = connection.execute(
                    "SELECT image_id,split,snapshot_json FROM dataset_images WHERE version_id=? ORDER BY image_id",
                    (version_id,),
                ).fetchall()
                connection.executemany(
                    "INSERT INTO image_references VALUES (?,'dataset-export',?)",
                    [(row["image_id"], operation_id) for row in rows],
                )
            indices = {item.id: item.class_index for item in categories}
            total_size = 0
            with zipfile.ZipFile(
                archive, "w", compression=zipfile.ZIP_STORED, allowZip64=True
            ) as zipped:
                # Omitting path makes Ultralytics resolve against the YAML file's directory.
                yaml = "train: images/train\nval: images/val\n"
                if any(row["split"] == "test" for row in rows):
                    yaml += "test: images/test\n"
                yaml += "names:\n" + "".join(
                    f"  {item.class_index}: {json.dumps(item.name)}\n" for item in categories
                )
                zipped.writestr("data.yaml", yaml)
                manifest = {
                    "version": version,
                    "categories": [item.model_dump() for item in categories],
                    "images": [],
                }
                entries: list[dict[str, object]] = []
                progress(0, len(rows))
                for number, row in enumerate(rows, 1):
                    if cancelled():
                        raise BusinessError(409, "数据打包已停止")
                    snapshot = SnapshotImage.model_validate_json(row["snapshot_json"])
                    source = self.datasets.files.original(snapshot.id)
                    if source.stat().st_size != snapshot.size_bytes:
                        raise BusinessError(
                            409, f"原图内容校验失败：{snapshot.filename}，请检查存储后重试"
                        )
                    content = source.read_bytes()
                    if hashlib.sha256(content).hexdigest() != snapshot.sha256:
                        raise BusinessError(
                            409, f"原图内容校验失败：{snapshot.filename}，请检查存储后重试"
                        )
                    # Preserve already normalized bytes. Only unusual modes/orientations
                    # need a lossless conversion; never recompress JPEG or resize training data.
                    with Image.open(io.BytesIO(content)) as image:
                        passthrough = (
                            image.format in {"JPEG", "PNG"}
                            and image.mode == "RGB"
                            and image.getexif().get(274, 1) == 1
                        )
                        extension = "jpg" if passthrough and image.format == "JPEG" else "png"
                        image_path = f"images/{row['split']}/{snapshot.id}.{extension}"
                        if passthrough:
                            if image.size != (snapshot.width, snapshot.height):
                                raise BusinessError(
                                    409, f"图片尺寸与版本快照不一致：{snapshot.filename}"
                                )
                            zipped.writestr(zipfile.ZipInfo(image_path), content)
                        else:
                            self.write_normalized(zipped, image, image_path, snapshot)
                    progress(number, len(rows))
                    labels = "".join(
                        f"{indices[box.category_id.hex]} {box.x + box.width / 2:.10f} {box.y + box.height / 2:.10f} {box.width:.10f} {box.height:.10f}\n"
                        for box in snapshot.objects
                    )
                    zipped.writestr(f"labels/{row['split']}/{snapshot.id}.txt", labels)
                    entries.append(
                        {
                            "image_id": snapshot.id,
                            "image_path": image_path,
                            "filename": snapshot.filename,
                            "split": row["split"],
                            "source_sha256": snapshot.sha256,
                            "annotation_revision": snapshot.revision,
                            "source_video": snapshot.source_video,
                            "timestamp_seconds": snapshot.timestamp_seconds,
                        }
                    )
                    total_size = archive.tell()
                    if total_size > MAX_EXPORT_BYTES:
                        raise BusinessError(422, "导出包超过 10 GB，请按批次创建较小版本")
                manifest["images"] = entries
                zipped.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
                zipped.writestr(
                    "README.txt",
                    "YOLO detection dataset. Use data.yaml from this extracted directory.\nRGB JPEG/PNG bytes are preserved when orientation is normal; other images are normalized to RGB PNG. Empty label files are confirmed negatives.\nClass indices and annotations belong to this frozen version. See manifest.json for provenance.\n",
                )
            archive.seek(0)
            return archive
        except BaseException:
            archive.close()
            raise
        finally:
            try:
                with self.datasets.db.connect(write=True) as connection:
                    connection.execute(
                        "DELETE FROM image_references WHERE owner_type='dataset-export' AND owner_id=?",
                        (operation_id,),
                    )
            finally:
                self.slot.release()

    @staticmethod
    def write_normalized(
        zipped: zipfile.ZipFile, image: Image.Image, name: str, snapshot: SnapshotImage
    ) -> None:
        with ImageOps.exif_transpose(image) as oriented:
            if oriented.size != (snapshot.width, snapshot.height):
                raise BusinessError(409, f"图片尺寸与版本快照不一致：{snapshot.filename}")
            with oriented.convert("RGB") as rgb, zipped.open(name, "w", force_zip64=True) as output:
                rgb.save(output, format="PNG")


def archive_chunks(archive: BinaryIO) -> Iterator[bytes]:
    try:
        while chunk := archive.read(1024 * 1024):
            yield chunk
    finally:
        archive.close()
