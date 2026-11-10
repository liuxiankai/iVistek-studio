"""Owned files and bounded image decoding, separate from requests and database operations."""

import hashlib
import os
import warnings
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageOps, UnidentifiedImageError

MAX_FILE_BYTES = 25 * 1024 * 1024
MAX_PIXELS = 40_000_000
FORMATS = {"JPEG": "image/jpeg", "PNG": "image/png", "BMP": "image/bmp", "WEBP": "image/webp"}


@dataclass(frozen=True)
class DecodedImage:
    width: int
    height: int
    media_type: str


class ImageFiles:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.staging = root / "staging"
        self.originals = root / "originals"
        self.thumbnails = root / "thumbnails"

    def prepare(self) -> None:
        for path in (self.staging, self.originals, self.thumbnails):
            path.mkdir(parents=True, exist_ok=True)

    def staged(self, identifier: str) -> Path:
        return self.staging / f"{identifier}.upload"

    def original(self, identifier: str) -> Path:
        return self.originals / identifier

    def thumbnail(self, identifier: str) -> Path:
        return self.thumbnails / f"{identifier}.jpg"

    def decode(self, identifier: str, expected_sha: str) -> DecodedImage:
        source = self.staged(identifier)
        # A crash after atomic publish but before DB commit resumes from the owned original.
        if not source.exists():
            source = self.original(identifier)
        digest = hashlib.sha256()
        with source.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
        if digest.hexdigest() != expected_sha:
            raise ValueError("文件内容校验失败，请重新导入")
        temporary = self.thumbnail(identifier).with_suffix(".tmp")
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("error", Image.DecompressionBombWarning)
                with Image.open(source) as image:
                    media = FORMATS.get(image.format or "")
                    if not media or getattr(image, "n_frames", 1) != 1:
                        raise ValueError("仅支持静态 JPEG、PNG、BMP、WebP 图片")
                    if image.width * image.height > MAX_PIXELS:
                        raise ValueError("图片超过 4000 万像素，请缩小后导入")
                    image.load()
                    oriented = ImageOps.exif_transpose(image)
                    try:
                        width, height = oriented.size
                        oriented.thumbnail((384, 384))
                        rgb = oriented.convert("RGB")
                        try:
                            rgb.save(temporary, format="JPEG", quality=82)
                        finally:
                            rgb.close()
                    finally:
                        oriented.close()
            os.replace(temporary, self.thumbnail(identifier))
            if source != self.original(identifier):
                os.replace(source, self.original(identifier))
            return DecodedImage(width, height, media)
        except (
            UnidentifiedImageError,
            Image.DecompressionBombError,
            Image.DecompressionBombWarning,
        ) as error:
            raise ValueError("图片损坏、格式不支持或像素过大") from error
        finally:
            temporary.unlink(missing_ok=True)
