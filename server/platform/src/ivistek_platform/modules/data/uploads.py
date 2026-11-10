"""Stream uploads to owned staging without buffering the request in memory."""

import asyncio
import hashlib
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Request

from ..projects.models import BusinessError, new_id


def safe_filename(filename: str) -> str:
    filename = Path(filename.replace("\\", "/")).name.strip()
    if not filename or any(ord(character) < 32 for character in filename):
        raise BusinessError(422, "文件名无效")
    return filename


@asynccontextmanager
async def receive(
    request: Request, staging: Path, limit: int, limit_message: str
) -> AsyncIterator[tuple[Path, str, int]]:
    content_length = request.headers.get("content-length")
    if content_length and (not content_length.isdecimal() or int(content_length) > limit):
        raise BusinessError(413, limit_message)
    temporary = staging / f"{new_id()}.part"
    size, digest = 0, hashlib.sha256()
    try:
        with temporary.open("xb") as target:
            async for chunk in request.stream():
                size += len(chunk)
                if size > limit:
                    raise BusinessError(413, limit_message)
                await asyncio.to_thread(target.write, chunk)
                digest.update(chunk)
            target.flush()
            await asyncio.to_thread(os.fsync, target.fileno())
        if not size:
            raise BusinessError(422, "文件内容为空")
        yield temporary, digest.hexdigest(), size
    finally:
        temporary.unlink(missing_ok=True)
