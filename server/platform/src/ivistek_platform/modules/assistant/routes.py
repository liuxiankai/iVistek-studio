"""Same-origin conversation boundaries. Confirmations never come from model output."""

import asyncio
import json
import time
from collections.abc import AsyncIterator
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from starlette.concurrency import run_in_threadpool

from ..projects.models import BusinessError
from .models import Decision, ThreadInput, TurnInput
from .service import Assistant


def assistant_routes(service: Assistant) -> APIRouter:
    def same_origin(request: Request) -> None:
        if request.method not in ("GET", "HEAD"):
            origin = request.headers.get("origin")
            if request.headers.get("sec-fetch-site") == "cross-site" or (
                origin and origin != str(request.base_url).rstrip("/")
            ):
                raise BusinessError(403, "请从平台页面操作对话助手")

    router = APIRouter(prefix="/api", dependencies=[Depends(same_origin)])

    @router.get("/assistant/threads")
    def threads() -> list[dict]:
        return service.threads()

    @router.post("/assistant/threads")
    def create(values: ThreadInput) -> dict:
        return service.create_thread(values)

    @router.get("/assistant/threads/{thread}")
    def detail(thread: UUID) -> dict:
        return service.detail(thread.hex)

    @router.get("/assistant/threads/{thread}/events")
    async def events(thread: UUID, request: Request) -> StreamingResponse:
        initial = await run_in_threadpool(service.detail, thread.hex)

        async def stream() -> AsyncIterator[str]:
            detail = initial
            previous = ""
            heartbeat = time.monotonic()
            while not await request.is_disconnected():
                payload = json.dumps(detail, ensure_ascii=False)
                if payload != previous:
                    yield f"event: snapshot\ndata: {payload}\n\n"
                    previous = payload
                elif time.monotonic() - heartbeat >= 10:
                    yield ": keep-alive\n\n"
                    heartbeat = time.monotonic()
                if not any(t["state"] in ("queued", "running") for t in detail["turns"]):
                    yield "event: complete\ndata: {}\n\n"
                    return
                await asyncio.sleep(0.2)
                detail = await run_in_threadpool(service.detail, thread.hex)

        return StreamingResponse(
            stream(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache, no-store", "X-Accel-Buffering": "no"},
        )

    @router.post("/assistant/threads/{thread}/messages")
    def send(thread: UUID, values: TurnInput) -> dict:
        return service.send(thread.hex, values)

    @router.post("/assistant/threads/{thread}/stop")
    def stop(thread: UUID) -> dict:
        return service.cancel_turn(thread.hex)

    @router.post("/assistant/actions/{action}/decision")
    def decide(action: UUID, values: Decision) -> dict:
        return service.decide(action.hex, values.decision)

    @router.post("/assistant/actions/{action}/cancel-task")
    def cancel(action: UUID) -> dict:
        return service.cancel_task(action.hex)

    return router
