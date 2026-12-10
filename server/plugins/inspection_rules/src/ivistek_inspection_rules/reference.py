"""CPU appearance and translation measurement for a calibrated, fixed view."""

import base64
from dataclasses import dataclass
from functools import lru_cache
from io import BytesIO
from typing import Self

import cv2
import numpy as np
from numpy.typing import NDArray
from PIL import Image, ImageOps
from pydantic import Field, model_validator

from .geometry import Config, Rect

PATCH = 64
MAX_PIXELS = 24_000_000


def read_frame(content: bytes) -> Image.Image:
    try:
        with Image.open(BytesIO(content)) as source:
            if source.width * source.height > MAX_PIXELS or getattr(source, "n_frames", 1) != 1:
                raise ValueError("请选择不超过 2400 万像素的单张图片")
            with ImageOps.exif_transpose(source) as oriented:
                return oriented.convert("RGB")
    except (OSError, SyntaxError, Image.DecompressionBombError) as error:
        raise ValueError("无法读取检测画面，请使用有效的图片") from error


@lru_cache(maxsize=128)
def read_patch(encoded: str) -> NDArray[np.uint8]:
    try:
        with Image.open(BytesIO(base64.b64decode(encoded, validate=True))) as image:
            if image.format != "PNG" or image.size != (PATCH, PATCH) or image.mode != "RGB":
                raise ValueError("基准样本格式无效，请重新框选")
            pixels = np.asarray(image, dtype=np.uint8)
    except (OSError, SyntaxError, Image.DecompressionBombError) as error:
        raise ValueError("无法解码基准样本") from error
    if pixels.std(axis=(0, 1)).max() < 7:
        raise ValueError("选区缺少外观特征，请同时框入图案或边缘")
    return pixels


class ReferenceSample(Config):
    frame_width: int = Field(ge=8, le=MAX_PIXELS)
    frame_height: int = Field(ge=8, le=MAX_PIXELS)
    region: Rect
    thumbnail: str = Field(min_length=16, max_length=18_000, repr=False)

    @model_validator(mode="after")
    def valid(self) -> Self:
        if self.frame_width * self.frame_height > MAX_PIXELS:
            raise ValueError("基准图尺寸超出上限")
        coordinates(self.region, self.frame_width, self.frame_height)
        read_patch(self.thumbnail)
        return self


class ReferenceCheck(Config):
    sample: ReferenceSample
    min_similarity: int = Field(default=85, ge=50, le=100)
    max_shift: int = Field(default=8, ge=0, le=40)


def coordinates(region: Rect, width: int, height: int) -> tuple[int, int, int, int]:
    x, y = round(region.x * width), round(region.y * height)
    w = min(width, round((region.x + region.width) * width)) - x
    h = min(height, round((region.y + region.height) * height)) - y
    if min(w, h) < 8:
        raise ValueError("选区过小，请框选至少 8 × 8 像素的外观区域")
    return x, y, w, h


def calibrate_reference(content: bytes, region: Rect) -> ReferenceSample:
    with read_frame(content) as image:
        x, y, w, h = coordinates(region, *image.size)
        with (
            image.resize((PATCH, PATCH), Image.Resampling.BILINEAR, (x, y, x + w, y + h)) as patch,
            BytesIO() as out,
        ):
            patch.save(out, format="PNG")
            return ReferenceSample(
                frame_width=image.width,
                frame_height=image.height,
                region=region,
                thumbnail=base64.b64encode(out.getvalue()).decode("ascii"),
            )


@dataclass(frozen=True)
class ReferenceMatch:
    score: float
    dx: float
    dy: float
    region: Rect


def match_reference(check: ReferenceCheck, content: bytes) -> ReferenceMatch:
    sample = check.sample
    patch = read_patch(sample.thumbnail)
    with read_frame(content) as image:
        width, height = image.size
        if abs((width / height) / (sample.frame_width / sample.frame_height) - 1) > 0.015:
            raise ValueError("待检画面与基准图的宽高比不同，请使用同一机位和画幅重新标定")
        x, y, w, h = coordinates(sample.region, width, height)
        # Work on a bounded grid around the expected location, retaining its exact sample phase.
        left, right = min(PATCH // 2, x * PATCH // w), min(PATCH // 2, (width - x - w) * PATCH // w)
        top, bottom = (
            min(PATCH // 2, y * PATCH // h),
            min(PATCH // 2, (height - y - h) * PATCH // h),
        )
        bounds = (
            x - left * w / PATCH,
            y - top * h / PATCH,
            x + w + right * w / PATCH,
            y + h + bottom * h / PATCH,
        )
        with image.resize(
            (PATCH + left + right, PATCH + top + bottom), Image.Resampling.BILINEAR, bounds
        ) as search:
            pixels = np.asarray(search)
            correlation = cv2.matchTemplate(pixels, patch, cv2.TM_CCOEFF_NORMED)
            squared_error = cv2.matchTemplate(pixels, patch, cv2.TM_SQDIFF)
    # Structure rejects a blank surface. RGB error also distinguishes similarly shaped marks of a different colour.
    similarity = np.clip(correlation, 0, 1) * (
        1 - np.sqrt(np.maximum(0, squared_error) / patch.size) / 255
    )
    peak = float(similarity.max())
    rows, cols = np.nonzero(similarity >= peak - 0.00001)
    nearest = np.argmin((rows - top) ** 2 + (cols - left) ** 2)
    dx, dy = int(cols[nearest]) - left, int(rows[nearest]) - top
    return ReferenceMatch(
        round(100 * peak, 1),
        round(100 * dx / PATCH, 1),
        round(100 * dy / PATCH, 1),
        Rect(
            x=(x + dx * w / PATCH) / width,
            y=(y + dy * h / PATCH) / height,
            width=w / width,
            height=h / height,
        ),
    )
