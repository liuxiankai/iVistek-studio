"""Loopback-only setup page with per-launch capability and same-origin requests."""

import argparse
import hmac
import json
import logging
import os
import secrets
import signal
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

from filelock import Timeout
from pydantic import Field, ValidationError

from .configuration import Config, Settings, SetupError, build, read, revision, save, settings
from .runtime import Runtime, check, environment

ASSETS = Path(__file__).parent / "static"


class Action(Config):
    settings: Settings
    revision: str = Field(max_length=64)
    token: str = Field(default="", max_length=512, repr=False)


class Setup:
    assets = ASSETS
    asset_names: dict[str, str] = {}

    def __init__(self, path: Path) -> None:
        self.path = path.resolve()
        self.base = read(self.path)
        self.revision = revision(self.path)
        self.token = os.environ.get(self.base.remotes["platform"].endpoint.token_env, "")
        self.runtime: Runtime | None = None

    def state(self) -> dict[str, object]:
        return {
            "settings": settings(self.base).model_dump(),
            "revision": self.revision,
            "config_path": str(self.path),
            "has_token": bool(self.token),
            "identity_locked": (self.base.nodes["station"].data_dir / "registration.key").exists(),
            "status": self.runtime.status()
            if self.runtime
            else {"running": False, "connected": False, "message": "尚未启动工位。"},
        }

    def action(self, name: str, data: object) -> dict[str, object]:
        if name == "stop":
            if data != {}:
                raise SetupError("停止请求格式无效。")
            if self.runtime:
                self.runtime.close()
            return self.state()
        if name not in {"test", "save", "start"}:
            raise SetupError("未知操作。")
        values = Action.model_validate(data)
        if self.runtime and self.runtime.thread.is_alive():
            raise SetupError("请先停止本窗口运行的工位，再修改或测试连接。")
        if revision(self.path) != values.revision or values.revision != self.revision:
            raise SetupError("配置已变化，请关闭并重新打开设置窗口。")
        config = build(self.base, values.settings)
        token = values.token or self.token
        with environment(config, token):
            if name in {"test", "start"}:
                check(config)
        if name in {"save", "start"}:
            self.revision = save(self.path, config, values.revision)
            self.base, self.token = config, token
        if name == "start":
            self.runtime = Runtime(config, token)
            self.runtime.start()
        result = self.state()
        result["message"] = {
            "test": "平台连接与凭据验证通过；尚未注册工位。点击保存并启动后确认注册结果。",
            "save": "配置已保存。接入凭据仅保留在本设置进程内，未写入配置文件。",
            "start": "配置已保存，正在注册工位。",
        }[name]
        return result

    def close(self) -> None:
        if self.runtime:
            self.runtime.close()
        self.token = ""


class SetupServer(HTTPServer):
    def __init__(self, setup: Setup) -> None:
        super().__init__(("127.0.0.1", 0), Handler)
        self.setup = setup
        self.capability = secrets.token_urlsafe(32)
        self.origin = f"http://127.0.0.1:{self.server_port}"
        self.timeout = 0.5

    @property
    def url(self) -> str:
        return f"{self.origin}/#{self.capability}"


class Handler(BaseHTTPRequestHandler):
    server: SetupServer

    def setup(self) -> None:
        super().setup()
        self.connection.settimeout(8)

    def log_message(self, format: str, *args: Any) -> None:
        # Never log request paths, bodies, credentials or capability tokens.
        pass

    def reply(self, status: int, body: bytes, content_type: str = "application/json") -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
            "frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
        )
        self.end_headers()
        self.wfile.write(body)

    def json(self, status: int, value: object) -> None:
        self.reply(status, json.dumps(value, ensure_ascii=False).encode())

    def allowed(self, authenticated: bool) -> bool:
        origin = self.server.origin
        if (
            self.headers.get("Host") != origin.removeprefix("http://")
            or self.headers.get("Origin", origin) != origin
        ):
            self.json(403, {"message": "请从启动窗口提供的本机地址打开设置页。"})
            return False
        if authenticated and not hmac.compare_digest(
            self.headers.get("X-Setup-Token", "").encode(), self.server.capability.encode()
        ):
            self.json(403, {"message": "设置会话已失效，请从启动窗口重新打开页面。"})
            return False
        return True

    def do_GET(self) -> None:
        if not self.allowed(self.path.startswith("/api/")):
            return
        if self.path == "/api/state":
            self.json(200, self.server.setup.state())
            return
        assets = {
            "/": ("index.html", "text/html; charset=utf-8"),
            "/app.js": ("app.js", "text/javascript; charset=utf-8"),
            "/style.css": ("style.css", "text/css; charset=utf-8"),
        }
        if asset := assets.get(self.path):
            name = self.server.setup.asset_names.get(asset[0], asset[0])
            self.reply(200, (self.server.setup.assets / name).read_bytes(), asset[1])
        else:
            self.json(404, {"message": "页面不存在。"})

    def do_POST(self) -> None:
        try:
            size = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            size = 0
        # Consume a bounded, framed body before rejecting the request. Closing with
        # unread bytes can reset Windows sockets and discard the 403 response.
        framed = 0 < size <= 16384 and not self.headers.get("Transfer-Encoding")
        body = self.rfile.read(size) if framed else b""
        if not self.allowed(True):
            return
        if (
            not framed
            or len(body) != size
            or self.headers.get("Content-Type") != "application/json"
        ):
            self.json(400, {"message": "请求格式或大小无效。"})
            return
        if self.path not in {"/api/test", "/api/save", "/api/start", "/api/stop"}:
            self.json(404, {"message": "操作不存在。"})
            return
        try:
            result = self.server.setup.action(self.path.removeprefix("/api/"), json.loads(body))
            self.json(200, result)
        except SetupError as error:
            self.json(409, {"message": str(error)})
        except Timeout:
            self.json(409, {"message": "工位或配置正在使用中，请先在原启动窗口停止工位。"})
        except ValidationError as error:
            # Include field names, never submitted values or exception context.
            fields = ", ".join(".".join(map(str, item["loc"])) for item in error.errors())
            self.json(
                422, {"message": f"配置不符合要求（{fields}）。请检查编号、地址及远程连接证书。"}
            )
        except (ValueError, OSError):
            self.json(
                422,
                {
                    "message": "请检查接入凭据格式（32～512 位无空白 ASCII）、配置格式、文件权限和证书。"
                },
            )
        except Exception:
            self.json(500, {"message": "设置操作失败，请关闭设置窗口后重试。"})


def run(path: Path, open_browser: bool = True) -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    setup = Setup(path)
    stop = threading.Event()
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    try:
        with SetupServer(setup) as server:
            print(f"工位接入设置：{server.url}", flush=True)
            print("保持此窗口运行；Ctrl+C 停止本窗口启动的工位和设置页。", flush=True)
            if open_browser:
                webbrowser.open(server.url)
            while not stop.is_set():
                server.handle_request()
    finally:
        setup.close()
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="工位首次接入设置")
    parser.add_argument("--config", required=True, type=Path)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    return run(args.config, not args.no_browser)


if __name__ == "__main__":
    raise SystemExit(main())
