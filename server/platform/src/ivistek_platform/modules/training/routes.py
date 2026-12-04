import grpc
from fastapi import APIRouter, Query, Request
from fastapi.responses import FileResponse

from .exports import ExportCreate, summary
from .models import TrainingCreate
from .service import TrainingService


def training_routes(service: TrainingService) -> APIRouter:
    router = APIRouter(prefix="/api")

    @router.get("/training/environment")
    def environment() -> dict[str, object]:
        try:
            return service.client.info() | {"reachable": True}
        except grpc.RpcError:
            return {
                "reachable": False,
                "installed": False,
                "engine_version": "",
                "message": "无法连接训练服务，请检查运行状态。",
            }

    @router.post("/projects/{project_id}/training", status_code=201)
    def create(project_id: str, values: TrainingCreate, request: Request) -> dict[str, object]:
        actor = getattr(request.state, "actor", None)
        return service.create(project_id, values, actor.user if actor else None)

    @router.get("/projects/{project_id}/training")
    def tasks(
        project_id: str, page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100)
    ) -> dict[str, object]:
        return service.list(project_id, page, page_size=page_size)

    @router.get("/projects/{project_id}/training/{job_id}")
    def task(project_id: str, job_id: str) -> dict[str, object]:
        return service.get(project_id, job_id)

    @router.post("/projects/{project_id}/training/{job_id}/cancel")
    def cancel(project_id: str, job_id: str) -> dict[str, object]:
        return service.cancel(project_id, job_id)

    @router.get("/projects/{project_id}/models")
    def models(
        project_id: str, page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100)
    ) -> dict[str, object]:
        return service.models(project_id, page, page_size=page_size)

    @router.get("/projects/{project_id}/models/{model_id}/download")
    def download(project_id: str, model_id: str) -> FileResponse:
        return FileResponse(
            service.model_file(project_id, model_id),
            filename=f"{model_id}-best.pt",
            media_type="application/octet-stream",
        )

    @router.get("/projects/{project_id}/models/{model_id}")
    def model(project_id: str, model_id: str) -> dict[str, object]:
        return service.model(project_id, model_id)

    export_path = "/projects/{project_id}/models/{model_id}/exports"

    @router.post(export_path, status_code=201)
    def create_export(project_id: str, model_id: str, values: ExportCreate) -> dict[str, object]:
        return service.exports.create(project_id, model_id, values)

    @router.get(export_path)
    def exports(
        project_id: str,
        model_id: str,
        page: int = Query(1, ge=1),
        page_size: int = Query(20, ge=1, le=100),
    ) -> dict[str, object]:
        return service.exports.list(project_id, model_id, page, page_size=page_size)

    @router.get(export_path + "/{export_id}")
    def export_detail(project_id: str, model_id: str, export_id: str) -> dict[str, object]:
        return summary(service.exports.get(project_id, model_id, export_id))

    @router.post(export_path + "/{export_id}/cancel")
    def cancel_export(project_id: str, model_id: str, export_id: str) -> dict[str, object]:
        return service.exports.cancel(project_id, model_id, export_id)

    @router.get(export_path + "/{export_id}/download")
    def download_export(project_id: str, model_id: str, export_id: str) -> FileResponse:
        return FileResponse(
            service.exports.file(project_id, model_id, export_id),
            filename=f"{model_id}-{export_id}.onnx",
            media_type="application/octet-stream",
        )

    return router
