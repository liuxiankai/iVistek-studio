"""Commission through the real local field listeners without importing platform logic."""

import base64
import ipaddress
import json
import socket
import ssl
import threading
import time
from collections import OrderedDict
from concurrent.futures import Future, ThreadPoolExecutor
from typing import Any

import cv2
import numpy as np
from ivistek_contracts.v1 import station_pb2 as pb
from ivistek_runtime.config import Node
from ivistek_runtime.field import MAX_IMAGE_REPLY, MAX_REPLY, FieldCommand, FieldConfig
from websockets.sync.client import connect


class DiagnosticFailure(Exception):
    pass


class Commissioning:
    def __init__(self, node: Node) -> None:
        self.node = node
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="station-commission")
        self.lock = threading.Lock()
        self.future: Future[pb.DiagnosticReport] | None = None
        self.active = ""
        self.completed: OrderedDict[str, pb.DiagnosticReport] = OrderedDict()
        self.closed = False

    def report(self) -> pb.DiagnosticReport | None:
        with self.lock:
            if self.future and self.future.done():
                result = self.future.result()
                self.completed[self.active] = result
                self.future = None
                while len(self.completed) > 100:
                    self.completed.popitem(last=False)
            return self.completed.get(self.active)

    def apply(self, task: pb.DiagnosticTask, revision: int, raw: str) -> None:
        self.report()
        with self.lock:
            if self.closed or not task.id or self.future:
                return
            self.active = task.id
            if task.id in self.completed:
                return
            frozen = pb.DiagnosticTask()
            frozen.CopyFrom(task)
            self.future = self.pool.submit(self.execute, frozen, revision, raw)

    def close(self) -> None:
        with self.lock:
            self.closed = True
        self.pool.shutdown(wait=True, cancel_futures=True)

    def execute(self, task: pb.DiagnosticTask, revision: int, raw: str) -> pb.DiagnosticReport:
        started = time.monotonic()
        error, reply = "", {}
        try:
            if task.expires_at <= time.time():
                raise DiagnosticFailure("expired")
            if task.field_revision != revision:
                raise DiagnosticFailure("changed")
            config = FieldConfig.model_validate_json(raw)
            command = FieldCommand.model_validate_json(task.command_json)
            if (
                command.diagnostic_id is None
                or command.diagnostic_id.hex != task.id
                or task.transport not in {"controller", "twin"}
            ):
                raise DiagnosticFailure("invalid_reply")
            if not config.enabled or (task.transport == "twin" and not config.twin_enabled):
                raise DiagnosticFailure("unavailable")
            host = config.host
            if ipaddress.ip_address(host).is_unspecified:
                host = "::1" if ":" in host else "127.0.0.1"
            context = None
            if self.node.endpoint.tls:
                tls = self.node.endpoint.tls
                context = ssl.create_default_context(cafile=tls.ca)
                context.load_cert_chain(tls.certificate, tls.key)
            elif not ipaddress.ip_address(host).is_loopback:
                raise DiagnosticFailure("tls_error")
            auth = json.dumps({"version": 1, "type": "auth", "token": config.token})

            def parse(data: str | bytes) -> dict[str, Any]:
                if len(data.encode() if isinstance(data, str) else data) > (
                    MAX_IMAGE_REPLY if command.include_image else MAX_REPLY
                ):
                    raise DiagnosticFailure("invalid_reply")
                value = json.loads(data)
                if not isinstance(value, dict):
                    raise DiagnosticFailure("invalid_reply")
                return value

            def ready(value: dict[str, Any]) -> None:
                if value.get("type") != "ready" or value.get("station_id") != self.node.service_id:
                    raise DiagnosticFailure("auth_failed")

            if task.transport == "twin":
                address = f"[{host}]" if ":" in host else host
                with connect(
                    f"{'wss' if context else 'ws'}://{address}:{config.twin_port}",
                    ssl=context,
                    open_timeout=3,
                    close_timeout=1,
                    max_size=MAX_IMAGE_REPLY if command.include_image else MAX_REPLY,
                    proxy=None,
                ) as client:
                    client.send(auth)
                    ready(parse(client.recv(timeout=3)))
                    client.send(command.model_dump_json())
                    reply = parse(client.recv(timeout=6))
            else:
                with socket.create_connection((host, config.tcp_port), timeout=3) as raw_socket:
                    with (
                        context.wrap_socket(raw_socket, server_hostname=host)
                        if context
                        else raw_socket as client_socket
                    ):
                        buffer = bytearray()

                        def receive_line(timeout: float) -> bytes:
                            deadline = time.monotonic() + timeout
                            while b"\n" not in buffer:
                                remaining = deadline - time.monotonic()
                                if remaining <= 0:
                                    raise TimeoutError()
                                client_socket.settimeout(remaining)
                                chunk = client_socket.recv(min(4096, MAX_REPLY + 1 - len(buffer)))
                                if not chunk or len(buffer) + len(chunk) > MAX_REPLY:
                                    raise DiagnosticFailure("invalid_reply")
                                buffer.extend(chunk)
                            end = buffer.index(b"\n")
                            line = bytes(buffer[:end])
                            del buffer[: end + 1]
                            return line

                        client_socket.sendall(auth.encode() + b"\n")
                        ready(parse(receive_line(3)))
                        client_socket.settimeout(3)
                        client_socket.sendall(command.model_dump_json().encode() + b"\n")
                        reply = parse(receive_line(6))
            if reply.get("version") != 1 or reply.get("type") not in {"snapshot", "error"}:
                raise DiagnosticFailure("invalid_reply")
            if reply["type"] == "snapshot" and (
                reply.get("station_id") != self.node.service_id
                or reply.get("request_id") != command.request_id.hex
            ):
                raise DiagnosticFailure("invalid_reply")
            packet = reply.get("result")
            if isinstance(packet, dict):
                jpeg = packet.pop("jpeg_base64", None)
                if jpeg is not None:
                    content = base64.b64decode(jpeg, validate=True)
                    image = cv2.imdecode(np.frombuffer(content, dtype=np.uint8), cv2.IMREAD_COLOR)
                    if image is None or (image.shape[1], image.shape[0]) != (
                        packet.get("width"),
                        packet.get("height"),
                    ):
                        raise DiagnosticFailure("invalid_reply")
                    reply["image_receipt"] = {
                        "received": True,
                        "bytes": len(content),
                        "sequence": packet.get("sequence"),
                    }
        except DiagnosticFailure as cause:
            error = str(cause)
        except ssl.SSLError:
            error = "tls_error"
        except TimeoutError:
            error = "timeout"
        except OSError:
            error = "connect_failed"
        except Exception:
            error = "invalid_reply"
        return pb.DiagnosticReport(
            id=task.id,
            error_code=error,
            reply_json=json.dumps(reply if not error else {}, ensure_ascii=False),
            elapsed_ms=(time.monotonic() - started) * 1000,
        )
