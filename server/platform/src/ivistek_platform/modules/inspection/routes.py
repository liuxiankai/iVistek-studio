import asyncio
import base64
import time
from io import BytesIO
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response
from ivistek_inspection_rules import Definition, Rect
from ivistek_inspection_rules.reference import ReferenceSample, calibrate_reference
from ivistek_inspection_rules.workflow import Issue
from PIL import Image
from pydantic import ValidationError

from ..accounts.service import Actor
from ..projects.models import BusinessError, new_id
from .catalog import AppEdit, Camera, Catalog, Named, Publish, Setup, TemplateEdit
from .execution import MAX_FRAME, Sessions
from .link import DeviceLink


class Preview(Setup):
    device_id: str = ""


def session_actor(request: Request) -> Actor:
    return request.state.actor


CurrentActor = Annotated[Actor, Depends(session_actor)]


async def image_content(request: Request) -> bytes:
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > MAX_FRAME:
            raise BusinessError(413, "样图过大，请缩小后重试")
        data.extend(chunk)
    return bytes(data)


def inspection_routes(catalog: Catalog, sessions: Sessions, link: DeviceLink) -> APIRouter:
    router = APIRouter(prefix="/api/inspection")

    @router.get("")
    def directory(actor: CurrentActor) -> dict[str, object]:
        return catalog.list(actor)

    @router.post("/workflow-check")
    def workflow_check(actor: CurrentActor, definition: Definition) -> list[Issue]:
        issues = (
            definition.workflow.issues(definition.mode) if definition.workflow is not None else []
        )
        with catalog.db.connect() as conn:
            return issues + catalog.model_issues(conn, actor, definition)

    @router.post("/reference-sample")
    async def reference_sample(
        request: Request, region: Annotated[Rect, Query()]
    ) -> ReferenceSample:
        content = await image_content(request)
        try:
            return await asyncio.to_thread(calibrate_reference, content, region)
        except ValidationError as error:
            reason = error.errors(include_input=False)[0]["msg"].removeprefix("Value error, ")
            raise BusinessError(422, reason) from None
        except ValueError as error:
            raise BusinessError(422, str(error)) from None

    @router.post("/templates", status_code=201)
    def create_template(actor: CurrentActor, edit: TemplateEdit) -> dict[str, object]:
        return catalog.save_template(actor, new_id(), edit, create=True)

    @router.put("/templates/{identifier}")
    def save_template(
        actor: CurrentActor, identifier: UUID, edit: TemplateEdit
    ) -> dict[str, object]:
        return catalog.save_template(actor, identifier.hex, edit, create=False)

    @router.post("/devices", status_code=201)
    def create_device(actor: CurrentActor, values: Named) -> dict[str, str]:
        registration = catalog.add_device(actor.workspace, values.name)
        endpoint = link.node.endpoint
        scheme = "grpcs" if endpoint.tls else "grpc"
        return {**registration, "rpc_url": f"{scheme}://{endpoint.address}"}

    @router.post("/devices/{device}/cameras", status_code=201)
    def add_camera(actor: CurrentActor, device: UUID, camera: Camera) -> dict[str, str]:
        return catalog.add_camera(actor.workspace, device.hex, camera)

    @router.post("/devices/{device}/cameras/{camera}/snapshot")
    def snapshot(actor: CurrentActor, device: UUID, camera: UUID) -> dict[str, str]:
        return {
            "image": base64.b64encode(
                link.capture(actor.workspace, device.hex, camera.hex)
            ).decode()
        }

    @router.post("/devices/{device}/apps", status_code=201)
    def create_app(actor: CurrentActor, device: UUID, edit: AppEdit) -> dict[str, object]:
        return catalog.save_app(actor, device.hex, new_id(), edit, create=True)

    @router.put("/devices/{device}/apps/{app}")
    def save_app(actor: CurrentActor, device: UUID, app: UUID, edit: AppEdit) -> dict[str, object]:
        return catalog.save_app(actor, device.hex, app.hex, edit, create=False)

    @router.post("/devices/{device}/apps/{app}/publish")
    def publish(actor: CurrentActor, device: UUID, app: UUID, values: Publish) -> dict[str, int]:
        return catalog.publish(actor, device.hex, app.hex, values.revision)

    @router.post("/devices/{device}/apps/{app}/withdraw")
    def withdraw(actor: CurrentActor, device: UUID, app: UUID, values: Publish) -> dict[str, int]:
        return catalog.withdraw(actor, device.hex, app.hex, values.revision)

    @router.get("/apps/{app}/results")
    def results(actor: CurrentActor, app: UUID) -> list[dict[str, object]]:
        with catalog.db.connect() as conn:
            catalog.app(conn, actor, app.hex)
            allowed = catalog.models(conn, actor).keys() if not actor.manages else set()
            return [
                sessions.response(row)
                for row in conn.execute(
                    "SELECT * FROM inspection_cycles WHERE workspace_id=? AND scope=? AND state<>'open' ORDER BY updated DESC LIMIT 20",
                    (actor.workspace, app.hex),
                )
                if actor.manages
                or Setup.model_validate_json(row["setup"]).definition.model_ids <= allowed
            ]

    @router.get("/apps/{app}/results/{cycle}/frames/{sequence}")
    def evidence(actor: CurrentActor, app: UUID, cycle: UUID, sequence: int) -> Response:
        with catalog.db.connect() as conn:
            catalog.app(conn, actor, app.hex)
            row = conn.execute(
                """SELECT e.image,c.setup FROM inspection_evidence e JOIN inspection_cycles c ON c.scope=e.scope AND c.id=e.id
                              WHERE c.workspace_id=? AND e.scope=? AND e.id=? AND e.sequence=?""",
                (actor.workspace, app.hex, cycle.hex, sequence),
            ).fetchone()
            if not row:
                raise BusinessError(404, "证据帧不存在或已过期")
            catalog.require_access(
                conn, actor, Setup.model_validate_json(row["setup"]).definition.model_ids
            )
        with Image.open(BytesIO(row[0])) as img:
            mime = Image.MIME.get(img.format or "")
        return Response(
            content=row[0],
            media_type=mime or "application/octet-stream",
            headers={"X-Content-Type-Options": "nosniff"},
        )

    @router.post("/previews", status_code=201)
    def preview(actor: CurrentActor, values: Preview) -> dict[str, object]:
        setup = Setup(definition=values.definition, regions=values.regions)
        return sessions.open(
            actor.workspace,
            values.device_id,
            "preview/" + actor.workspace,
            new_id(),
            0,
            setup,
            actor=actor,
        )

    @router.post("/previews/{preview_id}/frames/{sequence}")
    async def frame(
        actor: CurrentActor,
        preview_id: UUID,
        sequence: int,
        request: Request,
        last_frame: bool = False,
    ) -> dict[str, object]:
        data = await image_content(request)
        return await asyncio.to_thread(
            sessions.frame,
            "preview/" + actor.workspace,
            preview_id.hex,
            sequence,
            data,
            time.monotonic() + 60,
            actor=actor,
            last_frame=last_frame,
        )

    @router.post("/previews/{preview_id}/finish")
    def finish(actor: CurrentActor, preview_id: UUID) -> dict[str, object]:
        return sessions.finish("preview/" + actor.workspace, preview_id.hex, actor=actor)

    return router
