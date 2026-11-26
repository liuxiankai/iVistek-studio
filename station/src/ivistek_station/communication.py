"""Bounded TCP controller and read-only WebSocket twin adapters, owned by the station."""

import asyncio
import hmac
import ipaddress
import json
import ssl
import threading
import time
from collections.abc import Awaitable, Callable
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from typing import Any

import grpc
from ivistek_contracts.v1 import station_pb2 as pb
from ivistek_contracts.v1.station_pb2_grpc import StationGatewayStub
from ivistek_runtime.config import Endpoint, Node
from ivistek_runtime.diagnostics import FieldMetrics
from ivistek_runtime.field import MAX_COMMAND, MAX_IMAGE_REPLY, MAX_REPLY, FieldCommand, FieldConfig
from ivistek_runtime.rpc import connect, credentials
from websockets.asyncio.server import ServerConnection, serve
from websockets.exceptions import ConnectionClosed

Send = Callable[[dict[str, Any]], Awaitable[None]]
Receive = Callable[[], Awaitable[str | bytes]]


class FieldBridge:
    def __init__(self, node: Node, endpoint: Endpoint, identity: pb.StationIdentity) -> None:
        self.node, self.endpoint, self.identity = node, endpoint, identity
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.desired: tuple[int, str] = (0, "{}")
        self.lease_until = 0.0
        self.revision = 0
        self.state, self.error = "disabled", ""
        self.thread: threading.Thread | None = None
        self.clients: set[asyncio.Task[None]] = set()
        self.stub: StationGatewayStub | None = None
        self.metrics = FieldMetrics()

    def metrics_json(self) -> str:
        with self.lock:
            return self.metrics.model_dump_json()

    def start(self) -> None:
        self.thread = threading.Thread(target=self.run, name="field-communication", daemon=True)
        self.thread.start()

    def apply(self, revision: int, raw: str, lease: float) -> None:
        with self.lock:
            self.desired, self.lease_until = (revision, raw or "{}"), lease

    def pause(self) -> None:
        with self.lock:
            self.lease_until = 0

    def status(self) -> tuple[int, str, str]:
        with self.lock:
            return self.revision, self.state, self.error

    def valid(self, version: tuple[int, str]) -> bool:
        with self.lock:
            return (
                not self.stop.is_set()
                and self.desired == version
                and time.monotonic() < self.lease_until
            )

    def mark(self, revision: int, state: str, error: str = "") -> None:
        with self.lock:
            self.revision, self.state, self.error = revision, state, error

    def close(self) -> None:
        self.stop.set()
        if self.thread:
            self.thread.join(12)

    def run(self) -> None:
        try:
            with connect(self.endpoint) as channel:
                self.stub = StationGatewayStub(channel)
                asyncio.run(self.supervise())
        except Exception:
            self.mark(self.revision, "error", "listen_failed")

    async def supervise(self) -> None:
        loop = asyncio.get_running_loop()
        loop.set_default_executor(ThreadPoolExecutor(max_workers=4, thread_name_prefix="field-rpc"))
        while not self.stop.is_set():
            with self.lock:
                version = self.desired
            if not self.valid(version):
                self.mark(version[0], "paused", "platform_unavailable")
                await asyncio.sleep(0.2)
                continue
            try:
                config = FieldConfig.model_validate_json(version[1])
            except ValueError:
                self.mark(version[0], "error", "invalid_config")
                await asyncio.sleep(1)
                continue
            if not config.enabled:
                self.mark(version[0], "disabled")
                await asyncio.sleep(0.2)
                continue
            context = None
            if not ipaddress.ip_address(config.host).is_loopback:
                if not self.node.endpoint.tls:
                    self.mark(version[0], "error", "tls_required")
                    await asyncio.sleep(1)
                    continue
            if self.node.endpoint.tls:
                try:
                    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
                    context.minimum_version = ssl.TLSVersion.TLSv1_2
                    context.load_cert_chain(
                        self.node.endpoint.tls.certificate, self.node.endpoint.tls.key
                    )
                    context.load_verify_locations(self.node.endpoint.tls.ca)
                    context.verify_mode = ssl.CERT_REQUIRED
                except (OSError, ssl.SSLError):
                    self.mark(version[0], "error", "listen_failed")
                    await asyncio.sleep(1)
                    continue
            tcp = None
            twin = None
            try:
                tcp = await asyncio.start_server(
                    partial(self.tcp, config=config, version=version),
                    config.host,
                    config.tcp_port,
                    ssl=context,
                    ssl_handshake_timeout=5 if context else None,
                    limit=MAX_COMMAND + 1,
                )
                if config.twin_enabled:
                    twin = await serve(
                        partial(self.websocket, config=config, version=version),
                        config.host,
                        config.twin_port,
                        ssl=context,
                        max_size=MAX_COMMAND,
                        max_queue=4,
                        write_limit=MAX_REPLY,
                        compression=None,
                        open_timeout=5,
                        close_timeout=1,
                        ping_interval=20,
                        ping_timeout=10,
                    )
                self.mark(version[0], "listening")
                while self.valid(version):
                    await asyncio.sleep(0.1)
            except (OSError, ValueError):
                self.mark(version[0], "error", "listen_failed")
                await asyncio.sleep(1)
            finally:
                if tcp:
                    tcp.close()
                if twin:
                    twin.close()
                tasks = list(self.clients)
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
                if tcp:
                    # Python 3.13 waits for active sockets too. Close sessions
                    # before waiting, including peers still in TLS handshakes.
                    tcp.close_clients()
                    await tcp.wait_closed()
                if twin:
                    await twin.wait_closed()

    def invoke(self, command: FieldCommand, version: tuple[int, str]) -> dict[str, Any]:
        if not self.valid(version) or self.stub is None:
            return self.failure(503, "平台连接失效，现场指令已暂停")
        try:
            began = time.monotonic()
            result = self.stub.FieldCommand(
                pb.FieldCommandRequest(
                    identity=self.identity,
                    field_revision=version[0],
                    command_json=command.model_dump_json(),
                ),
                timeout=4,
                metadata=credentials(self.endpoint),
            )
            if not self.valid(version):
                return self.failure(503, "连接或配置已变化，请重新连接后查询原请求")
            if len(result.payload_json.encode()) > (
                MAX_IMAGE_REPLY if command.include_image else MAX_REPLY
            ):
                raise ValueError("reply size")
            value = json.loads(result.payload_json)
            if (
                not isinstance(value, dict)
                or value.get("version") != 1
                or value.get("type") not in {"snapshot", "error"}
            ):
                raise ValueError("reply shape")
            if value["type"] == "snapshot" and (
                value.get("station_id") != self.identity.station_id
                or value.get("request_id") != command.request_id.hex
            ):
                raise ValueError("reply identity")
            if value.get("image_valid"):
                remaining = value.get("image_remaining_ms")
                packet = value.get("result")
                if (
                    not command.include_image
                    or value.get("image_requested") is not True
                    or value.get("valid") is not True
                    or value.get("terminal") is not False
                    or type(remaining) is not int
                    or not 0 < remaining <= 8000
                    or not isinstance(packet, dict)
                    or not isinstance(packet.get("jpeg_base64"), str)
                    or packet.get("session_id") != value.get("session_id")
                    or packet.get("station_id") != self.identity.station_id
                ):
                    raise ValueError("image identity or lifetime")
                remaining = max(0, remaining - int((time.monotonic() - began) * 1000))
                value["image_remaining_ms"] = remaining
                if not remaining:
                    value.update(
                        image_valid=False,
                        valid=False,
                        result=None,
                        judgment={"version": 1, "scope": "none", "outcome": "unknown"},
                    )
            return value
        except (grpc.RpcError, ValueError):
            return self.failure(
                503, "平台响应失败或超时；请使用原请求编号查询或重试，不要换编号重复启动"
            )

    @staticmethod
    def failure(code: int, message: str) -> dict[str, Any]:
        return {"version": 1, "type": "error", "code": code, "message": message}

    async def session(
        self,
        receive: Receive,
        send: Send,
        config: FieldConfig,
        version: tuple[int, str],
        readonly: bool,
    ) -> None:
        task = asyncio.current_task()
        authenticated = False
        if task is None or len(self.clients) >= 8:
            try:
                await asyncio.wait_for(send(self.failure(429, "现场连接数已达到上限")), 2)
            except (OSError, TimeoutError, ConnectionClosed):
                pass
            return
        self.clients.add(task)
        watcher: asyncio.Task[None] | None = None
        watched_command: FieldCommand | None = None
        watched_session = ""
        send_lock = asyncio.Lock()
        rpc_lock = asyncio.Lock()

        async def output(value: dict[str, Any]) -> None:
            async with send_lock:
                if not self.valid(version):
                    raise ConnectionError("lease expired")
                await asyncio.wait_for(send(value), 2)
                if value.get("type") == "snapshot":
                    with self.lock:
                        self.metrics.last_delivery_at = time.time()

        async def watch(command: FieldCommand, initial: str) -> None:
            previous = initial
            delivered = time.monotonic()
            status = command.model_copy(
                update={
                    "type": "status",
                    "code": "",
                    "product_id": "",
                    "inspection_item": "",
                    "attributes": {},
                    "diagnostic_id": None,
                }
            )
            try:
                while self.valid(version):
                    await asyncio.sleep(0.5)
                    # A slow status reply must not overtake this connection's stop reply.
                    async with rpc_lock:
                        value = await asyncio.to_thread(self.invoke, status, version)
                        event = str(value.get("event_id", "error"))
                        if event != previous or (
                            command.include_image and time.monotonic() - delivered >= 2
                        ):
                            await output(value)
                            previous = event
                            delivered = time.monotonic()
                    if value.get("terminal"):
                        return
            except (ValueError, OSError, TimeoutError, ConnectionClosed):
                task.cancel()

        try:
            raw = await asyncio.wait_for(receive(), 5)
            auth = json.loads(raw)
            if (
                not isinstance(auth, dict)
                or set(auth) != {"version", "type", "token"}
                or type(auth["version"]) is not int
                or auth["version"] != 1
                or auth["type"] != "auth"
                or not isinstance(auth["token"], str)
                or not hmac.compare_digest(auth["token"].encode(), config.token.encode())
            ):
                await output(self.failure(401, "现场通信凭据无效"))
                return
            authenticated = True
            with self.lock:
                if readonly:
                    self.metrics.twin_clients += 1
                else:
                    self.metrics.controller_clients += 1
            await output(
                {
                    "version": 1,
                    "type": "ready",
                    "station_id": self.identity.station_id,
                    "readonly": readonly,
                    "capabilities": {
                        "images": readonly,
                        "max_reply_bytes": MAX_IMAGE_REPLY if readonly else MAX_REPLY,
                        "image_heartbeat_ms": 2000,
                    },
                }
            )
            last_command = 0.0
            while self.valid(version):
                try:
                    raw = await asyncio.wait_for(receive(), 60)
                except TimeoutError:
                    if watcher:
                        continue
                    return
                if not raw:
                    return
                if time.monotonic() - last_command < 0.05:
                    await output(self.failure(429, "指令过于频繁"))
                    continue
                last_command = time.monotonic()
                try:
                    command = FieldCommand.model_validate_json(raw)
                except ValueError:
                    await output(self.failure(422, "指令格式无效，请核对协议版本、类型和请求编号"))
                    continue
                if readonly and command.type not in {"status", "subscribe"}:
                    await output(self.failure(403, "数字孪生连接只允许查询与订阅"))
                    continue
                if command.include_image and not readonly:
                    await output(self.failure(422, "请通过数字孪生 WebSocket 查询或订阅画面"))
                    continue
                async with rpc_lock:
                    began = time.monotonic()
                    value = await asyncio.to_thread(self.invoke, command, version)
                    with self.lock:
                        self.metrics.last_command = command.type
                        self.metrics.last_request_id = command.request_id
                        self.metrics.last_command_at = time.time()
                        self.metrics.last_elapsed_ms = (time.monotonic() - began) * 1000
                        self.metrics.last_reply_code = (
                            int(value.get("code", 503)) if value.get("type") == "error" else 200
                        )
                    # A new start replaces the subscription on this connection. Deliver
                    # the prior committed final decision before switching to its successor.
                    if (
                        command.type == "start"
                        and value.get("type") == "snapshot"
                        and watched_command is not None
                        and value.get("replaces_session_id") == watched_session
                    ):
                        prior_query = watched_command.model_copy(
                            update={
                                "type": "status",
                                "code": "",
                                "product_id": "",
                                "inspection_item": "",
                                "attributes": {},
                                "diagnostic_id": None,
                                "include_image": False,
                            }
                        )
                        prior = await asyncio.to_thread(self.invoke, prior_query, version)
                        if (
                            prior.get("session_id") == watched_session
                            and prior.get("judgment", {}).get("scope") == "final"
                        ):
                            await output(prior)
                    if command.diagnostic_id is not None:
                        value = dict(value, diagnostic_id=command.diagnostic_id.hex)
                    await output(value)
                    if command.type in {"start", "subscribe"} and value.get("type") == "snapshot":
                        if watcher:
                            watcher.cancel()
                            await asyncio.gather(watcher, return_exceptions=True)
                            watcher = None
                        watched_command, watched_session = command, str(value["session_id"])
                        if not value.get("terminal"):
                            watcher = asyncio.create_task(watch(command, str(value["event_id"])))
        except (ValueError, OSError, TimeoutError, ConnectionClosed):
            pass
        finally:
            if authenticated:
                with self.lock:
                    if readonly:
                        self.metrics.twin_clients -= 1
                    else:
                        self.metrics.controller_clients -= 1
            if watcher:
                watcher.cancel()
                await asyncio.gather(watcher, return_exceptions=True)
            self.clients.discard(task)

    async def tcp(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
        config: FieldConfig,
        version: tuple[int, str],
    ) -> None:
        async def receive() -> bytes:
            data = await reader.readline()
            if len(data) > MAX_COMMAND or (data and not data.endswith(b"\n")):
                raise ValueError("line size")
            return data

        async def send(value: dict[str, Any]) -> None:
            raw = json.dumps(value, ensure_ascii=False, allow_nan=False).encode() + b"\n"
            if len(raw) > MAX_REPLY:
                raise ValueError("reply size")
            writer.write(raw)
            await writer.drain()

        try:
            await self.session(receive, send, config, version, False)
        finally:
            try:
                # Let a rejected peer receive its response before closing with
                # unread auth bytes, which otherwise resets Windows sockets.
                if writer.can_write_eof() and not writer.is_closing():
                    try:
                        writer.write_eof()
                        await asyncio.wait_for(reader.read(MAX_COMMAND + 1), 0.2)
                    except (OSError, TimeoutError):
                        pass
            finally:
                writer.close()
                try:
                    await asyncio.wait_for(writer.wait_closed(), 2)
                except (OSError, TimeoutError):
                    pass

    async def websocket(
        self, websocket: ServerConnection, config: FieldConfig, version: tuple[int, str]
    ) -> None:
        async def send(value: dict[str, Any]) -> None:
            raw = json.dumps(value, ensure_ascii=False, allow_nan=False)
            if len(raw.encode()) > MAX_IMAGE_REPLY:
                raise ValueError("reply size")
            await websocket.send(raw)

        await self.session(websocket.recv, send, config, version, True)
