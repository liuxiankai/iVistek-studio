"""Authenticated station commands routed to frozen applications and request-scoped sessions."""

import json
import time
from uuid import NAMESPACE_URL, uuid5

from ivistek_contracts.v1 import station_pb2 as pb
from ivistek_runtime.field import MAX_COMMAND, FieldCommand, FieldConfig
from pydantic import ValidationError

from ..projects.models import BusinessError, now
from ..stations.diagnostics import Diagnostics
from ..stations.service import ONLINE_SECONDS, Stations
from .judgment import judgment
from .models import ACTIVE, StartInput
from .repository import Repository
from .service import Detections


class FieldGateway:
    def __init__(self, repository: Repository, service: Detections) -> None:
        self.repository, self.service = repository, service

    def command(self, request: pb.FieldCommandRequest) -> dict[str, object]:
        if len(request.command_json.encode()) > MAX_COMMAND:
            raise BusinessError(422, "现场指令过大")
        try:
            command = FieldCommand.model_validate_json(request.command_json)
        except ValidationError:
            raise BusinessError(422, "现场指令格式无效") from None
        if self.service.stop.is_set():
            raise BusinessError(503, "检测服务未运行")
        digest = Stations.identity(request.identity)
        request_key = uuid5(
            NAMESPACE_URL, f"ivistek:field:{request.identity.station_id}:{command.request_id.hex}"
        )
        with self.repository.db.connect(write=command.type in {"start", "stop"}) as connection:
            station = Stations.require(connection, request.identity.station_id)
            Stations.owner(station, request.identity, digest, current_boot=True)
            if (
                not station["enabled"]
                or time.time() - station["last_seen"] >= ONLINE_SECONDS
                or station["field_revision"] != request.field_revision
                or not FieldConfig.model_validate_json(station["field_config_json"]).enabled
            ):
                raise BusinessError(409, "工位离线、停用或通信配置已变化")
            Diagnostics.authorize(connection, station, command)
            row = connection.execute(
                "SELECT * FROM detection_sessions WHERE station_id=? AND request_id=?",
                (station["id"], request_key.hex),
            ).fetchone()
            if command.type == "start":
                if row:
                    context = json.loads(row["context_json"])
                    trigger = context.get("external_trigger", {})
                    if (
                        trigger.get("code"),
                        trigger.get("product_id"),
                        trigger.get("inspection_item", ""),
                        trigger.get("attributes", {}),
                    ) != (
                        command.code,
                        command.product_id,
                        command.inspection_item,
                        command.attributes,
                    ):
                        raise BusinessError(
                            409, "相同请求编号不能更改检测指令码、产品编号或方案匹配条件"
                        )
                else:
                    app = connection.execute(
                        "SELECT * FROM detection_apps WHERE station_id=? AND external_code=? AND deleted_at IS NULL",
                        (station["id"], command.code),
                    ).fetchone()
                    if not app:
                        raise BusinessError(404, "此工位没有绑定该检测指令码的应用")
                    external: dict[str, object] = {
                        "request_id": command.request_id.hex,
                        "code": command.code,
                        "product_id": command.product_id,
                        "field_revision": request.field_revision,
                        "inspection_item": command.inspection_item,
                        "attributes": command.attributes,
                    }
                    if command.diagnostic_id:
                        external["origin"] = "diagnostic"
                    created = self.repository.start_session(
                        app["id"],
                        StartInput(
                            request_id=request_key,
                            revision=app["revision"],
                            inspection_item=command.inspection_item,
                            attributes=command.attributes,
                            product_id=command.product_id,
                        ),
                        connection=connection,
                        external=external,
                        replace_active=True,
                        check_model_file=self.service.check_model_file,
                    )
                    row = self.repository.require_session(connection, str(created["id"]))
            if not row:
                raise BusinessError(404, "未找到此请求对应的检测会话，请使用原启动请求编号")
            if command.type == "stop":
                connection.execute(
                    "UPDATE detection_sessions SET state='stopped',end_reason='stopped',error='上位机已停止检测',updated_at=? WHERE id=? AND state IN ('loading','waiting','running')",
                    (now(), row["id"]),
                )
                row = self.repository.require_session(connection, row["id"])
            context = json.loads(row["context_json"])
            state = row["state"]
            terminal = state not in ACTIVE
            last = json.loads(row["result_json"])
            identifier = row["id"]
            trigger = context["external_trigger"]
            response: dict[str, object] = {
                "version": 1,
                "type": "snapshot",
                "request_id": trigger["request_id"],
                "session_id": identifier,
                "station_id": station["id"],
                "product_id": trigger["product_id"],
                "code": trigger["code"],
                "plan_id": context.get("plan_id", ""),
                "plan_name": context.get("plan_name", ""),
                "inspection_item": context.get("inspection_item", ""),
                "attributes": trigger.get("attributes", {}),
                "app_id": row["app_id"],
                "app_revision": row["app_revision"],
                "station_revision": row["station_revision"],
                "field_revision": trigger["field_revision"],
                "state": state,
                "terminal": terminal,
                "end_reason": row["end_reason"],
                "replaces_session_id": row["replaces_session_id"],
                "replaced_by_session_id": row["replaced_by_session_id"],
                "message": row["error"],
                "categories": context["categories"],
                "result": None,
                "valid": False,
                "image_requested": command.include_image,
                "image_valid": False,
                "image_remaining_ms": 0,
            }
        if state == "completed":
            response["result"], response["valid"] = last, True
        elif not terminal:
            latest = self.service.latest(identifier, include_image=command.include_image)
            if latest:
                response["image_remaining_ms"] = latest.pop("image_remaining_ms", 0)
                response["image_valid"] = bool(latest.get("jpeg_base64"))
                response["result"], response["valid"] = latest, True
        # Interrupted/stopped sessions never re-emit a prior success as a current result.
        result = response["result"]
        response["judgment"] = judgment(state, result if isinstance(result, dict) else None)
        sequence = result.get("sequence", 0) if isinstance(result, dict) else 0
        response["event_id"] = f"{identifier}:{state}:{sequence}:{int(bool(response['valid']))}"
        response["sent_at"] = now()
        return response
