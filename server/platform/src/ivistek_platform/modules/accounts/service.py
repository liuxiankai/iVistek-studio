"""Workspace membership and browser credentials owned by the platform."""

import hashlib
import hmac
import secrets
import sqlite3
import time
from dataclasses import dataclass
from threading import BoundedSemaphore
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator

from ...infrastructure.database import Database
from ..projects.models import BusinessError, Input, new_id

ProjectRole = Literal["lead", "engineer", "annotator", "viewer"]
_password_slots = BoundedSemaphore(2)


class Credentials(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str = Field(min_length=3, max_length=254, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    password: SecretStr = Field(min_length=10, max_length=256)

    @field_validator("email")
    @classmethod
    def normalize(cls, value: str) -> str:
        return value.casefold()


class Accept(Credentials):
    token: str = Field(min_length=32, max_length=128, repr=False)


class Invite(Input):
    email: str = Field(min_length=3, max_length=254, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    project_id: str | None = Field(default=None, max_length=80)
    project_role: ProjectRole = "viewer"


def digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def password_hash(password: str, salt: str) -> str:
    if not _password_slots.acquire(blocking=False):
        raise BusinessError(429, "正在验证其他登录请求，请稍后重试")
    try:
        key = hashlib.scrypt(
            password.encode(), salt=bytes.fromhex(salt), n=32768, r=8, p=1, maxmem=96 * 1024 * 1024
        )
    finally:
        _password_slots.release()
    return salt + "." + key.hex()


@dataclass(frozen=True)
class Actor:
    user: str
    email: str
    workspace: str
    role: str

    @property
    def manages(self) -> bool:
        return self.role in {"owner", "admin"}

    @property
    def manages_platform(self) -> bool:
        return self.workspace == "default" and self.role == "owner"


def event(conn: sqlite3.Connection, actor: Actor, operation: str, resource: str) -> None:
    conn.execute(
        "INSERT INTO access_events(workspace_id,user_id,operation,resource) VALUES(?,?,?,?)",
        (actor.workspace, actor.user, operation, resource),
    )


def project_role(conn: sqlite3.Connection, actor: Actor, project: str) -> str:
    row = conn.execute(
        """SELECT m.role FROM projects p LEFT JOIN project_members m
        ON m.project_id=p.id AND m.user_id=? WHERE p.id=? AND p.workspace_id=?""",
        (actor.user, project, actor.workspace),
    ).fetchone()
    if not row or (not actor.manages and not row["role"]):
        raise BusinessError(404, "项目不存在或未分配给当前账号")
    return "lead" if actor.manages else str(row["role"])


def can_use_inspection(conn: sqlite3.Connection, actor: Actor) -> bool:
    return (
        actor.manages
        or conn.execute(
            """SELECT 1 FROM project_members m JOIN projects p ON p.id=m.project_id
           WHERE p.workspace_id=? AND m.user_id=? AND m.role IN ('lead','engineer') LIMIT 1""",
            (actor.workspace, actor.user),
        ).fetchone()
        is not None
    )


class Accounts:
    def __init__(self, db: Database):
        self.db = db

    def claim(self, values: Credentials, *, start_session: bool = False) -> str:
        with self.db.connect(write=True) as conn:
            if conn.execute("SELECT 1 FROM users LIMIT 1").fetchone():
                raise BusinessError(409, "默认工作空间已有所有者")
            user = new_id()
            conn.execute(
                "INSERT INTO users VALUES(?,?,?)",
                (
                    user,
                    values.email,
                    password_hash(values.password.get_secret_value(), secrets.token_hex(16)),
                ),
            )
            conn.execute("INSERT INTO workspace_members VALUES('default',?,'owner')", (user,))
            actor = Actor(user, values.email, "default", "owner")
            event(conn, actor, "创建首个所有者", "default")
            if start_session:
                return self.new_session(conn, user, "default", "")
            return ""

    @staticmethod
    def new_session(
        conn: sqlite3.Connection, user: str, workspace: str | None, previous: str
    ) -> str:
        now = int(time.time())
        token = secrets.token_urlsafe(36)
        conn.execute(
            "DELETE FROM web_sessions WHERE token=? OR expires<=?", (digest(previous), now)
        )
        conn.execute(
            "INSERT INTO web_sessions VALUES(?,?,?,?)",
            (digest(token), user, workspace, now + 12 * 3600),
        )
        return token

    @staticmethod
    def actor(conn: sqlite3.Connection, token: str) -> Actor:
        row = conn.execute(
            """SELECT u.id,u.email,w.workspace_id,w.role FROM web_sessions s
            JOIN users u ON u.id=s.user_id LEFT JOIN workspace_members w ON w.workspace_id=s.workspace_id AND w.user_id=u.id
            WHERE s.token=? AND s.expires>?""",
            (digest(token), int(time.time())),
        ).fetchone()
        if row is None:
            raise BusinessError(401, "请先登录")
        return Actor(row["id"], row["email"], row["workspace_id"] or "", row["role"] or "")

    def login(
        self, values: Credentials, *, invitation: str | None = None, previous: str = ""
    ) -> str:
        now = int(time.time())
        # Commit the allowance before checking the password, including failed attempts.
        with self.db.connect(write=True) as conn:
            conn.execute("DELETE FROM login_failures WHERE until<=?", (now,))
            tries = conn.execute(
                "SELECT attempts FROM login_failures WHERE email=?", (values.email,)
            ).fetchone()
            if tries and tries[0] >= 10:
                raise BusinessError(429, "登录尝试过多，请稍后重试")
            conn.execute(
                "INSERT INTO login_failures VALUES(?,1,?) ON CONFLICT(email) DO UPDATE SET attempts=attempts+1",
                (values.email, now + 300),
            )
        with self.db.connect() as conn:
            user = conn.execute("SELECT * FROM users WHERE email=?", (values.email,)).fetchone()
        salt = user["password_hash"].split(".")[0] if user else secrets.token_hex(16)
        checked = password_hash(values.password.get_secret_value(), salt)
        if (user and not hmac.compare_digest(checked, user["password_hash"])) or (
            not user and invitation is None
        ):
            raise BusinessError(401, "邮箱或密码错误")
        with self.db.connect(write=True) as conn:
            user_id = user["id"] if user else new_id()
            if invitation is not None:
                grant = conn.execute(
                    "SELECT * FROM invitations WHERE token=? AND email=? AND expires>?",
                    (digest(invitation), values.email, int(time.time())),
                ).fetchone()
                if not grant:
                    raise BusinessError(409, "邀请已失效或与邮箱不匹配")
                if not user:
                    if conn.execute(
                        "SELECT 1 FROM users WHERE email=?", (values.email,)
                    ).fetchone():
                        raise BusinessError(409, "账号已创建，请使用已有密码重试")
                    conn.execute(
                        "INSERT INTO users VALUES(?,?,?)", (user_id, values.email, checked)
                    )
                workspace = grant["workspace_id"]
                conn.execute(
                    "INSERT OR IGNORE INTO workspace_members VALUES(?,?,'member')",
                    (workspace, user_id),
                )
                if grant["project_id"]:
                    conn.execute(
                        "INSERT OR IGNORE INTO project_members VALUES(?,?,?)",
                        (grant["project_id"], user_id, grant["project_role"]),
                    )
                conn.execute("DELETE FROM invitations WHERE token=?", (grant["token"],))
                event(
                    conn,
                    Actor(user_id, values.email, workspace, "member"),
                    "接受邀请",
                    grant["project_id"] or workspace,
                )
            else:
                membership = conn.execute(
                    "SELECT workspace_id FROM workspace_members WHERE user_id=? ORDER BY workspace_id LIMIT 1",
                    (user_id,),
                ).fetchone()
                workspace = membership[0] if membership else None
            conn.execute("DELETE FROM login_failures WHERE email=?", (values.email,))
            return self.new_session(conn, user_id, workspace, previous)

    def invite(self, conn: sqlite3.Connection, actor: Actor, values: Invite) -> str:
        if not actor.manages and (
            not values.project_id or project_role(conn, actor, values.project_id) != "lead"
        ):
            raise BusinessError(403, "需要成员管理权限")
        if values.project_id:
            project_role(conn, actor, values.project_id)
        token = secrets.token_urlsafe(32)
        conn.execute(
            "DELETE FROM invitations WHERE workspace_id=? AND email=? AND project_id IS ?",
            (actor.workspace, values.email.casefold(), values.project_id),
        )
        conn.execute(
            "INSERT INTO invitations VALUES(?,?,?,?,?,?,?)",
            (
                digest(token),
                actor.workspace,
                values.email.casefold(),
                values.project_id,
                values.project_role,
                actor.user,
                int(time.time()) + 7 * 86400,
            ),
        )
        event(conn, actor, "邀请成员", values.email.casefold())
        return token
