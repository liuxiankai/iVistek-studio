import json
import secrets
import sqlite3
import time
from typing import Annotated, Self
from urllib.parse import urlsplit

from ivistek_inspection_rules import Definition, ModelId, Name, Rect, count_conditions
from ivistek_inspection_rules.workflow import Issue
from pydantic import Field, model_validator

from ...infrastructure.database import Database
from ..accounts.service import Actor, digest
from ..projects.models import BusinessError, Input, new_id, now
from ..validation.service import Validations


class Named(Input):
    name: Name


class Camera(Named):
    source: str = Field(min_length=1, max_length=1024, repr=False)

    @model_validator(mode="after")
    def valid_source(self) -> Self:
        if self.source.isascii() and self.source.isdigit() and len(self.source) <= 2:
            return self
        url = urlsplit(self.source)
        if url.scheme not in {"rtsp", "rtsps"} or not url.hostname:
            raise ValueError("请输入 USB 摄像头序号或 RTSP 地址")
        return self


class Setup(Input):
    definition: Definition
    regions: dict[Name, Rect] = Field(default_factory=dict, max_length=288)

    def calibrated(self) -> None:
        if self.definition.workflow is not None and (
            issues := self.definition.workflow.issues(self.definition.mode)
        ):
            first = issues[0]
            name = next(
                (n.name for n in self.definition.workflow.nodes if n.id == first.node), "工作流"
            )
            raise BusinessError(422, f"{name}：{first.message}")
        if self.regions.keys() != self.definition.regions:
            raise BusinessError(422, "请在样图上标出模板引用的每个区域，或将条件设为全画面")


class AppDraft(Setup):
    name: Name
    camera_id: ModelId
    sample_fps: float = Field(default=5, ge=0.1, le=30, allow_inf_nan=False)


class TemplateEdit(Input):
    revision: Annotated[int, Field(ge=0)] = 0
    definition: Definition


class AppEdit(Input):
    revision: Annotated[int, Field(ge=0)] = 0
    draft: AppDraft


class Publish(Input):
    revision: int = Field(ge=1)


class Catalog:
    def __init__(self, db: Database, edge_ids: set[str]) -> None:
        self.db, self.edge_ids = db, edge_ids

    @staticmethod
    def device(conn: sqlite3.Connection, workspace: str, device: str) -> sqlite3.Row:
        row = conn.execute(
            "SELECT * FROM inspection_devices WHERE id=? AND workspace_id=?", (device, workspace)
        ).fetchone()
        if row is None:
            raise BusinessError(404, "设备不存在")
        return row

    @staticmethod
    def models(
        conn: sqlite3.Connection, actor: Actor, identifiers: set[str] | None = None
    ) -> dict[str, sqlite3.Row]:
        sql = """SELECT m.id,m.name,m.dataset_id,p.id AS project_id,p.name AS project_name
                 FROM model_versions m JOIN projects p ON p.id=m.project_id
                 WHERE p.workspace_id=?"""
        params = [actor.workspace]
        if not actor.manages:
            sql += """ AND EXISTS (SELECT 1 FROM project_members pm WHERE pm.project_id=p.id
                      AND pm.user_id=? AND pm.role IN ('lead','engineer'))"""
            params.append(actor.user)
        if identifiers is not None:
            if not identifiers:
                return {}
            sql += " AND m.id IN (" + ",".join("?" for _ in identifiers) + ")"
            params.extend(identifiers)
        return {
            r["id"]: r
            for r in conn.execute(sql + " ORDER BY p.name,m.created_at DESC,m.id", params)
        }

    @classmethod
    def require_access(cls, conn: sqlite3.Connection, actor: Actor, model_ids: set[str]) -> None:
        if not actor.manages and model_ids != cls.models(conn, actor, model_ids).keys():
            raise BusinessError(404, "检测配置不存在或无权访问其中的模型")

    @classmethod
    def model_issues(
        cls, conn: sqlite3.Connection, actor: Actor, definition: Definition, *, draft: bool = False
    ) -> list[Issue]:
        models = cls.models(conn, actor, definition.model_ids)
        if definition.model_ids != models.keys():
            node = (
                next(
                    (
                        n.id
                        for n in definition.workflow.detectors
                        if n.model_id and n.model_id not in models
                    ),
                    "",
                )
                if definition.workflow
                else ""
            )
            return [Issue(node=node, message="请选择当前工作空间中有权使用的模型版本")]
        if draft and definition.workflow is not None:
            return []
        classes = {
            m: {c.name for c in Validations.categories(conn, r["dataset_id"])}
            for m, r in models.items()
        }
        if definition.workflow:
            return [
                Issue(node=node_id, message=f"模型版本中没有类别 {c.category}")
                for node_id, c in count_conditions(definition.workflow)
                if c.category not in classes[c.model_id]
            ]
        return [
            Issue(message=f"模型版本中没有类别 {c.category}")
            for c in definition.conditions()
            if c.category not in classes[c.model_id]
        ]

    @classmethod
    def validate(
        cls, conn: sqlite3.Connection, actor: Actor, definition: Definition, *, draft: bool = False
    ) -> None:
        if issues := cls.model_issues(conn, actor, definition, draft=draft):
            raise BusinessError(422, issues[0].message)

    def list(self, actor: Actor) -> dict[str, object]:
        with self.db.connect() as conn:
            allowed = self.models(conn, actor)
            models = [
                {
                    "id": r["id"],
                    "name": r["name"],
                    "project_id": r["project_id"],
                    "project_name": r["project_name"],
                    "classes": [c.name for c in categories],
                    "class_descriptions": {
                        c.name: c.description for c in categories if c.description
                    },
                }
                for r in allowed.values()
                for categories in [Validations.categories(conn, r["dataset_id"])]
            ]
            templates = [
                {
                    "id": r["id"],
                    "revision": r["revision"],
                    "definition": json.loads(r["body"]),
                    "updated_at": r["updated_at"],
                }
                for r in conn.execute(
                    "SELECT * FROM inspection_templates WHERE workspace_id=? ORDER BY updated_at DESC,id",
                    (actor.workspace,),
                )
                if actor.manages
                or Definition.model_validate_json(r["body"]).model_ids <= allowed.keys()
            ]
            devices = []
            for d in conn.execute(
                "SELECT * FROM inspection_devices WHERE workspace_id=? ORDER BY name,id",
                (actor.workspace,),
            ):
                cameras = [
                    dict(r)
                    for r in conn.execute(
                        "SELECT id,name FROM inspection_cameras WHERE device_id=? ORDER BY rowid",
                        (d["id"],),
                    )
                ]
                apps = [
                    {
                        "id": r["id"],
                        "revision": r["revision"],
                        "published": r["published"],
                        "has_releases": bool(r["has_releases"]),
                        "draft": json.loads(r["draft"]),
                    }
                    for r in conn.execute(
                        """SELECT a.*,r.body,EXISTS(SELECT 1 FROM inspection_releases h WHERE h.app_id=a.id) AS has_releases
                           FROM inspection_apps a LEFT JOIN inspection_releases r
                           ON r.app_id=a.id AND r.version=a.published WHERE a.device_id=? ORDER BY a.rowid""",
                        (d["id"],),
                    )
                    if actor.manages or self.app_models(r) <= allowed.keys()
                ]
                report = json.loads(d["report"])
                if "applied" in report and not actor.manages:
                    visible = {app["id"] for app in apps}
                    report["applied"] = {k: v for k, v in report["applied"].items() if k in visible}
                devices.append(
                    {
                        "id": d["id"],
                        "name": d["name"],
                        "online": time.time() - d["seen"] < 20,
                        "seen": d["seen"],
                        "report": report,
                        "cameras": cameras,
                        "applications": apps,
                        "device_inference": d["id"] in self.edge_ids,
                    }
                )
        return {"models": models, "templates": templates, "devices": devices}

    def save_template(
        self, actor: Actor, identifier: str, edit: TemplateEdit, *, create: bool
    ) -> dict[str, object]:
        with self.db.connect(write=True) as conn:
            if not create:
                stored = conn.execute(
                    "SELECT body FROM inspection_templates WHERE workspace_id=? AND id=?",
                    (actor.workspace, identifier),
                ).fetchone()
                if not stored:
                    raise BusinessError(404, "模板不存在")
                self.require_access(
                    conn, actor, Definition.model_validate_json(stored["body"]).model_ids
                )
            self.validate(conn, actor, edit.definition, draft=True)
            if create:
                conn.execute(
                    "INSERT INTO inspection_templates VALUES(?,?,1,?,?)",
                    (identifier, actor.workspace, edit.definition.model_dump_json(), now()),
                )
            elif not conn.execute(
                "UPDATE inspection_templates SET revision=revision+1,body=?,updated_at=? WHERE id=? AND workspace_id=? AND revision=?",
                (
                    edit.definition.model_dump_json(),
                    now(),
                    identifier,
                    actor.workspace,
                    edit.revision,
                ),
            ).rowcount:
                raise BusinessError(409, "模板已变更，请重新加载")
        return {"id": identifier, "revision": 1 if create else edit.revision + 1}

    def add_device(self, workspace: str, name: str) -> dict[str, str]:
        identifier, token = new_id(), secrets.token_urlsafe(36)
        with self.db.connect(write=True) as conn:
            conn.execute(
                "INSERT INTO inspection_devices(id,workspace_id,name,credential) VALUES(?,?,?,?)",
                (identifier, workspace, name, digest(token)),
            )
        return {"id": identifier, "token": token}

    def add_camera(self, workspace: str, device: str, camera: Camera) -> dict[str, str]:
        identifier = new_id()
        with self.db.connect(write=True) as conn:
            self.device(conn, workspace, device)
            try:
                conn.execute(
                    "INSERT INTO inspection_cameras VALUES(?,?,?,?)",
                    (identifier, device, camera.name, camera.source),
                )
            except sqlite3.IntegrityError:
                raise BusinessError(409, "此摄像头已绑定") from None
        return {"id": identifier}

    @staticmethod
    def app_models(row: sqlite3.Row) -> set[str]:
        ids = AppDraft.model_validate_json(row["draft"]).definition.model_ids
        if row["body"] and row["revision"] != row["published"]:
            ids.update(AppDraft.model_validate_json(row["body"]).definition.model_ids)
        return ids

    @classmethod
    def app(cls, conn: sqlite3.Connection, actor: Actor, app: str) -> sqlite3.Row:
        row = conn.execute(
            """SELECT a.*,r.body FROM inspection_apps a JOIN inspection_devices d ON d.id=a.device_id
               LEFT JOIN inspection_releases r ON r.app_id=a.id AND r.version=a.published
               WHERE a.id=? AND d.workspace_id=?""",
            (app, actor.workspace),
        ).fetchone()
        if not row:
            raise BusinessError(404, "应用不存在")
        cls.require_access(conn, actor, cls.app_models(row))
        return row

    def save_app(
        self, actor: Actor, device: str, app: str, edit: AppEdit, *, create: bool
    ) -> dict[str, object]:
        with self.db.connect(write=True) as conn:
            self.device(conn, actor.workspace, device)
            if not create and self.app(conn, actor, app)["device_id"] != device:
                raise BusinessError(404, "应用不属于该设备")
            self.validate(conn, actor, edit.draft.definition, draft=True)
            if not conn.execute(
                "SELECT 1 FROM inspection_cameras WHERE device_id=? AND id=?",
                (device, edit.draft.camera_id),
            ).fetchone():
                raise BusinessError(422, "请选择当前设备已绑定的摄像头")
            if create:
                conn.execute(
                    "INSERT INTO inspection_apps(id,device_id,revision,draft) VALUES(?,?,1,?)",
                    (app, device, edit.draft.model_dump_json()),
                )
            elif not conn.execute(
                "UPDATE inspection_apps SET revision=revision+1,draft=? WHERE device_id=? AND id=? AND revision=?",
                (edit.draft.model_dump_json(), device, app, edit.revision),
            ).rowcount:
                raise BusinessError(409, "应用草稿已变更，请重新加载")
        return {"id": app, "revision": 1 if create else edit.revision + 1}

    def publish(self, actor: Actor, device: str, app: str, revision: int) -> dict[str, int]:
        with self.db.connect(write=True) as conn:
            row = self.app(conn, actor, app)
            if row["device_id"] != device:
                raise BusinessError(404, "应用不属于该设备")
            if row["revision"] != revision:
                raise BusinessError(409, "应用草稿已变更，请重新加载")
            draft = AppDraft.model_validate_json(row["draft"])
            draft.calibrated()
            self.validate(conn, actor, draft.definition)
            if draft.definition.device_model_ids and device not in self.edge_ids:
                raise BusinessError(409, "此设备尚未配置独立推理服务")
            if row["published"] != revision:
                conn.execute(
                    "INSERT INTO inspection_releases VALUES(?,?,?) ON CONFLICT(app_id,version) DO NOTHING",
                    (app, revision, row["draft"]),
                )
                conn.execute("UPDATE inspection_apps SET published=? WHERE id=?", (revision, app))
        return {"published": revision}

    def withdraw(self, actor: Actor, device: str, app: str, version: int) -> dict[str, int]:
        with self.db.connect(write=True) as conn:
            row = self.app(conn, actor, app)
            if row["device_id"] != device:
                raise BusinessError(404, "应用不属于该设备")
            if row["published"] != version:
                raise BusinessError(409, "发布版本已变更，请重新加载")
            if conn.execute(
                "SELECT 1 FROM inspection_cycles WHERE scope=? AND state='open' AND updated>=? LIMIT 1",
                (app, time.time() - 86400),
            ).fetchone():
                raise BusinessError(409, "还有正在检测的工件，请结束本件后再撤回发布")
            conn.execute("UPDATE inspection_apps SET published=0 WHERE id=?", (app,))
        return {"published": 0}
