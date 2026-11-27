"""Same-origin workbench API for reference-guided annotation."""

from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response

from ..projects.models import BusinessError
from .models import (
    FromAnnotation,
    JobInput,
    PolicyInput,
    ProfileInput,
    ReferenceInput,
    ReviewInput,
    SettingsInput,
)
from .service import AIAssistance


def ai_routes(service: AIAssistance) -> APIRouter:
    def same_origin(request: Request) -> None:
        if request.method not in ("GET", "HEAD"):
            origin = request.headers.get("origin")
            if request.headers.get("sec-fetch-site") == "cross-site" or (
                origin and origin != str(request.base_url).rstrip("/")
            ):
                raise BusinessError(403, "请从平台页面操作 AI 配置和任务")

    router = APIRouter(prefix="/api", dependencies=[Depends(same_origin)])
    resources = service.resources

    @router.get("/system/ai")
    def settings() -> dict:
        return resources.public_settings()

    @router.put("/system/ai")
    def save_settings(values: SettingsInput) -> dict:
        return resources.save_settings(values)

    @router.post("/system/ai/test")
    def test() -> dict:
        return resources.test_connection()

    @router.get("/projects/{project}/ai/policy")
    def policy(project: UUID) -> dict:
        return service.policy(project.hex)

    @router.put("/projects/{project}/ai/policy")
    def save_policy(project: UUID, values: PolicyInput) -> dict:
        return service.set_policy(project.hex, values.allowed)

    @router.get("/projects/{project}/categories/{category}/ai")
    def profile(project: UUID, category: UUID) -> dict:
        return resources.profile(project.hex, category.hex)

    @router.put("/projects/{project}/categories/{category}/ai")
    def save_profile(project: UUID, category: UUID, values: ProfileInput) -> dict:
        return resources.save_profile(project.hex, category.hex, values)

    @router.post("/projects/{project}/categories/{category}/ai/references")
    def add_reference(project: UUID, category: UUID, values: ReferenceInput) -> dict:
        return resources.add_reference(project.hex, category.hex, values)

    @router.post("/projects/{project}/categories/{category}/ai/from-annotation")
    def from_annotation(project: UUID, category: UUID, values: FromAnnotation) -> dict:
        return resources.from_annotation(project.hex, category.hex, values)

    @router.get("/projects/{project}/categories/{category}/ai/references/{reference}")
    def reference(project: UUID, category: UUID, reference: UUID) -> Response:
        return Response(
            resources.reference(project.hex, category.hex, reference.hex),
            media_type="image/jpeg",
            headers={"Cache-Control": "no-store"},
        )

    @router.delete("/projects/{project}/categories/{category}/ai/references/{reference}")
    def delete_reference(
        project: UUID, category: UUID, reference: UUID, revision: int = Query(ge=0)
    ) -> dict:
        return resources.delete_reference(project.hex, category.hex, reference.hex, revision)

    @router.post("/projects/{project}/ai/jobs")
    def create(project: UUID, values: JobInput) -> dict:
        return service.create(project.hex, values)

    @router.get("/projects/{project}/ai/jobs")
    def jobs(project: UUID, image_id: UUID | None = None) -> list[dict]:
        return service.list_jobs(project.hex, image_id.hex if image_id else None)

    @router.get("/projects/{project}/ai/jobs/{job}")
    def detail(project: UUID, job: UUID) -> dict:
        return service.detail(project.hex, job.hex)

    @router.post("/projects/{project}/ai/jobs/{job}/cancel")
    def cancel(project: UUID, job: UUID) -> dict:
        return service.cancel(project.hex, job.hex)

    @router.post("/projects/{project}/ai/jobs/{job}/items/{item}/retry")
    def retry(project: UUID, job: UUID, item: UUID) -> dict:
        return service.retry(project.hex, job.hex, item.hex)

    @router.post("/projects/{project}/ai/jobs/{job}/items/{item}/review")
    def review(project: UUID, job: UUID, item: UUID, values: ReviewInput) -> dict:
        return service.review(project.hex, job.hex, item.hex, values)

    return router
