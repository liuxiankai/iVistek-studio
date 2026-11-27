"""Persist application revisions and immutable session context within platform transactions."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import time
from collections.abc import Callable
from contextlib import nullcontext

from ivistek_plugin_sdk import Category, EndContext, EndReport, EndVerdict

from ...infrastructure.database import Database
from ..projects.models import BusinessError, new_id, now
from ..projects.repository import require_project
from ..stations.service import ONLINE_SECONDS, Stations
from .judgment import final_result, judgment
from .models import ACTIVE, ApplicationInput, PlanInput, PlanRoute, SelectionInput, StartInput
from .plans import select_plan
from .plugins import Plugins
from .records import Records


def application(row: sqlite3.Row) -> dict[str, object]:
    return {key: row[key] for key in ("id", "name", "revision", "created_at", "updated_at")} | {
        "config": json.loads(row["config_json"])
    }


def session(row: sqlite3.Row) -> dict[str, object]:
    return {
        key: row[key]
        for key in (
            "id",
            "app_id",
            "app_revision",
            "station_id",
            "source_id",
            "station_revision",
            "state",
            "error",
            "processed",
            "expires_at",
            "created_at",
            "updated_at",
            "ended_at",
            "request_id",
            "replaces_session_id",
            "replaced_by_session_id",
        )
    } | {
        "context": json.loads(row["context_json"]),
        "last_result": json.loads(row["result_json"]),
        "judgment": judgment(row["state"], json.loads(row["result_json"]), historical=True),
        "end_reason": row["end_reason"],
        "plugin_end": json.loads(row["plugin_end_json"]),
    }


class Repository:
    def __init__(self, db: Database, plugins: Plugins) -> None:
        self.db, self.plugins = db, plugins
        self.records = Records(db)

    @staticmethod
    def require(connection: sqlite3.Connection, app_id: str) -> sqlite3.Row:
        row = connection.execute(
            "SELECT * FROM detection_apps WHERE id=? AND deleted_at IS NULL", (app_id,)
        ).fetchone()
        if not row:
            raise BusinessError(404, "检测应用不存在")
        return row

    @staticmethod
    def require_session(connection: sqlite3.Connection, session_id: str) -> sqlite3.Row:
        row = connection.execute(
            "SELECT * FROM detection_sessions WHERE id=?", (session_id,)
        ).fetchone()
        if not row:
            raise BusinessError(404, "检测会话不存在")
        return row

    def list_apps(self, page: int, page_size: int = 20) -> dict[str, object]:
        with self.db.connect() as connection:
            rows = connection.execute(
                "SELECT * FROM detection_apps WHERE deleted_at IS NULL ORDER BY created_at DESC,id LIMIT ? OFFSET ?",
                (
                    page_size,
                    (page - 1) * page_size,
                ),
            )
            return {
                "items": [application(row) for row in rows],
                "total": connection.execute(
                    "SELECT count(*) FROM detection_apps WHERE deleted_at IS NULL"
                ).fetchone()[0],
                "page": page,
                "page_size": page_size,
            }

    def get(self, app_id: str) -> dict[str, object]:
        with self.db.connect() as connection:
            return application(self.require(connection, app_id))

    def model_categories(self, project_id: str, model_id: str) -> list[dict[str, object]]:
        with self.db.connect() as connection:
            model = connection.execute(
                "SELECT dataset_id FROM model_versions WHERE id=? AND project_id=?",
                (model_id, project_id),
            ).fetchone()
            if not model:
                raise BusinessError(404, "模型版本不存在或不属于所选项目")
            return [
                json.loads(row[0])
                for row in connection.execute(
                    "SELECT snapshot_json FROM dataset_categories WHERE version_id=? ORDER BY class_index",
                    (model["dataset_id"],),
                )
            ]

    def freeze_plan(
        self, connection: sqlite3.Connection, plan: PlanInput, sources: list[dict]
    ) -> dict[str, object]:
        source = next((item for item in sources if item["id"] == plan.source_id.hex), None)
        if not source or not source["enabled"]:
            raise BusinessError(
                422, f"方案「{plan.name}」的视频源不存在或已停用，请选择此工位的视频源"
            )
        plugin = self.plugins.get(plan.plugin_id)
        resources: dict[str, object] = {
            "project_id": "",
            "project_name": "",
            "model_id": "",
            "model_name": "",
            "model_sha256": "",
        }
        categories: tuple[Category, ...] = ()
        if plugin.capabilities.inputs == ("image",):
            if plan.project_id is not None or plan.model_id is not None:
                raise BusinessError(422, "图像检查方案不使用项目和模型，请清除模型配置")
            task = "image"
        else:
            if plan.project_id is None or plan.model_id is None:
                raise BusinessError(422, "此场景需要选择项目和模型")
            project = require_project(connection, plan.project_id.hex, editable=True)
            task = project["task"]
            model = connection.execute(
                "SELECT * FROM model_versions WHERE id=? AND project_id=?",
                (plan.model_id.hex, plan.project_id.hex),
            ).fetchone()
            if not model:
                raise BusinessError(404, "模型版本不存在或不属于所选项目")
            categories = tuple(
                Category.model_validate_json(row[0])
                for row in connection.execute(
                    "SELECT snapshot_json FROM dataset_categories WHERE version_id=? ORDER BY class_index",
                    (model["dataset_id"],),
                )
            )
            resources = {
                "project_id": plan.project_id.hex,
                "project_name": project["name"],
                "model_id": plan.model_id.hex,
                "model_name": model["name"],
                "model_sha256": model["sha256"],
            }
        if task not in plugin.tasks:
            raise BusinessError(422, "场景插件不支持此检测任务")
        try:
            plugin_config = plugin.validate(plan.plugin_config, categories)
            # JSON round-trip verifies the plugin did not return executable/non-finite objects.
            plugin_config = json.loads(json.dumps(plugin_config, allow_nan=False))
            if not isinstance(plugin_config, dict):
                raise ValueError("Invalid config output")
        except Exception:
            raise BusinessError(422, "场景配置校验失败，请检查规则、模型类别及插件版本") from None
        result = (
            plan.model_dump(mode="json")
            | resources
            | {
                "source_id": plan.source_id.hex,
                "source_name": source["name"],
                "plugin_name": plugin.name,
                "plugin_version": plugin.version,
                "plugin_contract": self.plugins.contract(plugin.id),
                "plugin_config": plugin_config,
                "task": task,
                "categories": [c.model_dump() for c in categories],
            }
        )
        if len(json.dumps(result, ensure_ascii=False).encode()) > 128 * 1024:
            raise BusinessError(422, "单条方案配置过大，请减少场景规则")
        return result

    def resolve(self, app_id: str, values: SelectionInput) -> dict[str, object]:
        with self.db.connect() as connection:
            row = self.require(connection, app_id)
            if row["revision"] != values.revision:
                raise BusinessError(409, "应用配置已更新，请刷新后重试")
            return self.selected_context(json.loads(row["config_json"]), values)

    @staticmethod
    def selected_context(config: dict, values: SelectionInput) -> dict:
        plans = config["plans"]
        identifier = select_plan(
            [
                PlanRoute.model_validate({key: plan[key] for key in PlanRoute.model_fields})
                for plan in plans
            ],
            values,
        )
        plan = next(plan for plan in plans if plan["id"] == identifier)
        return (
            {key: value for key, value in config.items() if key != "plans"}
            | {key: value for key, value in plan.items() if key not in {"id", "name"}}
            | {
                "plan_id": plan["id"],
                "plan_name": plan["name"],
                "product_id": values.product_id,
                "selection": values.model_dump(mode="json", exclude={"request_id", "revision"}),
            }
        )

    def save(self, values: ApplicationInput, app_id: str | None = None) -> dict[str, object]:
        fingerprint = hashlib.sha256(values.model_dump_json().encode()).hexdigest()
        with self.db.connect(write=True) as connection:
            previous = connection.execute(
                "SELECT * FROM detection_app_versions WHERE request_id=?", (values.request_id.hex,)
            ).fetchone()
            if previous:
                if previous["request_hash"] != fingerprint or (
                    app_id and previous["app_id"] != app_id
                ):
                    raise BusinessError(409, "同一次保存请求不能修改内容")
                return application(self.require(connection, previous["app_id"]))
            if (
                values.external_code
                and connection.execute(
                    "SELECT 1 FROM detection_apps WHERE station_id=? AND external_code=? AND deleted_at IS NULL AND id<>?",
                    (values.station_id, values.external_code, app_id or ""),
                ).fetchone()
            ):
                raise BusinessError(409, "此工位已有应用使用该检测指令码，请填写唯一指令码")
            if app_id:
                old = self.require(connection, app_id)
                if old["revision"] != values.revision:
                    raise BusinessError(409, "检测应用已被修改，请重新打开配置")
                if connection.execute(
                    "SELECT 1 FROM detection_sessions WHERE app_id=? AND state IN ('loading','waiting','running')",
                    (app_id,),
                ).fetchone():
                    raise BusinessError(409, "请先停止此应用的检测会话")
            elif values.revision != 0:
                raise BusinessError(409, "新应用版本必须为零")
            station = Stations.require(connection, values.station_id)
            sources = json.loads(station["config_json"])
            plans = [self.freeze_plan(connection, plan, sources) for plan in values.plans]
            config = values.model_dump(mode="json", exclude={"request_id", "revision"}) | {
                "station_name": station["name"],
                "plans": plans,
            }
            serialized = json.dumps(config, ensure_ascii=False)
            if len(serialized.encode()) > 512 * 1024:
                raise BusinessError(422, "应用配置过大")
            timestamp, identifier, revision = now(), app_id or new_id(), values.revision + 1
            if app_id:
                connection.execute(
                    "UPDATE detection_apps SET name=?,revision=?,config_json=?,updated_at=? WHERE id=?",
                    (values.name, revision, serialized, timestamp, identifier),
                )
            else:
                connection.execute(
                    "INSERT INTO detection_apps(id,name,revision,config_json,created_at,updated_at) VALUES (?,?,?,?,?,?)",
                    (
                        identifier,
                        values.name,
                        revision,
                        serialized,
                        timestamp,
                        timestamp,
                    ),
                )
            connection.execute(
                "INSERT INTO detection_app_versions VALUES (?,?,?,?,?,?)",
                (identifier, revision, values.request_id.hex, fingerprint, serialized, timestamp),
            )
            connection.execute(
                "UPDATE detection_apps SET station_id=?,external_code=? WHERE id=?",
                (values.station_id, values.external_code, identifier),
            )
            return application(self.require(connection, identifier))

    def delete(self, app_id: str, revision: int) -> None:
        with self.db.connect(write=True) as connection:
            row = self.require(connection, app_id)
            if row["revision"] != revision:
                raise BusinessError(409, "应用配置已变化，请刷新后重试")
            if connection.execute(
                "SELECT 1 FROM detection_sessions WHERE app_id=? AND state IN ('loading','waiting','running')",
                (app_id,),
            ).fetchone():
                raise BusinessError(409, "请先停止检测，再删除应用")
            connection.execute("UPDATE detection_apps SET deleted_at=? WHERE id=?", (now(), app_id))

    def start_session(
        self,
        app_id: str,
        values: StartInput,
        *,
        connection: sqlite3.Connection | None = None,
        external: dict[str, object] | None = None,
        replace_active: bool = False,
        check_model_file: Callable[[str, int], None] | None = None,
    ) -> dict[str, object]:
        with (
            self.db.connect(write=True)
            if connection is None
            else nullcontext(connection) as connection
        ):
            app = self.require(connection, app_id)
            replay = connection.execute(
                "SELECT * FROM detection_sessions WHERE request_id=?", (values.request_id.hex,)
            ).fetchone()
            if replay:
                if json.loads(replay["context_json"]).get("external_trigger") != external:
                    raise BusinessError(409, "重复触发的产品或指令内容不一致")
                if replay["app_id"] != app_id or replay["app_revision"] != values.revision:
                    raise BusinessError(409, "同一次启动请求不能更改应用或版本")
                if json.loads(replay["context_json"]).get("selection") != values.model_dump(
                    mode="json", exclude={"request_id", "revision"}
                ):
                    raise BusinessError(409, "同一次启动请求不能更改方案、匹配条件或产品编号")
                return session(replay)
            if app["revision"] != values.revision:
                raise BusinessError(409, "应用配置已更新，请刷新后启动")
            config = self.selected_context(json.loads(app["config_json"]), values)
            if external is not None:
                config["external_trigger"] = external
            plugin = self.plugins.require_contract(config)
            if config["task"] not in plugin.tasks:
                raise BusinessError(409, "方案任务与插件不匹配，请重新配置应用")
            if plugin.capabilities.inputs == ("image",):
                if config["project_id"] or config["model_id"] or config["categories"]:
                    raise BusinessError(409, "图像检查方案资源无效，请重新配置应用")
            else:
                require_project(connection, config["project_id"], editable=True)
                model = connection.execute(
                    "SELECT sha256,size_bytes,dataset_id FROM model_versions WHERE id=? AND project_id=?",
                    (config["model_id"], config["project_id"]),
                ).fetchone()
                if not model or model["sha256"] != config["model_sha256"]:
                    raise BusinessError(409, "方案模型不存在或内容版本已变化，请重新配置应用")
                categories = [
                    json.loads(row[0])
                    for row in connection.execute(
                        "SELECT snapshot_json FROM dataset_categories WHERE version_id=? ORDER BY class_index",
                        (model["dataset_id"],),
                    )
                ]
                if categories != config["categories"]:
                    raise BusinessError(409, "方案模型类别已变化，请重新配置应用")
                if check_model_file is not None:
                    check_model_file(config["model_id"], model["size_bytes"])
            station = Stations.require(connection, config["station_id"])
            source = next(
                (s for s in json.loads(station["config_json"]) if s["id"] == config["source_id"]),
                None,
            )
            if (
                not station["enabled"]
                or time.time() - station["last_seen"] >= ONLINE_SECONDS
                or station["config_error"]
                or station["revision"] != station["applied_revision"]
            ):
                raise BusinessError(409, "工位需在线、启用并成功应用最新配置")
            if station["detection_protocol"] != 1:
                raise BusinessError(409, "请升级并重启工位端，以启用检测采集")
            if not source or not source["enabled"]:
                raise BusinessError(409, "视频源已移除或停用，请重新配置应用")
            previous = connection.execute(
                "SELECT id FROM detection_sessions WHERE station_id=? AND state IN ('loading','waiting','running')",
                (station["id"],),
            ).fetchone()
            if previous and not replace_active:
                raise BusinessError(409, "此工位已有检测会话，请先停止后再启动")
            if (
                connection.execute(
                    "SELECT count(*) FROM detection_sessions WHERE state IN ('loading','waiting','running')"
                ).fetchone()[0]
                - int(previous is not None)
                >= 4
            ):
                raise BusinessError(429, "最多同时运行 4 个工位检测会话")
            identifier, timestamp = new_id(), now()
            # BEGIN IMMEDIATE serializes starts/stops. Validation happens before mutations;
            # an insert failure rolls back the old end state together with the new session.
            if previous:
                self.finish_in_transaction(
                    connection,
                    previous["id"],
                    "stopped",
                    "新的检测请求已接替本次检测",
                    reason="replaced",
                )
                connection.execute(
                    "UPDATE detection_sessions SET replaced_by_session_id=? WHERE id=?",
                    (identifier, previous["id"]),
                )
            connection.execute(
                "INSERT INTO detection_sessions(id,app_id,app_revision,station_id,source_id,station_revision,boot_id,request_id,context_json,state,expires_at,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,'loading',?,?,?)",
                (
                    identifier,
                    app_id,
                    app["revision"],
                    station["id"],
                    source["id"],
                    station["revision"],
                    station["boot_id"],
                    values.request_id.hex,
                    json.dumps(config, ensure_ascii=False),
                    time.time() + config["duration_seconds"],
                    timestamp,
                    timestamp,
                ),
            )
            if previous:
                connection.execute(
                    "UPDATE detection_sessions SET replaces_session_id=? WHERE id=?",
                    (previous["id"], identifier),
                )
            return session(self.require_session(connection, identifier))

    def get_session(self, identifier: str) -> dict[str, object]:
        with self.db.connect() as connection:
            return session(self.require_session(connection, identifier))

    def sessions(self, app_id: str, page: int, page_size: int = 20) -> dict[str, object]:
        with self.db.connect() as connection:
            self.require(connection, app_id)
            rows = connection.execute(
                "SELECT * FROM detection_sessions WHERE app_id=? ORDER BY created_at DESC,id LIMIT ? OFFSET ?",
                (app_id, page_size, (page - 1) * page_size),
            )
            return {
                "items": [session(row) for row in rows],
                "total": connection.execute(
                    "SELECT count(*) FROM detection_sessions WHERE app_id=?", (app_id,)
                ).fetchone()[0],
                "page": page,
                "page_size": page_size,
            }

    def finish(
        self, identifier: str, state: str, error: str = "", *, reason: str | None = None
    ) -> None:
        with self.db.connect(write=True) as connection:
            self.finish_in_transaction(connection, identifier, state, error, reason=reason)

    def finish_in_transaction(
        self,
        connection: sqlite3.Connection,
        identifier: str,
        state: str,
        error: str = "",
        *,
        reason: str | None = None,
    ) -> None:
        """Settle only the last committed candidate, atomically with ending/replacement."""
        if state not in {"stopped", "failed"}:
            raise ValueError("Invalid terminal state")
        end = EndContext.model_validate({"state": state, "reason": reason or state})
        row = self.require_session(connection, identifier)
        if row["state"] not in ACTIVE:
            return
        result = json.loads(row["result_json"])
        stamp = now()
        if (
            state == "stopped"
            and end.reason in {"stopped", "replaced", "source_ended"}
            and row["end_candidate_json"] != "{}"
        ):
            # A stop must not race ahead of the watchdog and turn a known fault into
            # an acceptance decision. Only normally ending, healthy sessions settle.
            station = connection.execute(
                "SELECT * FROM stations WHERE id=?", (row["station_id"],)
            ).fetchone()
            statuses = json.loads(station["detection_status_json"]) if station else []
            failed_source = any(
                item["session_id"] == identifier and item["state"] == "error" for item in statuses
            )
            if time.time() >= row["expires_at"]:
                state, error = "stopped", "已达到本次检测时长，未生成最终判定"
                end = EndContext(state="stopped", reason="timeout")
            elif not self.station_valid(row, station) or failed_source:
                state, error = "failed", "工位或视频采集异常，未生成最终判定"
                end = EndContext(state="failed", reason="failed")
        if (
            state == "stopped"
            and end.reason in {"stopped", "replaced", "source_ended"}
            and row["end_candidate_json"] != "{}"
        ):
            context = json.loads(row["context_json"])
            contract = context["plugin_contract"]
            if (
                contract["api_version"] < 3
                or not contract["capabilities"]["can_complete"]
                or not row["processed"]
            ):
                raise ValueError("Invalid persisted end candidate")
            candidate = EndVerdict.model_validate_json(row["end_candidate_json"])
            result = final_result(result, candidate, stamp)
            state = "completed"
        connection.execute(
            "UPDATE detection_sessions SET state=?,error=?,end_reason=?,result_json=?,end_candidate_json='{}',updated_at=? WHERE id=?",
            (
                state,
                error[:1000],
                end.reason,
                json.dumps(result, ensure_ascii=False, allow_nan=False),
                stamp,
                identifier,
            ),
        )

    @staticmethod
    def station_valid(row: sqlite3.Row, station: sqlite3.Row | None) -> bool:
        return bool(
            station is not None
            and station["enabled"]
            and station["detection_protocol"] == 1
            and not station["config_error"]
            and station["revision"] == row["station_revision"] == station["applied_revision"]
            and station["boot_id"] == row["boot_id"]
            and time.time() - station["last_seen"] < ONLINE_SECONDS
        )

    def record_plugin_end(self, identifier: str, report: EndReport) -> None:
        with self.db.connect(write=True) as connection:
            connection.execute(
                "UPDATE detection_sessions SET plugin_end_json=? WHERE id=? AND state NOT IN ('loading','waiting','running')",
                (report.model_dump_json(), identifier),
            )

    def active(self) -> list[sqlite3.Row]:
        with self.db.connect() as connection:
            return connection.execute(
                "SELECT * FROM detection_sessions WHERE state IN ('loading','waiting','running') ORDER BY created_at,id"
            ).fetchall()

    def cancelled(self, identifier: str) -> bool:
        with self.db.connect() as connection:
            row = self.require_session(connection, identifier)
            return row["state"] not in ACTIVE or time.time() >= row["expires_at"]
