import asyncio
import time
from typing import Annotated

from fastapi import APIRouter, Header, Query, Response
from ivistek_runtime.config import Node, is_loopback

from .communication import CommunicationInput, Communications
from .diagnostic_live import LiveInput
from .diagnostics import DiagnosticInput
from .models import StationConfigInput
from .service import Stations
from .video import PreviewResponse, PreviewVideos


def station_routes(service: Stations, node: Node) -> APIRouter:
    router = APIRouter(prefix="/api/stations")
    communications = Communications(service.db)
    videos = PreviewVideos(service)

    @router.get("/{station_id}/diagnostics")
    def diagnostics(station_id: str, response: Response) -> dict[str, object]:
        response.headers["Cache-Control"] = "no-store"
        return service.diagnostics.snapshot(station_id)

    @router.post("/{station_id}/diagnostics", status_code=202)
    def commission(station_id: str, values: DiagnosticInput) -> dict[str, object]:
        return service.diagnostics.create(station_id, values)

    @router.post("/{station_id}/diagnostics/connection")
    def diagnostic_connection(station_id: str, values: LiveInput) -> dict[str, object]:
        return service.diagnostics.connection(station_id, values)

    @router.get("/{station_id}/communication")
    def communication(station_id: str) -> dict[str, object]:
        return communications.get(station_id)

    @router.put("/{station_id}/communication")
    def configure_communication(station_id: str, values: CommunicationInput) -> dict[str, object]:
        return communications.save(station_id, values)

    @router.get("/connection/setup")
    def connection_setup() -> dict[str, object]:
        return {
            "platform_id": node.service_id,
            "platform_address": node.endpoint.address,
            "local_only": is_loopback(node.bind or node.endpoint.address),
            "tls": node.endpoint.tls is not None,
            "token_env": node.endpoint.token_env,
        }

    @router.get("")
    def stations(
        page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100)
    ) -> dict[str, object]:
        return service.list(page, page_size=page_size)

    @router.get("/{station_id}")
    def station(station_id: str) -> dict[str, object]:
        return service.get(station_id)

    @router.put("/{station_id}/configuration")
    def configure(station_id: str, values: StationConfigInput) -> dict[str, object]:
        return service.configure(station_id, values)

    @router.get("/{station_id}/configuration/history")
    def history(
        station_id: str, page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100)
    ) -> dict[str, object]:
        return service.history(station_id, page, page_size=page_size)

    @router.get("/{station_id}/sources/{source_id}/preview")
    def preview(
        station_id: str,
        source_id: str,
        after: Annotated[int | None, Header(alias="X-Last-Frame-Sequence", ge=0)] = None,
    ) -> Response:
        frame = service.preview(station_id, source_id)
        if frame and after == frame.sequence:
            fresh = service.previews.wait_next(station_id, source_id, frame)
            # Revalidate station identity/configuration after the wait, outside any
            # database transaction. Disabled/replaced streams cannot leak old images.
            frame = service.preview(station_id, source_id) if fresh else None
        headers = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}
        if not frame:
            return Response(status_code=204, headers=headers)
        return Response(
            frame.jpeg,
            media_type="image/jpeg",
            headers=headers
            | {
                "X-Frame-Sequence": str(frame.sequence),
                "X-Config-Revision": str(frame.revision),
                "X-Frame-Time-Ms": str(frame.capture_time_ms or frame.received * 1000),
                "X-Frame-Remaining-Ms": str(
                    max(0, int(3000 - (time.monotonic() - frame.received) * 1000))
                ),
            },
        )

    @router.get("/{station_id}/sources/{source_id}/preview/video")
    async def preview_video(station_id: str, source_id: str) -> Response:
        await asyncio.to_thread(service.video_preview, station_id, source_id)
        stream = videos.stream(station_id, source_id)
        try:
            first = await anext(stream)
        except StopAsyncIteration:
            return Response(status_code=204, headers={"Cache-Control": "no-store"})

        return PreviewResponse(stream, first)

    return router
