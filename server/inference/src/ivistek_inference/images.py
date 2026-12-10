"""Decode bounded images into contiguous BGR input without repeated full-image copies."""

import io
from typing import cast

import cv2
import numpy as np
from numpy.typing import NDArray
from PIL import Image, ImageOps


def decode_image(content: bytes) -> NDArray[np.uint8]:
    with Image.open(io.BytesIO(content)) as image:
        if image.width * image.height > 40_000_000 or getattr(image, "n_frames", 1) != 1:
            raise ValueError("图片像素过大或不是静态图片")
        # Use the fast JPEG path only when the image needs no orientation transform.
        # Preserve Pillow's handling of CMYK, transparency and EXIF in other formats.
        if (
            image.format == "JPEG"
            and image.mode in {"RGB", "L"}
            and image.getexif().get(274, 1) == 1
        ):
            decoded = cv2.imdecode(
                np.frombuffer(content, dtype=np.uint8),
                cv2.IMREAD_COLOR | cv2.IMREAD_IGNORE_ORIENTATION,
            )
            if (
                decoded is None
                or decoded.shape != (image.height, image.width, 3)
                or decoded.dtype != np.uint8
            ):
                raise ValueError("图片解码失败或尺寸不一致")
            return cast(NDArray[np.uint8], decoded)
        with ImageOps.exif_transpose(image) as oriented, oriented.convert("RGB") as rgb:
            return np.ascontiguousarray(np.asarray(rgb)[:, :, ::-1])
