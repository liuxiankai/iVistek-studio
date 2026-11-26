"""Per-session plugin process with bounded JSON messages, cancellation and parent death cleanup."""

import json
import multiprocessing as mp
import os
import threading
import time
from collections.abc import Callable
from multiprocessing.connection import Connection, wait

from ivistek_plugin_sdk import (
    Category,
    EndContext,
    EndReport,
    Observation,
    Scene,
    SceneResult,
    manifest,
)
from pydantic import JsonValue

from .plugins import Plugins

MAX_MESSAGE = 512 * 1024


class PluginError(ValueError):
    """Only framework-owned, safe diagnostic text may cross the HTTP boundary."""


def worker(pipe: Connection) -> None:
    parent = mp.parent_process()

    def watch_parent() -> None:
        if parent:
            wait([parent.sentinel])
            os._exit(75)

    threading.Thread(target=watch_parent, daemon=True).start()
    scene: Scene | None = None
    cleanup_attempted = False
    try:
        config = json.loads(pipe.recv_bytes(MAX_MESSAGE))
        plugin = Plugins().get(config["id"], config["version"])
        if manifest(plugin).model_dump(mode="json") != config["contract"]:
            raise ValueError("Plugin contract changed")
        categories = tuple(Category.model_validate(c) for c in config["categories"])
        scene = plugin.create(config["config"], categories)
        if not all(
            callable(getattr(scene, name, None)) for name in ("evaluate", "finish", "close")
        ):
            raise ValueError("Incomplete scene lifecycle")
        pipe.send_bytes(b'{"ready":true}')
        while True:
            message = json.loads(pipe.recv_bytes(MAX_MESSAGE))
            if message["operation"] == "finish":
                context = EndContext.model_validate(message["context"])
                details = scene.finish(context)
                cleanup_attempted = True
                scene.close()
                report = EndReport(status="finished", details=details).model_dump_json().encode()
                if len(report) > MAX_MESSAGE:
                    raise ValueError("Plugin finish output too large")
                pipe.send_bytes(report)
                return
            if message["operation"] != "evaluate":
                raise ValueError("Unknown plugin operation")
            observation = Observation.model_validate(message["observation"])
            if observation.task not in plugin.tasks or (
                (observation.image_base64 is not None) != (plugin.capabilities.inputs == ("image",))
            ):
                raise ValueError("Observation does not match plugin capabilities")
            result = (
                SceneResult.model_validate(scene.evaluate(observation)).model_dump_json().encode()
            )
            if len(result) > MAX_MESSAGE:
                raise ValueError("Plugin output too large")
            pipe.send_bytes(result)
    except (EOFError, BrokenPipeError):
        pass
    except Exception:
        try:
            pipe.send_bytes(b'{"error":"plugin_failed"}')
        except (OSError, EOFError):
            pass
    finally:
        if scene is not None and not cleanup_attempted:
            try:
                scene.close()
            except Exception:
                pass
        pipe.close()


class SceneProcess:
    def __init__(
        self,
        identifier: str,
        version: str,
        config: dict[str, JsonValue],
        categories: tuple[Category, ...],
        cancelled: Callable[[], bool],
        contract: dict[str, object] | None = None,
    ) -> None:
        self.cancelled = cancelled
        self.stopped = threading.Event()
        self.closed = False
        self.broken = False
        self.final_report: EndReport | None = None
        self.lock = threading.Lock()
        self.close_lock = threading.Lock()
        description = contract or Plugins().contract(identifier)
        context = mp.get_context("spawn")
        self.pipe, child = context.Pipe()
        self.process = context.Process(target=worker, args=(child,), daemon=True)
        try:
            self.process.start()
            child.close()
            value = self.call(
                json.dumps(
                    {
                        "id": identifier,
                        "version": version,
                        "config": config,
                        "categories": [c.model_dump() for c in categories],
                        "contract": description,
                    }
                ).encode(),
                5,
            )
            if json.loads(value) != {"ready": True}:
                raise PluginError("场景插件初始化失败")
        except BaseException:
            child.close()
            self.close()
            raise

    def call(self, content: bytes, timeout: float, *, finishing: bool = False) -> bytes:
        if len(content) > MAX_MESSAGE:
            raise PluginError("插件输入超出大小限制")
        with self.lock:
            if self.stopped.is_set() and not finishing:
                raise InterruptedError("插件会话已关闭")
            errors: list[Exception] = []

            def send() -> None:
                try:
                    self.pipe.send_bytes(content)
                except Exception as error:
                    errors.append(error)

            sender = threading.Thread(target=send, daemon=True)
            sender.start()
            deadline = time.monotonic() + timeout
            try:
                while True:
                    if not finishing and (self.stopped.is_set() or self.cancelled()):
                        raise InterruptedError("插件调用已取消")
                    if time.monotonic() >= deadline:
                        raise PluginError("场景插件执行超时，会话已停止")
                    try:
                        ready = self.pipe.poll(0.05)
                        result = self.pipe.recv_bytes(MAX_MESSAGE) if ready else None
                    except (OSError, EOFError):
                        raise PluginError("场景插件连接中断，会话已停止，请重新启动检测") from None
                    if result is not None:
                        # A reply can arrive before the sending thread gets CPU time to exit.
                        # Join it before deciding the transport is stuck; never kill a healthy
                        # worker just because Thread.is_alive() is still true after a reply.
                        sender.join(max(0, deadline - time.monotonic()))
                        if sender.is_alive() or errors:
                            raise PluginError("场景插件通信未能完成，会话已停止")
                        if "error" in json.loads(result):
                            raise PluginError("场景插件执行失败，请检查插件配置")
                        return result
                    if errors or not self.process.is_alive():
                        raise PluginError("场景插件进程异常退出，会话已停止")
            except BaseException:
                self.broken = True
                if self.process.is_alive():
                    self.process.kill()
                raise
            finally:
                sender.join(2)

    def evaluate(self, observation: Observation) -> SceneResult:
        content = json.dumps(
            {"operation": "evaluate", "observation": observation.model_dump(mode="json")},
            allow_nan=False,
        ).encode()
        return SceneResult.model_validate_json(self.call(content, 2))

    def close(self, context: EndContext | None = None) -> EndReport:
        self.stopped.set()
        with self.close_lock:
            if self.closed:
                assert self.final_report is not None
                return self.final_report
            report = EndReport(
                status="unavailable", message="插件实例不可用，已清理进程；未生成收尾摘要"
            )
            try:
                # Wait for an interrupted evaluate to leave the channel before sending finish.
                with self.lock:
                    usable = (
                        self.process.pid is not None and self.process.is_alive() and not self.broken
                    )
                if usable:
                    end = context or EndContext(state="stopped", reason="setup_cancelled")
                    content = json.dumps(
                        {"operation": "finish", "context": end.model_dump()}
                    ).encode()
                    try:
                        report = EndReport.model_validate_json(
                            self.call(content, 2, finishing=True)
                        )
                    except (ValueError, OSError, EOFError):
                        report = EndReport(
                            status="failed", message="插件收尾失败或超时，已清理进程"
                        )
            finally:
                with self.lock:
                    if self.process.pid is not None:
                        # A finish reply precedes interpreter shutdown. Give normal exits
                        # a short grace period before terminating, particularly on Windows.
                        self.process.join(0.25)
                        if self.process.is_alive():
                            self.process.kill()
                        self.process.join(5)
                        # A bounded join can time out; closing a live Process raises and
                        # interrupts finalization of otherwise completed detections.
                        if self.process.is_alive():
                            self.process.kill()
                            self.process.join(5)
                        if self.process.is_alive():
                            raise PluginError("插件进程退出超时，尚未完成资源清理")
                        self.process.close()
                    self.pipe.close()
                    self.closed = True
                    self.final_report = report
            return report
