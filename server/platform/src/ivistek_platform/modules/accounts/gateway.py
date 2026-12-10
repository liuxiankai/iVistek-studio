"""Default-deny permissions for the team-facing HTTP gateway."""

from uuid import UUID

from fastapi import Request

from ...infrastructure.database import Database
from ..projects.models import BusinessError
from .service import Accounts, can_use_inspection, event, project_role

COOKIE = "ivistek_session"
PUBLIC = {"/api/account/session", "/api/account/login", "/api/account/accept", "/api/account/setup"}
PLATFORM_RESOURCES = {
    "/api/system",
    "/api/storage",
    "/api/assistant",
}

# Use the matched route template, never the client-supplied URL or a menu label.
READ = set(
    """/ /quality /categories /images /images/{image_id}
/images/{image_id}/{variant} /images/{image_id}/annotation /images/{image_id}/references
/imports /imports/{batch_id} /imports/{batch_id}/issues /recycle-bin /recycle-bin/{image_id}/thumbnail
/datasets /datasets/{version_id} /datasets/{version_id}/images /datasets/{version_id}/references
/training /training/{job_id} /models /models/{model_id}
/validations /validations/{run_id} /validations/{run_id}/images /validations/{run_id}/images/{image_id}
/validations/{run_id}/thresholds /validations/{run_id}/threshold-comparison
/validation-baseline /validations/{run_id}/comparison /validations/{run_id}/comparison-candidates
/validations/{run_id}/review-comparison /reviews /reviews/{run_id}/{image_id}""".split()
)
ENGINEER = set(
    """POST:/imports PUT:/imports/{batch_id}/files/{item_id} PUT:/imports/{batch_id}/video
POST:/imports/{batch_id}/submit POST:/imports/{batch_id}/cancel POST:/datasets/preview POST:/datasets
POST:/training POST:/training/{job_id}/cancel POST:/validations POST:/validations/{run_id}/cancel
POST:/validations/{run_id}/thresholds POST:/validations/{run_id}/threshold-sweep
POST:/validations/{run_id}/reviews POST:/validations/{run_id}/new-issue-reviews
PUT:/reviews/{run_id}/{image_id} PUT:/validation-baseline""".split()
)
LEAD = set(
    """PUT:/ DELETE:/ PUT:/archive POST:/categories PUT:/categories/{category_id} DELETE:/categories/{category_id}
POST:/images/bulk-delete POST:/images/bulk-clear-annotations DELETE:/images/{image_id}
GET:/datasets/{version_id}/export GET:/models/{model_id}/download POST:/models/{model_id}/exports
GET:/models/{model_id}/exports GET:/models/{model_id}/exports/{export_id}
GET:/models/{model_id}/exports/{export_id}/download POST:/models/{model_id}/exports/{export_id}/cancel
GET:/datasets/{version_id}/deletion-preview POST:/datasets/{version_id}/delete
POST:/recycle-bin/purge-preview POST:/recycle-bin/restore POST:/recycle-bin/purge""".split()
)
INSPECTION_MANAGER = {"POST:/devices", "POST:/devices/{device}/cameras"}
INSPECTION_ENGINEER = set(
    """GET:/ POST:/workflow-check POST:/reference-sample POST:/templates PUT:/templates/{identifier}
GET:/apps/{app}/results GET:/apps/{app}/results/{cycle}/frames/{sequence}
POST:/devices/{device}/apps PUT:/devices/{device}/apps/{app}
POST:/devices/{device}/apps/{app}/publish POST:/devices/{device}/apps/{app}/withdraw
POST:/devices/{device}/cameras/{camera}/snapshot
POST:/previews POST:/previews/{preview_id}/frames/{sequence} POST:/previews/{preview_id}/finish""".split()
)


def authorize(db: Database, request: Request) -> None:
    path = request.scope["route"].path
    if path in PUBLIC:
        return
    inspection = path == "/api/inspection" or path.startswith("/api/inspection/")
    audit_inspection = (
        inspection
        and request.method != "GET"
        and path != "/api/inspection/previews/{preview_id}/frames/{sequence}"
    )
    with db.connect(write=audit_inspection) as conn:
        actor = Accounts.actor(conn, request.cookies.get(COOKIE, ""))
        request.state.actor = actor
        if path.startswith("/api/account/"):
            return  # Membership mutations recheck the session in their own write transaction.
        if not actor.workspace:
            raise BusinessError(403, "请先选择有权访问的工作空间")
        expected = request.headers.get("x-workspace")
        if expected is not None and expected != actor.workspace:
            raise BusinessError(409, "工作空间已切换，请刷新页面")
        if inspection:
            operation = request.method + ":" + (path.removeprefix("/api/inspection") or "/")
            if not (
                (operation in INSPECTION_MANAGER and actor.manages)
                or (operation in INSPECTION_ENGINEER and can_use_inspection(conn, actor))
            ):
                raise BusinessError(403, "当前账号没有此现场检测操作权限")
            if request.method != "GET" and expected != actor.workspace:
                raise BusinessError(409, "请确认当前工作空间后重试")
            if audit_inspection:
                event(conn, actor, "请求 " + operation, request.url.path)
            return
        if any(path == base or path.startswith(base + "/") for base in PLATFORM_RESOURCES):
            if actor.manages_platform:
                return
            raise BusinessError(403, "需要默认工作空间所有者权限")
        if path.startswith("/api/projects/{project}/"):
            # These AI operations use platform-wide settings and provider credentials.
            project_role(conn, actor, request.path_params["project"])
            if actor.manages_platform:
                return
            raise BusinessError(403, "需要默认工作空间所有者权限")
        if path == "/api/projects":
            if request.method == "GET" or (
                request.method == "POST" and actor.manages and expected == actor.workspace
            ):
                return
        if path == "/api/project-transfers" and (
            request.method == "GET" or (request.method == "POST" and expected == actor.workspace)
        ):
            return
        if path in {
            "/api/project-transfers/{identifier}",
            "/api/project-transfers/{identifier}/file",
            "/api/project-transfers/{identifier}/cancel",
            "/api/project-transfers/{identifier}/download",
        }:
            try:
                identifier = UUID(request.path_params["identifier"]).hex
            except ValueError:
                raise BusinessError(404, "项目传输任务不存在") from None
            row = conn.execute(
                "SELECT project_id FROM project_transfers WHERE workspace_id=? AND id=?",
                (actor.workspace, identifier),
            ).fetchone()
            if row is None:
                raise BusinessError(404, "项目传输任务不存在")
            if actor.manages or (
                row["project_id"] and project_role(conn, actor, row["project_id"]) == "lead"
            ):
                return
            raise BusinessError(403, "需要项目负责人权限")
        if (
            path in {"/api/training/environment", "/api/inference/environment"}
            and request.method == "GET"
        ):
            return
        prefix = "/api/projects/{project_id}"
        if not (path == prefix or path.startswith(prefix + "/")):
            raise BusinessError(403, "该功能不对团队网页开放")
        project = request.path_params["project_id"]
        role = project_role(conn, actor, project)
        request.state.project_role = role
        suffix = path[len(prefix) :] or "/"
        operation = request.method + ":" + suffix
        if actor.manages_platform and operation == "POST:/images/{image_id}/annotation/suggestions":
            return
        if request.method == "GET" and suffix in READ:
            return
        if (
            role in {"lead", "engineer", "annotator"}
            and operation == "PUT:/images/{image_id}/annotation"
        ):
            return
        if not (
            (role == "lead" and operation in LEAD)
            or (role in {"lead", "engineer"} and operation in ENGINEER)
        ):
            raise BusinessError(403, "当前项目角色没有此操作权限")
    with db.connect(write=True) as conn:
        event(conn, actor, "请求 " + operation, request.url.path)
