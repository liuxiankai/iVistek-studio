"""One authenticated TCP command; explicit request ID makes retries reviewable."""

import argparse
import json
import os
import select
import socket
import ssl
import sys
import time
from uuid import UUID

from ivistek_runtime.field import MAX_REPLY, FieldCommand


def main() -> int:
    parser = argparse.ArgumentParser(description="iVistek 工位上位机 TCP 接入示例")
    parser.add_argument("action", choices=["start", "status", "stop", "subscribe"])
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=18800)
    parser.add_argument("--station-id", required=True)
    parser.add_argument("--request-id", required=True, type=UUID)
    parser.add_argument("--code", default="")
    parser.add_argument("--product-id", default="")
    parser.add_argument("--inspection-item", default="")
    parser.add_argument("--attributes", default="{}", help="JSON 属性对象")
    parser.add_argument("--ca")
    parser.add_argument("--certificate")
    parser.add_argument("--key")
    parser.add_argument("--seconds", type=int, default=30, help="订阅最长观察秒数")
    args = parser.parse_args()
    try:
        token = os.environ["IVISTEK_FIELD_TOKEN"]
        if not 1 <= args.seconds <= 3600:
            raise ValueError("invalid duration")
        command = FieldCommand(
            version=1,
            type=args.action,
            request_id=args.request_id,
            code=args.code,
            product_id=args.product_id,
            inspection_item=args.inspection_item,
            attributes=json.loads(args.attributes),
        )
        context = None
        if any((args.ca, args.certificate, args.key)):
            if not all((args.ca, args.certificate, args.key)):
                raise ValueError("incomplete TLS settings")
            context = ssl.create_default_context(cafile=args.ca)
            context.load_cert_chain(args.certificate, args.key)
        elif args.host not in {"127.0.0.1", "::1", "localhost"}:
            raise ValueError("remote connection requires mutual TLS")
        with socket.create_connection((args.host, args.port), timeout=5) as raw:
            with context.wrap_socket(raw, server_hostname=args.host) if context else raw as client:
                buffer = bytearray()

                def receive(timeout: float = 5) -> dict | None:
                    until = time.monotonic() + timeout
                    while b"\n" not in buffer:
                        if len(buffer) >= MAX_REPLY:
                            raise ValueError("reply size")
                        remaining = until - time.monotonic()
                        if remaining <= 0:
                            return None
                        if not (isinstance(client, ssl.SSLSocket) and client.pending()):
                            if not select.select([client], [], [], remaining)[0]:
                                return None
                        chunk = client.recv(min(4096, MAX_REPLY - len(buffer)))
                        if not chunk:
                            raise ValueError("invalid or closed stream")
                        buffer.extend(chunk)
                    end = buffer.index(b"\n")
                    line = bytes(buffer[:end])
                    del buffer[: end + 1]
                    value = json.loads(line)
                    if not isinstance(value, dict) or value.get("version") != 1:
                        raise ValueError("invalid reply")
                    return value

                def send(value: dict) -> None:
                    client.sendall(json.dumps(value, ensure_ascii=False).encode() + b"\n")

                send({"version": 1, "type": "auth", "token": token})
                ready = receive()
                if (
                    not ready
                    or ready.get("type") != "ready"
                    or ready.get("station_id") != args.station_id
                ):
                    raise ValueError("authentication or station mismatch")
                send(command.model_dump(mode="json"))
                deadline = time.monotonic() + args.seconds
                session_id = ""
                last_reply = time.monotonic()
                while True:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        return 0 if session_id else 1
                    reply = receive(min(2, remaining))
                    if reply is None:
                        if time.monotonic() - last_reply >= 5:
                            raise TimeoutError("no reply")
                        if args.action == "subscribe" and session_id:
                            send(
                                {"version": 1, "type": "status", "request_id": args.request_id.hex}
                            )
                        continue
                    last_reply = time.monotonic()
                    if reply.get("type") == "snapshot":
                        if (
                            reply.get("request_id") != args.request_id.hex
                            or reply.get("station_id") != args.station_id
                        ):
                            raise ValueError("reply identity mismatch")
                        if not isinstance(reply.get("session_id"), str) or not reply["session_id"]:
                            raise ValueError("invalid session")
                        if session_id and session_id != reply["session_id"]:
                            raise ValueError("session changed")
                        session_id = reply["session_id"]
                    elif reply.get("type") != "error":
                        raise ValueError("unexpected reply")
                    print(json.dumps(reply, ensure_ascii=False), flush=True)
                    if (
                        args.action != "subscribe"
                        or reply.get("terminal")
                        or reply.get("type") == "error"
                    ):
                        return 0 if reply.get("type") == "snapshot" else 1
    except (OSError, ValueError, KeyError):
        print(
            "连接、配置或回复校验失败。请使用原 request-id 查询状态；不要换编号重复启动。",
            file=sys.stderr,
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
