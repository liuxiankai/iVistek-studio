"""HTTP boundaries for the platform's project and data capabilities."""

import asyncio
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Query, Request, Response
from fastapi.responses import FileResponse
from pydantic import Field

from .annotations.service import (
    AnnotationInput,
    Annotations,
    AnnotationState,
    ClearAnnotationsInput,
)
from .data.service import DataService
from .data.storage import MAX_FILE_BYTES
from .data.uploads import receive, safe_filename
from .data.video import MAX_VIDEO_BYTES, VideoOptions
from .projects.models import (
    BusinessError,
    Category,
    CategoryInput,
    Input,
    Project,
    ProjectInput,
)
from .projects.repository import Projects, require_project


class ArchiveInput(Input):
    archived: bool


class BatchInput(Input):
    name: str = Field(min_length=1, max_length=100)
    video: VideoOptions | None = None


class DeleteImagesInput(Input):
    image_ids: list[UUID] = Field(min_length=1, max_length=200)


def routes(projects: Projects, data: DataService) -> APIRouter:
    router = APIRouter(prefix="/api/projects")
    annotations = Annotations(data.db)

    @router.get("/{project_id}/quality")
    def quality(project_id: str) -> dict[str, object]:
        return annotations.quality(project_id)

    @router.get("/{project_id}/images/{image_id}/annotation")
    def get_annotation(project_id: str, image_id: str) -> dict[str, object]:
        return annotations.get(project_id, image_id)

    @router.put("/{project_id}/images/{image_id}/annotation")
    def save_annotation(
        project_id: str, image_id: str, values: AnnotationInput, request: Request
    ) -> dict[str, object]:
        return annotations.save(project_id, image_id, values, getattr(request.state, "actor", None))

    @router.get("/{project_id}/images/{image_id}")
    def get_image(project_id: str, image_id: str) -> dict[str, object]:
        return data.image(project_id, image_id)

    @router.get("")
    def list_projects(
        request: Request,
        search: str = Query("", max_length=80),
        archived: bool = False,
        page: int = Query(1, ge=1),
        page_size: int = Query(12, ge=1, le=60),
    ) -> dict[str, object]:
        actor = getattr(request.state, "actor", None)
        return projects.list_projects(
            search,
            archived,
            page,
            page_size,
            workspace=actor.workspace if actor else "default",
            member=actor.user if actor and not actor.manages else None,
        )

    @router.post("", status_code=201)
    def create_project(values: ProjectInput, request: Request) -> Project:
        actor = getattr(request.state, "actor", None)
        return projects.create(values, actor.workspace if actor else "default")

    @router.get("/{project_id}")
    def get_project(project_id: str, request: Request) -> Project:
        project = projects.get(project_id)
        project.access_role = getattr(request.state, "project_role", None)
        return project

    @router.put("/{project_id}")
    def update_project(project_id: str, values: ProjectInput) -> Project:
        return projects.update(project_id, values)

    @router.put("/{project_id}/archive")
    def archive_project(project_id: str, values: ArchiveInput) -> Project:
        return projects.archive(project_id, values.archived)

    @router.get("/{project_id}/categories")
    def categories(project_id: str) -> list[Category]:
        return projects.categories(project_id)

    @router.post("/{project_id}/categories", status_code=201)
    def add_category(project_id: str, values: CategoryInput) -> Category:
        return projects.save_category(project_id, values)

    @router.put("/{project_id}/categories/{category_id}")
    def edit_category(project_id: str, category_id: str, values: CategoryInput) -> Category:
        return projects.save_category(project_id, values, category_id)

    @router.delete("/{project_id}/categories/{category_id}", status_code=204)
    def delete_category(project_id: str, category_id: str) -> Response:
        projects.delete_category(project_id, category_id)
        return Response(status_code=204)

    @router.get("/{project_id}/imports")
    def batches(project_id: str) -> list[dict[str, object]]:
        return data.batches(project_id)

    @router.post("/{project_id}/imports", status_code=201)
    def create_batch(project_id: str, values: BatchInput) -> dict[str, object]:
        return data.create_batch(project_id, values.name, values.video)

    @router.get("/{project_id}/imports/{batch_id}")
    def batch(project_id: str, batch_id: str) -> dict[str, object]:
        return data.batch(project_id, batch_id)

    @router.get("/{project_id}/imports/{batch_id}/issues")
    def batch_issues(
        project_id: str,
        batch_id: str,
        page: int = Query(1, ge=1),
        page_size: int = Query(50, ge=1, le=100),
    ) -> dict[str, object]:
        return data.issues(project_id, batch_id, page, page_size)

    @router.put("/{project_id}/imports/{batch_id}/files/{item_id}", status_code=204)
    async def upload(
        project_id: str,
        batch_id: str,
        item_id: UUID,
        request: Request,
        filename: str = Query(min_length=1, max_length=240),
    ) -> Response:
        # Preflight rejects invalid batches before consuming potentially large bodies.
        def preflight() -> None:
            with data.db.connect() as connection:
                require_project(connection, project_id, editable=True)
                row = data._batch(connection, project_id, batch_id)
                if row["state"] != "uploading":
                    raise BusinessError(409, "该批次已结束上传")
                if connection.execute(
                    "SELECT 1 FROM video_imports WHERE batch_id=?", (batch_id,)
                ).fetchone():
                    raise BusinessError(409, "视频批次不接受图片上传")

        await asyncio.to_thread(preflight)
        filename = safe_filename(filename)
        async with receive(
            request, data.files.staging, MAX_FILE_BYTES, "单张图片不能超过 25 MB"
        ) as (temporary, sha, size):
            await asyncio.to_thread(
                data.accept,
                project_id,
                batch_id,
                item_id.hex,
                filename,
                sha,
                size,
                temporary,
            )
        return Response(status_code=204)

    @router.put("/{project_id}/imports/{batch_id}/video", status_code=204)
    async def upload_video(
        project_id: str,
        batch_id: str,
        request: Request,
        filename: str = Query(min_length=1, max_length=240),
    ) -> Response:
        def preflight() -> None:
            with data.db.connect() as connection:
                require_project(connection, project_id, editable=True)
                row = data._batch(connection, project_id, batch_id)
                if row["state"] != "uploading":
                    raise BusinessError(409, "该批次已结束上传")
                if not connection.execute(
                    "SELECT 1 FROM video_imports WHERE batch_id=?", (batch_id,)
                ).fetchone():
                    raise BusinessError(409, "请创建视频抽帧批次")

        await asyncio.to_thread(preflight)
        filename = safe_filename(filename)
        async with receive(
            request, data.files.staging, MAX_VIDEO_BYTES, "单个视频不能超过 2 GB"
        ) as (temporary, sha, size):
            await asyncio.to_thread(
                data.videos.accept, project_id, batch_id, filename, sha, size, temporary
            )
        return Response(status_code=204)

    @router.post("/{project_id}/imports/{batch_id}/submit")
    def submit(project_id: str, batch_id: str) -> dict[str, object]:
        return data.submit(project_id, batch_id)

    @router.post("/{project_id}/imports/{batch_id}/cancel")
    def cancel(project_id: str, batch_id: str) -> dict[str, object]:
        return data.cancel(project_id, batch_id)

    @router.get("/{project_id}/images")
    def images(
        project_id: str,
        search: str = Query("", max_length=240),
        batch_id: str = "",
        page: int = Query(1, ge=1),
        page_size: int = Query(48, ge=1, le=100),
        annotation_state: AnnotationState | Literal[""] = "",
        quality: Literal["", "tiny"] = "",
    ) -> dict[str, object]:
        return data.images(project_id, search, batch_id, page, page_size, annotation_state, quality)

    @router.get("/{project_id}/images/{image_id}/{variant}")
    def image_file(project_id: str, image_id: str, variant: str) -> FileResponse:
        with data.db.connect() as connection:
            item = connection.execute(
                "SELECT * FROM images WHERE project_id=? AND id=? AND (deleted_at IS NULL OR EXISTS (SELECT 1 FROM dataset_images WHERE image_id=images.id))",
                (project_id, image_id),
            ).fetchone()
        if item is None:
            raise BusinessError(404, "图片不存在或已移入回收站")
        if variant not in ("original", "thumbnail"):
            raise BusinessError(404, "图片资源不存在")
        path = (
            data.files.thumbnail(image_id)
            if variant == "thumbnail"
            else data.files.original(image_id)
        )
        if not path.is_file():
            raise BusinessError(404, "图片文件不可用")
        return FileResponse(
            path,
            media_type="image/jpeg" if variant == "thumbnail" else str(item["media_type"]),
            headers={"Cache-Control": "private, max-age=300", "X-Content-Type-Options": "nosniff"},
        )

    @router.post("/{project_id}/images/bulk-delete")
    def delete_images(project_id: UUID, values: DeleteImagesInput) -> dict[str, object]:
        return data.delete_images(
            project_id.hex, [identifier.hex for identifier in values.image_ids]
        )

    @router.post("/{project_id}/images/bulk-clear-annotations")
    def clear_annotations(project_id: UUID, values: ClearAnnotationsInput) -> dict[str, object]:
        return annotations.clear_many(project_id.hex, values)

    @router.delete("/{project_id}/images/{image_id}", status_code=204)
    def delete_image(project_id: str, image_id: str) -> Response:
        data.delete_image(project_id, image_id)
        return Response(status_code=204)

    return router
