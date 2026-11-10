"""Bounded binary decoder messages; status and JPEG travel as one complete packet."""

import json
import math
import struct
from typing import BinaryIO, NotRequired, TypedDict, cast

from ivistek_runtime.media import MAX_FRAGMENT_BYTES
from ivistek_runtime.video import MAX_FRAME_BYTES

HEADER = struct.Struct("!II")
MAX_STATUS_BYTES = 4096


class CaptureStatus(TypedDict):
    state: str
    error_code: str
    width: int
    height: int
    sequence: int
    updated: float
    kind: NotRequired[str]
    session_id: NotRequired[str]
    epoch: NotRequired[str]
    init: NotRequired[bool]
    keyframe: NotRequired[bool]


def write_packet(stream: BinaryIO, status: CaptureStatus, jpeg: bytes = b"") -> None:
    metadata = json.dumps(status, allow_nan=False).encode()
    limit = MAX_FRAGMENT_BYTES if status.get("kind") == "video" else MAX_FRAME_BYTES
    if len(metadata) > MAX_STATUS_BYTES or len(jpeg) > limit:
        raise ValueError("Capture packet exceeds transport bounds")
    stream.write(HEADER.pack(len(metadata), len(jpeg)))
    stream.write(metadata)
    if jpeg:
        stream.write(jpeg)
    stream.flush()


def read_exact(stream: BinaryIO, size: int) -> bytes:
    result = bytearray()
    while len(result) < size:
        chunk = stream.read(size - len(result))
        if not chunk:
            raise EOFError("Incomplete capture packet")
        result.extend(chunk)
    return bytes(result)


def read_packet(stream: BinaryIO) -> tuple[CaptureStatus, bytes] | None:
    first = stream.read(1)
    if not first:
        return None
    status_size, frame_size = HEADER.unpack(first + read_exact(stream, HEADER.size - 1))
    if not 0 < status_size <= MAX_STATUS_BYTES or frame_size > MAX_FRAGMENT_BYTES:
        raise ValueError("Invalid capture packet size")
    value = json.loads(read_exact(stream, status_size))
    if (
        not isinstance(value, dict)
        or value.get("state") not in {"connecting", "live", "retrying", "error", "ended"}
        or not isinstance(value.get("error_code"), str)
        or len(value["error_code"]) > 80
        or any(
            type(value.get(key)) is not int or value[key] < 0
            for key in ("width", "height", "sequence")
        )
        or max(value["width"], value["height"]) > 16384
        or not isinstance(value.get("updated"), (int, float))
        or not math.isfinite(value["updated"])
        or (frame_size and value["state"] != "live")
        or value.get("kind", "jpeg") not in {"jpeg", "video"}
        or (value.get("kind") != "video" and frame_size > MAX_FRAME_BYTES)
        or not isinstance(value.get("session_id", ""), str)
        or len(value.get("session_id", "")) > 32
        or (
            value.get("kind") == "video"
            and (
                not isinstance(value.get("epoch"), str)
                or len(value["epoch"]) != 32
                or type(value.get("init")) is not bool
                or type(value.get("keyframe")) is not bool
            )
        )
    ):
        raise ValueError("Invalid capture status")
    return cast(CaptureStatus, value), read_exact(stream, frame_size)
