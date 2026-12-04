"""HTTP upload and download boundaries for portable projects."""

import asyncio
from uuid import UUID

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse

from ..data.uploads import receive
from .models import BusinessError
from .transfer_models import MAX_PACKAGE_BYTES, TransferInput
from .transfers import ProjectTransfers


def transfer_routes(service: ProjectTransfers) -> APIRouter:
    router = APIRouter(prefix="/api/project-transfers")

    @router.get("")
    def history(request: Request) -> list[dict[str, object]]:
        return service.list(getattr(request.state, "actor", None))

    @router.post("", status_code=201)
    def create(values: TransferInput, request: Request) -> dict[str, object]:
        return service.create(values, getattr(request.state, "actor", None))

    @router.get("/{identifier}")
    def get(identifier: UUID) -> dict[str, object]:
        return service.get(identifier.hex)

    @router.put("/{identifier}/file")
    async def upload(identifier: UUID, request: Request) -> dict[str, object]:
        row = await asyncio.to_thread(service.get, identifier.hex)
        if row["direction"] != "import" or row["state"] not in (
            "uploading",
            "queued",
            "running",
            "succeeded",
        ):
            raise BusinessError(409, "该任务不能上传项目包")
        async with receive(request, service.root, MAX_PACKAGE_BYTES, "项目包不能超过 8 GB") as (
            path,
            sha,
            _,
        ):
            return await asyncio.to_thread(service.accept, identifier.hex, path, sha)

    @router.post("/{identifier}/cancel")
    def cancel(identifier: UUID) -> dict[str, object]:
        return service.cancel(identifier.hex)

    @router.get("/{identifier}/download")
    def download(identifier: UUID) -> FileResponse:
        return FileResponse(
            service.download(identifier.hex),
            media_type="application/zip",
            filename=f"ivistek-project-{identifier.hex[:8]}.zip",
        )

    return router
