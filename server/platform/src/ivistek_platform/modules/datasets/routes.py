from typing import Literal

from fastapi import APIRouter, Query, Response
from fastapi.responses import StreamingResponse
from starlette.background import BackgroundTask

from .export import DatasetExport, archive_chunks
from .models import DatasetCreate, DatasetOptions
from .service import Datasets


def dataset_routes(datasets: Datasets) -> APIRouter:
    router = APIRouter(prefix="/api/projects/{project_id}/datasets")
    exporter = DatasetExport(datasets)

    @router.post("/preview")
    def preview(project_id: str, values: DatasetOptions) -> dict[str, object]:
        return datasets.preview(project_id, values)

    @router.post("", status_code=201)
    def create(project_id: str, values: DatasetCreate) -> dict[str, object]:
        return datasets.create(project_id, values)

    @router.get("")
    def versions(
        project_id: str, page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100)
    ) -> dict[str, object]:
        return datasets.list(project_id, page, page_size=page_size)

    @router.get("/{version_id}")
    def version(project_id: str, version_id: str) -> dict[str, object]:
        return datasets.get(project_id, version_id)

    @router.get("/{version_id}/images")
    def images(
        project_id: str,
        version_id: str,
        split: Literal["", "train", "val", "test"] = "",
        page: int = Query(1, ge=1),
        page_size: int = Query(48, ge=1, le=100),
    ) -> dict[str, object]:
        return datasets.images(project_id, version_id, split, page, page_size=page_size)

    @router.delete("/{version_id}", status_code=204)
    def delete(project_id: str, version_id: str) -> Response:
        datasets.delete(project_id, version_id)
        return Response(status_code=204)

    @router.get("/{version_id}/export")
    def export(project_id: str, version_id: str) -> StreamingResponse:
        archive = exporter.build(project_id, version_id)
        return StreamingResponse(
            archive_chunks(archive),
            media_type="application/zip",
            headers={
                "Content-Disposition": f'attachment; filename="dataset-{version_id}.zip"',
                "Cache-Control": "no-store",
            },
            background=BackgroundTask(archive.close),
        )

    return router
