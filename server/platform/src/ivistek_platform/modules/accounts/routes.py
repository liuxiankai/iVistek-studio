import time
from typing import Literal

from fastapi import APIRouter, Request, Response
from pydantic import Field

from ..projects.models import BusinessError, Input, new_id
from .gateway import COOKIE
from .service import (
    Accept,
    Accounts,
    Actor,
    Credentials,
    Invite,
    ProjectRole,
    can_use_inspection,
    digest,
    event,
    project_role,
)


class WorkspaceName(Input):
    name: str = Field(min_length=1, max_length=80)


class Membership(Input):
    role: Literal["owner", "admin", "member"]


class Assignment(Input):
    role: ProjectRole | None


def account_routes(accounts: Accounts, secure: bool) -> APIRouter:
    router = APIRouter(prefix="/api/account")
    db = accounts.db

    def token(request: Request) -> str:
        return request.cookies.get(COOKIE, "")

    def set_cookie(response: Response, value: str) -> None:
        response.set_cookie(
            COOKIE, value, max_age=43200, httponly=True, secure=secure, samesite="strict", path="/"
        )

    def local_setup(request: Request) -> bool:
        return (
            not secure
            and request.client is not None
            and request.client.host in {"127.0.0.1", "::1"}
            and request.url.hostname in {"localhost", "127.0.0.1", "::1"}
        )

    @router.post("/setup", status_code=201)
    def setup(values: Credentials, request: Request, response: Response) -> dict[str, bool]:
        if not local_setup(request):
            raise BusinessError(403, "请在服务端本机初始化所有者")
        set_cookie(response, accounts.claim(values, start_session=True))
        return {"ok": True}

    @router.get("/session")
    def session(request: Request) -> dict[str, object]:
        with db.connect() as conn:
            try:
                actor = accounts.actor(conn, token(request))
            except BusinessError:
                unclaimed = not conn.execute("SELECT 1 FROM users LIMIT 1").fetchone()
                return {
                    "team": True,
                    "user": None,
                    "setup_required": unclaimed,
                    "can_setup": unclaimed and local_setup(request),
                }
            spaces = conn.execute(
                """SELECT w.id,w.name,m.role FROM workspaces w JOIN workspace_members m ON m.workspace_id=w.id WHERE m.user_id=? ORDER BY w.name,w.id""",
                (actor.user,),
            )
            return {
                "team": True,
                "user": actor.email,
                "user_id": actor.user,
                "workspace": actor.workspace,
                "manages_platform": actor.manages_platform,
                "can_use_inspection": can_use_inspection(conn, actor),
                "spaces": [dict(row) for row in spaces],
            }

    @router.post("/login")
    def login(values: Credentials, request: Request, response: Response) -> dict[str, bool]:
        set_cookie(response, accounts.login(values, previous=token(request)))
        return {"ok": True}

    @router.post("/accept")
    def accept(values: Accept, request: Request, response: Response) -> dict[str, bool]:
        set_cookie(
            response, accounts.login(values, invitation=values.token, previous=token(request))
        )
        return {"ok": True}

    @router.post("/logout")
    def logout(request: Request, response: Response) -> dict[str, bool]:
        with db.connect(write=True) as conn:
            conn.execute("DELETE FROM web_sessions WHERE token=?", (digest(token(request)),))
        response.delete_cookie(COOKIE, path="/", secure=secure, httponly=True, samesite="strict")
        return {"ok": True}

    @router.post("/spaces")
    def create_workspace(values: WorkspaceName, request: Request) -> dict[str, str]:
        with db.connect(write=True) as conn:
            actor = accounts.actor(conn, token(request))
            if actor.role != "owner":
                raise BusinessError(403, "只有空间所有者可以创建工作空间")
            space = new_id()
            conn.execute("INSERT INTO workspaces VALUES (?,?)", (space, values.name))
            conn.execute("INSERT INTO workspace_members VALUES(?,?,'owner')", (space, actor.user))
            conn.execute(
                "UPDATE web_sessions SET workspace_id=? WHERE token=?",
                (space, digest(token(request))),
            )
            event(conn, Actor(actor.user, actor.email, space, "owner"), "创建空间", space)
            return {"id": space}

    @router.post("/spaces/{space}/select")
    def select(space: str, request: Request) -> dict[str, bool]:
        with db.connect(write=True) as conn:
            actor = accounts.actor(conn, token(request))
            if not conn.execute(
                "SELECT 1 FROM workspace_members WHERE workspace_id=? AND user_id=?",
                (space, actor.user),
            ).fetchone():
                raise BusinessError(403, "没有此工作空间的访问权限")
            conn.execute(
                "UPDATE web_sessions SET workspace_id=? WHERE token=?",
                (space, digest(token(request))),
            )
            return {"ok": True}

    def check_space(actor: Actor, space: str) -> None:
        if not actor.workspace or actor.workspace != space:
            raise BusinessError(403, "请选择有权访问的工作空间")

    @router.get("/spaces/{space}/members")
    def members(space: str, request: Request, project: str | None = None) -> dict[str, object]:
        with db.connect() as conn:
            actor = accounts.actor(conn, token(request))
            check_space(actor, space)
            if project is not None:
                if project_role(conn, actor, project) != "lead":
                    raise BusinessError(403, "需要项目负责人权限")
            elif not actor.manages:
                raise BusinessError(403, "需要工作空间管理权限")
            rows = conn.execute(
                """SELECT u.id,u.email,w.role,m.role AS project_role FROM workspace_members w
                JOIN users u ON u.id=w.user_id LEFT JOIN project_members m ON m.user_id=u.id AND m.project_id=?
                WHERE w.workspace_id=? AND (? OR m.role IS NOT NULL) ORDER BY u.email""",
                (project, space, actor.manages),
            )
            invites = conn.execute(
                """SELECT email,project_id,expires FROM invitations WHERE workspace_id=? AND expires>? AND (project_id=? OR ? IS NULL) ORDER BY expires DESC""",
                (space, int(time.time()), project, project),
            )
            return {"items": [dict(r) for r in rows], "invites": [dict(r) for r in invites]}

    @router.post("/spaces/{space}/invites")
    def invite(space: str, values: Invite, request: Request) -> dict[str, str]:
        with db.connect(write=True) as conn:
            actor = accounts.actor(conn, token(request))
            check_space(actor, space)
            return {"token": accounts.invite(conn, actor, values)}

    @router.delete("/spaces/{space}/invites")
    def revoke(
        space: str, email: str, request: Request, project: str | None = None
    ) -> dict[str, bool]:
        with db.connect(write=True) as conn:
            actor = accounts.actor(conn, token(request))
            check_space(actor, space)
            if not actor.manages and (not project or project_role(conn, actor, project) != "lead"):
                raise BusinessError(403, "需要成员管理权限")
            conn.execute(
                "DELETE FROM invitations WHERE workspace_id=? AND email=? AND project_id IS ?",
                (space, email, project),
            )
            event(conn, actor, "撤销邀请", email)
            return {"ok": True}

    @router.put("/spaces/{space}/members/{user}")
    def change(space: str, user: str, values: Membership, request: Request) -> dict[str, bool]:
        with db.connect(write=True) as conn:
            actor = accounts.actor(conn, token(request))
            check_space(actor, space)
            if actor.role != "owner" or user == actor.user:
                raise BusinessError(403, "请由所有者指定其他成员")
            if not conn.execute(
                "SELECT 1 FROM workspace_members WHERE user_id=? AND workspace_id=?", (user, space)
            ).fetchone():
                raise BusinessError(404, "成员不存在")
            if values.role == "owner":
                conn.execute(
                    "UPDATE workspace_members SET role='admin' WHERE workspace_id=? AND user_id=?",
                    (space, actor.user),
                )
            conn.execute(
                "UPDATE workspace_members SET role=? WHERE workspace_id=? AND user_id=?",
                (values.role, space, user),
            )
            conn.execute("DELETE FROM invitations WHERE workspace_id=? AND issuer=?", (space, user))
            event(conn, actor, "设置空间角色 " + values.role, user)
            return {"ok": True}

    @router.delete("/spaces/{space}/members/{user}")
    def remove(space: str, user: str, request: Request) -> dict[str, bool]:
        with db.connect(write=True) as conn:
            actor = accounts.actor(conn, token(request))
            check_space(actor, space)
            target = conn.execute(
                "SELECT m.role,u.email FROM workspace_members m JOIN users u ON u.id=m.user_id WHERE workspace_id=? AND user_id=?",
                (space, user),
            ).fetchone()
            if (
                not target
                or not actor.manages
                or target["role"] == "owner"
                or (actor.role == "admin" and target["role"] == "admin")
            ):
                raise BusinessError(403, "没有移除此成员的权限")
            conn.execute(
                "DELETE FROM workspace_members WHERE workspace_id=? AND user_id=?", (space, user)
            )
            conn.execute(
                "DELETE FROM project_members WHERE user_id=? AND project_id IN (SELECT id FROM projects WHERE workspace_id=?)",
                (user, space),
            )
            conn.execute(
                "DELETE FROM invitations WHERE workspace_id=? AND (issuer=? OR email=?)",
                (space, user, target["email"]),
            )
            event(conn, actor, "移除成员", user)
            return {"ok": True}

    @router.put("/spaces/{space}/projects/{project}/members/{user}")
    def assign(
        space: str, project: str, user: str, values: Assignment, request: Request
    ) -> dict[str, bool]:
        with db.connect(write=True) as conn:
            actor = accounts.actor(conn, token(request))
            check_space(actor, space)
            if project_role(conn, actor, project) != "lead":
                raise BusinessError(403, "需要项目负责人权限")
            target = conn.execute(
                "SELECT u.email,m.role FROM workspace_members m JOIN users u ON u.id=m.user_id WHERE m.workspace_id=? AND m.user_id=?",
                (space, user),
            ).fetchone()
            if not target or target["role"] != "member":
                raise BusinessError(409, "请选择此空间的普通成员")
            conn.execute(
                "DELETE FROM project_members WHERE project_id=? AND user_id=?", (project, user)
            )
            if values.role is not None:
                conn.execute(
                    "INSERT INTO project_members VALUES(?,?,?)", (project, user, values.role)
                )
            conn.execute(
                "DELETE FROM invitations WHERE project_id=? AND (email=? OR issuer=?)",
                (project, target["email"], user),
            )
            event(conn, actor, "设置项目角色 " + (values.role or "移除"), project + "/" + user)
            return {"ok": True}

    @router.get("/spaces/{space}/usage")
    def usage(space: str, request: Request) -> dict[str, object]:
        with db.connect() as conn:
            actor = accounts.actor(conn, token(request))
            check_space(actor, space)
            if not actor.manages:
                raise BusinessError(403, "需要工作空间管理权限")
            rows = conn.execute(
                """SELECT p.name, (SELECT coalesce(sum(size_bytes),0) FROM images WHERE project_id=p.id) image_bytes,
                (SELECT coalesce(sum(size_bytes),0) FROM model_versions WHERE project_id=p.id) model_bytes,
                (SELECT count(*) FROM training_tasks WHERE project_id=p.id) trainings
                FROM projects p WHERE workspace_id=? ORDER BY name""",
                (space,),
            )
            history = conn.execute(
                "SELECT e.operation,e.resource,e.created_at,u.email FROM access_events e JOIN users u ON u.id=e.user_id WHERE workspace_id=? ORDER BY e.id DESC LIMIT 50",
                (space,),
            )
            return {"projects": [dict(r) for r in rows], "events": [dict(r) for r in history]}

    return router
