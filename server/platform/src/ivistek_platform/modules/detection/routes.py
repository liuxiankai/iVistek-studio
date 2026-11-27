from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Response

from ..projects.models import BusinessError
from .models import ApplicationInput, DeleteInput, SelectionInput, StartInput
from .records import RecordPolicy, RecordQuery
from .repository import Repository
from .service import Detections


def detection_routes(repository: Repository, service: Detections) -> APIRouter:
    router = APIRouter(prefix="/api/detection")

    @router.get("/records")
    def records(query: Annotated[RecordQuery, Query()]) -> dict[str, object]:
        return repository.records.search(query)

    @router.get("/record-policy")
    def record_policy() -> dict[str, object]:
        return repository.records.policy()

    @router.put("/record-policy")
    def save_record_policy(values: RecordPolicy) -> dict[str, object]:
        return repository.records.save_policy(values)

    @router.get("/records/{session_id}/evidence")
    def evidence(
        session_id: UUID,
        page: int = Query(1, ge=1, le=100000),
        page_size: int = Query(20, ge=1, le=100),
    ) -> dict[str, object]:
        return repository.records.events(session_id.hex, page, page_size=page_size)

    @router.get("/records/{session_id}/evidence/{event_id}")
    def evidence_detail(session_id: UUID, event_id: int, response: Response) -> dict[str, object]:
        response.headers["Cache-Control"] = "no-store"
        return repository.records.event(session_id.hex, event_id)

    @router.get("/plugins")
    def plugins() -> list[dict[str, object]]:
        return repository.plugins.list()

    @router.get("/plugins/status")
    def plugin_status() -> list[dict[str, object]]:
        return repository.plugins.diagnostics()

    @router.get("/models/{model_id}/categories")
    def categories(model_id: UUID, project_id: UUID) -> list[dict[str, object]]:
        return repository.model_categories(project_id.hex, model_id.hex)

    @router.get("/apps")
    def applications(
        page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100)
    ) -> dict[str, object]:
        return repository.list_apps(page, page_size=page_size)

    @router.post("/apps", status_code=201)
    def create(values: ApplicationInput) -> dict[str, object]:
        return repository.save(values)

    @router.get("/apps/{app_id}")
    def application(app_id: str) -> dict[str, object]:
        return repository.get(app_id)

    @router.put("/apps/{app_id}")
    def update(app_id: str, values: ApplicationInput) -> dict[str, object]:
        return repository.save(values, app_id)

    @router.delete("/apps/{app_id}", status_code=204)
    def delete(app_id: str, values: DeleteInput) -> Response:
        repository.delete(app_id, values.revision)
        return Response(status_code=204)

    @router.post("/apps/{app_id}/sessions", status_code=201)
    def start(app_id: str, values: StartInput) -> dict[str, object]:
        if service.stop.is_set():
            raise BusinessError(503, "检测调度未运行，请重启平台后重试")
        return repository.start_session(app_id, values)

    @router.post("/apps/{app_id}/resolve")
    def resolve(app_id: str, values: SelectionInput) -> dict[str, object]:
        return repository.resolve(app_id, values)

    @router.get("/apps/{app_id}/sessions")
    def sessions(
        app_id: str, page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100)
    ) -> dict[str, object]:
        return repository.sessions(app_id, page, page_size=page_size)

    @router.get("/sessions/{session_id}")
    def session(session_id: str) -> dict[str, object]:
        return repository.get_session(session_id)

    @router.post("/sessions/{session_id}/stop")
    def stop(session_id: str) -> dict[str, object]:
        repository.finish(session_id, "stopped", "用户已停止检测")
        return repository.get_session(session_id)

    @router.get("/sessions/{session_id}/latest")
    def latest(session_id: str, response: Response, image: bool = True) -> dict[str, object] | None:
        response.headers["Cache-Control"] = "no-store"
        return service.latest(session_id, include_image=image)

    return router
