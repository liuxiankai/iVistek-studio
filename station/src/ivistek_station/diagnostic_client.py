"""A bounded client of the real field listener, shared by both commissioning modes."""

import base64
import ipaddress
import json
import socket
import ssl
import time
from typing import Any

import cv2
import numpy as np
from ivistek_runtime.config import Node
from ivistek_runtime.field import MAX_IMAGE_REPLY, MAX_REPLY, FieldCommand, FieldConfig
from websockets.sync.client import ClientConnection, connect


class DiagnosticFailure(Exception):
    pass


def parse_reply(data: str | bytes, station_id: str) -> dict[str, Any]:
    if len(data.encode() if isinstance(data, str) else data) > MAX_IMAGE_REPLY:
        raise DiagnosticFailure("invalid_reply")
    value = json.loads(data)
    if not isinstance(value, dict) or value.get("version") != 1:
        raise DiagnosticFailure("invalid_reply")
    if value.get("type") not in {"snapshot", "error", "ready"}:
        raise DiagnosticFailure("invalid_reply")
    if value["type"] != "error" and value.get("station_id") != station_id:
        raise DiagnosticFailure("invalid_reply")
    packet = value.get("result")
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
            value["image_receipt"] = {
                "received": True,
                "bytes": len(content),
                "sequence": packet.get("sequence"),
            }
    if len(json.dumps(value).encode()) > MAX_REPLY:
        raise DiagnosticFailure("invalid_reply")
    return value


class FieldClient:
    def __init__(self, node: Node, config: FieldConfig, transport: str) -> None:
        self.node, self.config, self.transport = node, config, transport
        self.socket: socket.socket | None = None
        self.websocket: ClientConnection | None = None
        self.buffer = bytearray()

    def open(self) -> dict[str, Any]:
        config = self.config
        if not config.enabled or (self.transport == "twin" and not config.twin_enabled):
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
        if self.transport == "twin":
            address = f"[{host}]" if ":" in host else host
            self.websocket = connect(
                f"{'wss' if context else 'ws'}://{address}:{config.twin_port}",
                ssl=context,
                open_timeout=3,
                close_timeout=1,
                max_size=MAX_IMAGE_REPLY,
                proxy=None,
            )
        else:
            self.socket = socket.create_connection((host, config.tcp_port), timeout=3)
            if context:
                self.socket = context.wrap_socket(self.socket, server_hostname=host)
        # Authentication is deliberately excluded from all logs.
        self.send_raw(json.dumps({"version": 1, "type": "auth", "token": config.token}))
        ready = self.receive(3)
        if ready.get("type") != "ready":
            raise DiagnosticFailure("auth_failed")
        return ready

    def send_raw(self, value: str) -> None:
        if self.websocket:
            self.websocket.send(value)
        elif self.socket:
            self.socket.settimeout(2)
            self.socket.sendall(value.encode() + b"\n")
        else:
            raise DiagnosticFailure("unavailable")

    def send(self, command: FieldCommand) -> None:
        self.send_raw(command.model_dump_json())

    def receive(self, timeout: float) -> dict[str, Any]:
        if self.websocket:
            return parse_reply(self.websocket.recv(timeout=timeout), self.node.service_id)
        if not self.socket:
            raise DiagnosticFailure("unavailable")
        deadline = time.monotonic() + timeout
        while b"\n" not in self.buffer:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError()
            self.socket.settimeout(remaining)
            chunk = self.socket.recv(min(4096, MAX_REPLY + 1 - len(self.buffer)))
            if not chunk:
                raise DiagnosticFailure("unavailable")
            self.buffer.extend(chunk)
            if len(self.buffer) > MAX_REPLY:
                raise DiagnosticFailure("invalid_reply")
        end = self.buffer.index(b"\n")
        line = bytes(self.buffer[:end])
        del self.buffer[: end + 1]
        return parse_reply(line, self.node.service_id)

    def close(self) -> None:
        if self.websocket:
            self.websocket.close()
        if self.socket:
            self.socket.close()


def failure_code(error: Exception) -> str:
    if isinstance(error, DiagnosticFailure):
        return str(error)
    if isinstance(error, ssl.SSLError):
        return "tls_error"
    if isinstance(error, TimeoutError):
        return "timeout"
    if isinstance(error, OSError):
        return "connect_failed"
    return "invalid_reply"
