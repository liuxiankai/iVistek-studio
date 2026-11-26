"""Bounded live sessions. One latest input/result per session, no unbounded frame queue."""

import base64
import hashlib
import io
import json
import logging
import math
import sqlite3
import threading
import time
import traceback
from dataclasses import dataclass

import grpc
from ivistek_contracts.v1 import inference_pb2 as inference
from ivistek_contracts.v1 import station_pb2 as pb
from ivistek_plugin_sdk import (
    Category,
    EndContext,
    EndReport,
    ObjectDetection,
    Observation,
    SceneResult,
)
from ivistek_plugin_sdk.image import ImageInspectionDetails
from PIL import Image

from ..projects.models import BusinessError, now
from ..training.service import TrainingService
from ..validation.client import InferenceClient
from .judgment import final_result, judgment
from .models import ACTIVE
from .repository import Repository
from .scene_process import PluginError, SceneProcess


@dataclass(frozen=True)
class InputFrame:
    jpeg: bytes
    sequence: int
    received: float


@dataclass(frozen=True)
class OutputFrame:
    frame: InputFrame
    data: dict[str, object]


class Detections:
    def __init__(
        self, repository: Repository, training: TrainingService, client: InferenceClient
    ) -> None:
        self.repository, self.training, self.client = repository, training, client
        self.stop = threading.Event()
        self.frame_ready = threading.Event()
        self.lock = threading.Lock()
        self.finalization_lock = threading.Lock()
        self.inputs: dict[str, InputFrame] = {}
        self.outputs: dict[str, OutputFrame] = {}
        self.scenes: dict[str, SceneProcess] = {}
        self.preparing: set[str] = set()
        self.consumed: dict[str, int] = {}
        self.started: dict[str, float] = {}
        self.threads: list[threading.Thread] = []
        self.last_record_cleanup = 0.0

    def recover(self) -> None:
        # Live equipment sessions never resume automatically after a platform restart.
        with self.repository.db.connect(write=True) as connection:
            connection.execute(
                "UPDATE detection_sessions SET state='failed',end_reason='restart',end_candidate_json='{}',error='平台已重启，请确认现场状态后重新启动检测',updated_at=? WHERE state IN ('loading','waiting','running')",
                (now(),),
            )
            connection.execute(
                "UPDATE detection_sessions SET plugin_end_json=? WHERE state NOT IN ('loading','waiting','running') AND plugin_end_json='{}'",
                (
                    EndReport(
                        status="unavailable", message="无可恢复的插件实例，未重新执行历史收尾"
                    ).model_dump_json(),
                ),
            )

    def start(self) -> None:
        self.recover()
        for name, target in (("live-detection", self.run), ("detection-watchdog", self.monitor)):
            thread = threading.Thread(target=target, name=name, daemon=True)
            self.threads.append(thread)
            thread.start()

    def close(self) -> None:
        self.stop.set()
        self.frame_ready.set()
        self.client.close()
        for thread in self.threads:
            thread.join(15)
        try:
            for row in self.repository.active():
                self.repository.finish(row["id"], "stopped", "平台已停止", reason="shutdown")
            self.finalize_inactive()
        finally:
            with self.lock:
                remaining = list(self.scenes.values())
                self.inputs.clear()
                self.outputs.clear()
                self.scenes.clear()
                self.consumed.clear()
                self.started.clear()
            for scene in remaining:
                scene.close(EndContext(state="stopped", reason="shutdown"))

    @staticmethod
    def station_valid(row: sqlite3.Row, station: sqlite3.Row) -> bool:
        return Repository.station_valid(row, station)

    def assignments(
        self, connection: sqlite3.Connection, station: sqlite3.Row
    ) -> list[pb.DetectionCapture]:
        if self.stop.is_set():
            return []
        rows = connection.execute(
            "SELECT * FROM detection_sessions WHERE station_id=? AND state IN ('waiting','running')",
            (station["id"],),
        )
        result = []
        for row in rows:
            if self.station_valid(row, station) and time.time() < row["expires_at"]:
                config = json.loads(row["context_json"])
                result.append(
                    pb.DetectionCapture(
                        session_id=row["id"],
                        source_id=row["source_id"],
                        fps=config["capture_fps"],
                        width=config["capture_width"],
                    )
                )
        return result

    def accept(self, request: pb.StationFrame) -> bool:
        # Gateway has already authenticated the sender and validated bounded JPEG content.
        if self.stop.is_set():
            return False
        with self.repository.db.connect() as connection:
            row = connection.execute(
                "SELECT * FROM detection_sessions WHERE id=?", (request.session_id,)
            ).fetchone()
            if (
                not row
                or row["state"] not in ("waiting", "running")
                or time.time() >= row["expires_at"]
            ):
                return False
            if (
                request.identity.station_id,
                request.source_id,
                request.revision,
                request.identity.boot_id,
            ) != (row["station_id"], row["source_id"], row["station_revision"], row["boot_id"]):
                return False
            with self.lock:
                previous = self.inputs.get(row["id"])
                if previous and previous.sequence >= request.sequence:
                    return False
                self.inputs[row["id"]] = InputFrame(
                    request.jpeg, request.sequence, time.monotonic()
                )
                self.frame_ready.set()
                return True

    def latest(self, identifier: str, *, include_image: bool = True) -> dict[str, object] | None:
        if self.stop.is_set():
            return None
        with self.repository.db.connect() as connection:
            row = self.repository.require_session(connection, identifier)
            station = connection.execute(
                "SELECT * FROM stations WHERE id=?", (row["station_id"],)
            ).fetchone()
            if (
                row["state"] not in ACTIVE
                or time.time() >= row["expires_at"]
                or not self.station_valid(row, station)
            ):
                return None
            with self.lock:
                output = self.outputs.get(identifier)
                if not output or time.monotonic() - output.frame.received > 8:
                    return None
                return (
                    output.data
                    | {
                        "image_remaining_ms": max(
                            0, int((8 - (time.monotonic() - output.frame.received)) * 1000)
                        ),
                    }
                    | (
                        {"jpeg_base64": base64.b64encode(output.frame.jpeg).decode("ascii")}
                        if include_image
                        else {}
                    )
                )

    def cancelled(self, identifier: str) -> bool:
        return self.stop.is_set() or self.repository.cancelled(identifier)

    def monitor_once(self) -> None:
        self.finalize_inactive()
        if time.monotonic() - self.last_record_cleanup >= 60:
            self.repository.records.prune()
            self.last_record_cleanup = time.monotonic()
        rows = self.repository.active()
        active = {row["id"] for row in rows}
        with self.lock:
            for cache in (self.inputs, self.outputs, self.consumed, self.started):
                for key in list(cache):
                    if key not in active:
                        del cache[key]
        for row in rows:
            identifier = row["id"]
            with self.repository.db.connect() as connection:
                station = connection.execute(
                    "SELECT * FROM stations WHERE id=?", (row["station_id"],)
                ).fetchone()
            if time.time() >= row["expires_at"]:
                self.repository.finish(
                    identifier, "stopped", "已达到本次检测时长", reason="timeout"
                )
            elif not self.station_valid(row, station):
                self.repository.finish(
                    identifier, "failed", "工位离线、重启或配置已变化，请确认后重新启动"
                )
            elif row["state"] != "loading":
                statuses = json.loads(station["detection_status_json"])
                status = next((item for item in statuses if item["session_id"] == identifier), None)
                if status and status["state"] in {"error", "ended"}:
                    self.repository.finish(
                        identifier,
                        "stopped" if status["state"] == "ended" else "failed",
                        status["error"] or "视频播放结束",
                        reason="source_ended" if status["state"] == "ended" else "failed",
                    )
                    continue
                with self.lock:
                    frame = self.inputs.get(identifier)
                    since = (
                        frame.received if frame else self.started.get(identifier, time.monotonic())
                    )
                if time.monotonic() - since > 25:
                    self.repository.finish(
                        identifier, "failed", "超过 25 秒未收到有效检测画面，请检查视频源"
                    )

    def finalize_scene(self, identifier: str, scene: SceneProcess) -> None:
        try:
            row = self.repository.get_session(identifier)
            context = EndContext.model_validate(
                {"state": row["state"], "reason": row["end_reason"] or row["state"]}
            )
            report = scene.close(context)
        finally:
            scene.close()
        self.repository.record_plugin_end(identifier, report)

    def finalize_inactive(self) -> None:
        with self.finalization_lock:
            self._finalize_inactive()

    def _finalize_inactive(self) -> None:
        with self.repository.db.connect() as connection:
            rows = connection.execute(
                "SELECT id FROM detection_sessions WHERE state NOT IN ('loading','waiting','running') AND plugin_end_json='{}'"
            ).fetchall()
        for row in rows:
            identifier = row["id"]
            with self.lock:
                if identifier in self.preparing:
                    continue
                scene = self.scenes.pop(identifier, None)
            if scene is not None:
                self.finalize_scene(identifier, scene)
            else:
                self.repository.record_plugin_end(
                    identifier, EndReport(status="not_created", message="本次检测未创建插件实例")
                )

    def monitor(self) -> None:
        while not self.stop.wait(0.25):
            try:
                self.monitor_once()
            except Exception:
                logging.getLogger(__name__).exception("Detection watchdog failed")
                self.fail_closed()
                return

    def fail_closed(self) -> None:
        self.stop.set()
        try:
            for row in self.repository.active():
                self.repository.finish(
                    row["id"], "failed", "检测调度已中断，请重启平台后重新启动检测"
                )
        except sqlite3.Error:
            logging.getLogger(__name__).error("Could not persist interrupted detection sessions")
        with self.lock:
            scenes = list(self.scenes.values())
        for scene in scenes:
            scene.close()

    def check_model_file(self, model_id: str, size: int) -> None:
        """Cheap local preflight; full digest/engine checks remain in model preparation."""
        path = self.training.root / "models" / f"{model_id}.pt"
        try:
            with path.open("rb") as stream:
                if path.stat().st_size != size or not stream.read(1):
                    raise BusinessError(409, "模型文件大小不符或为空，请检查模型存储")
        except OSError:
            raise BusinessError(409, "模型文件缺失或不可读取，请检查模型存储") from None

    def prepare(self, row: sqlite3.Row) -> None:
        if self.cancelled(row["id"]):
            return
        # Drain ended plugin instances before allocating the next one, including a
        # chain of replaced starts that never reached model preparation.
        self.finalize_inactive()
        if self.cancelled(row["id"]):
            return
        with self.lock:
            self.preparing.add(row["id"])
        try:
            self.prepare_scene(row)
        finally:
            with self.lock:
                self.preparing.discard(row["id"])

    def prepare_scene(self, row: sqlite3.Row) -> None:
        identifier, config = row["id"], json.loads(row["context_json"])
        if self.cancelled(identifier):
            return
        plugin = self.repository.plugins.require_contract(config)
        if plugin.capabilities.inputs == ("detections",):
            if not self.client.info()["installed"]:
                raise BusinessError(409, "推理引擎尚未安装，请安装服务端推理依赖后重试")
            if self.cancelled(identifier):
                return
            self.client.upload(
                self.training.model_file(config["project_id"], config["model_id"]),
                config["model_sha256"],
                lambda: self.cancelled(identifier),
            )
            if self.cancelled(identifier):
                return
        scene = SceneProcess(
            plugin.id,
            plugin.version,
            config["plugin_config"],
            tuple(Category.model_validate(c) for c in config["categories"]),
            lambda: self.cancelled(identifier),
            contract=config["plugin_contract"],
        )
        registered = False
        try:
            with self.repository.db.connect(write=True) as connection:
                changed = connection.execute(
                    "UPDATE detection_sessions SET state='waiting',error='',updated_at=? WHERE id=? AND state='loading'",
                    (now(), identifier),
                ).rowcount
                if changed:
                    with self.lock:
                        self.scenes[identifier] = scene
                        self.started[identifier] = time.monotonic()
                        registered = True
        finally:
            if not registered:
                self.finalize_scene(identifier, scene)

    def evaluate(self, row: sqlite3.Row) -> bool:
        identifier, config = row["id"], json.loads(row["context_json"])
        with self.lock:
            frame = self.inputs.get(identifier)
            scene = self.scenes.get(identifier)
            started = self.started.get(identifier)
            if (
                not frame
                or not scene
                or started is None
                or frame.sequence <= self.consumed.get(identifier, 0)
                or time.monotonic() - frame.received > 3
            ):
                return False
            self.consumed[identifier] = frame.sequence
        processing_started = time.monotonic()
        image_input = config["plugin_contract"]["capabilities"]["inputs"] == ["image"]
        encoded_image: str | None = None
        if image_input:
            with Image.open(io.BytesIO(frame.jpeg)) as image:
                dimensions = image.size
                image.thumbnail((960, 960))
                stream = io.BytesIO()
                image.convert("RGB").save(stream, "JPEG", quality=80)
            encoded_image = base64.b64encode(stream.getvalue()).decode("ascii")
            if len(encoded_image) > 400000:
                raise BusinessError(422, "图像内容超过处理上限，请降低采集尺寸")
            categories = []
            detections: list[ObjectDetection] = []
            truncated = False
            elapsed_ms = model_ms = 0.0
            decode_ms = (time.monotonic() - processing_started) * 1000
        else:
            prediction = self.client.predict_bytes(
                frame.jpeg,
                inference.PredictSpec(
                    model_sha256=config["model_sha256"],
                    image_sha256=hashlib.sha256(frame.jpeg).hexdigest(),
                    image_size_bytes=len(frame.jpeg),
                    confidence=config["confidence"],
                    image_size=config["image_size"],
                    device=config["device"],
                ),
                lambda: self.cancelled(identifier),
            )
            if self.cancelled(identifier):
                return True
            # Stateful plugins must never advance on predictions already too old to publish.
            # Reserve the plugin's two-second execution bound inside the eight-second frame age.
            if time.monotonic() - frame.received > 6:
                return True
            categories = [Category.model_validate(c) for c in config["categories"]]
            with Image.open(io.BytesIO(frame.jpeg)) as image:
                dimensions = image.size
            if (
                list(prediction.names) != [c.name for c in categories]
                or (prediction.width, prediction.height) != dimensions
            ):
                raise ValueError("推理类别或画面尺寸与固定模型及输入不一致")
            if len(prediction.detections) > 1000 or any(
                not math.isfinite(value) or value < 0
                for value in (prediction.elapsed_ms, prediction.model_ms, prediction.decode_ms)
            ):
                raise ValueError("推理结果超出允许范围")
            detections = []
            for box in prediction.detections:
                if (
                    box.class_index >= len(categories)
                    or box.x + box.width > 1.000001
                    or box.y + box.height > 1.000001
                ):
                    raise ValueError("推理目标框格式无效")
                detections.append(
                    ObjectDetection(
                        category_id=categories[box.class_index].id,
                        confidence=box.confidence,
                        x=box.x,
                        y=box.y,
                        width=box.width,
                        height=box.height,
                    )
                )
            truncated = prediction.limit_reached
            elapsed_ms, model_ms, decode_ms = (
                prediction.elapsed_ms,
                prediction.model_ms,
                prediction.decode_ms,
            )
        if self.cancelled(identifier) or time.monotonic() - frame.received > 6:
            return True
        result = SceneResult.model_validate(
            scene.evaluate(
                Observation(
                    task=config["task"],
                    sequence=frame.sequence,
                    elapsed_seconds=max(0, frame.received - started),
                    detections=tuple(detections),
                    truncated=truncated,
                    image_base64=encoded_image,
                )
            )
        )
        image_details = (
            ImageInspectionDetails.model_validate(result.details) if image_input else None
        )
        if image_input:
            elapsed_ms = (time.monotonic() - processing_started) * 1000
        if set(result.counts) - {c.id for c in categories} or any(
            count < 0 or count > 1000 for count in result.counts.values()
        ):
            raise ValueError("插件返回了无效类别统计")
        if (result.terminal or result.on_end is not None) and not config["plugin_contract"][
            "capabilities"
        ]["can_complete"]:
            raise ValueError("插件未声明产生终态的能力")
        data: dict[str, object] = {
            "session_id": identifier,
            "station_id": row["station_id"],
            "source_id": row["source_id"],
            "app_revision": row["app_revision"],
            "plan_id": config.get("plan_id", ""),
            "inspection_item": config.get("inspection_item", ""),
            "station_revision": row["station_revision"],
            "sequence": frame.sequence,
            "width": dimensions[0],
            "height": dimensions[1],
            "elapsed_ms": elapsed_ms,
            "model_ms": model_ms,
            "decode_ms": decode_ms,
            "detections": [box.model_dump() for box in detections],
            "scene": result.model_dump(exclude={"on_end"}),
            "plugin_result_version": config["plugin_contract"]["result_version"],
            "evaluated_at": now(),
        }
        if image_details is not None:
            data["overlays"] = [
                overlay.model_dump(mode="json") for overlay in image_details.overlays
            ]
        data["judgment"] = judgment("completed" if result.terminal else "running", data)
        serialized = json.dumps(data, ensure_ascii=False, allow_nan=False)
        candidate = "{}"
        if result.on_end is not None:
            if config["plugin_contract"]["api_version"] < 3:
                raise ValueError("End candidates require plugin API 3")
            candidate = result.on_end.model_dump_json()
            if len(candidate.encode()) > 128 * 1024:
                raise ValueError("End candidate exceeds size bound")
            final_result(data, result.on_end, now())
        if len(serialized.encode()) > 256 * 1024:
            raise ValueError("插件输出超过大小限制")
        if self.cancelled(identifier):
            return True
        if time.monotonic() - frame.received > 8:
            raise BusinessError(409, "场景处理结果已过期，检测已中断，请重新启动")
        with self.repository.db.connect(write=True) as connection:
            station = connection.execute(
                "SELECT * FROM stations WHERE id=?", (row["station_id"],)
            ).fetchone()
            if not self.station_valid(row, station):
                return True
            changed = connection.execute(
                "UPDATE detection_sessions SET state=?,end_reason=?,error='',processed=processed+1,result_json=?,end_candidate_json=?,updated_at=? WHERE id=? AND state IN ('waiting','running') AND expires_at>?",
                (
                    "completed" if result.terminal else "running",
                    "completed" if result.terminal else "",
                    serialized,
                    candidate,
                    now(),
                    identifier,
                    time.time(),
                ),
            ).rowcount
            if changed:
                self.repository.records.capture(connection, identifier, data, frame.jpeg)
        if changed:
            with self.lock:
                self.outputs[identifier] = OutputFrame(frame, data)
        return True

    def run(self) -> None:
        while not self.stop.is_set():
            self.frame_ready.clear()
            try:
                for row in self.repository.active():
                    if self.stop.is_set():
                        break
                    identifier = row["id"]
                    try:
                        if row["state"] == "loading":
                            self.prepare(row)
                        else:
                            self.evaluate(row)
                    except InterruptedError:
                        pass
                    except grpc.RpcError as error:
                        if error.code() == grpc.StatusCode.RESOURCE_EXHAUSTED:
                            with self.repository.db.connect(write=True) as connection:
                                connection.execute(
                                    "UPDATE detection_sessions SET error='推理资源忙，等待可用资源',updated_at=? WHERE id=? AND state IN ('loading','waiting','running')",
                                    (now(), identifier),
                                )
                        elif not self.cancelled(identifier):
                            self.repository.finish(
                                identifier,
                                "failed",
                                "推理服务连接失败或超时，请检查运行状态后重新启动",
                            )
                    except PluginError as error:
                        self.repository.finish(identifier, "failed", str(error))
                    except (ValueError, BusinessError) as error:
                        # Validation errors can contain raw object input; expose a bounded safe message.
                        self.repository.finish(
                            identifier,
                            "failed",
                            error.message
                            if isinstance(error, BusinessError)
                            else "模型或插件结果校验失败，请检查模型类别、引擎和应用配置",
                        )
                    except Exception as error:
                        logging.getLogger(__name__).error(
                            "Detection session failed: %s (%s)\n%s",
                            identifier,
                            type(error).__name__,
                            "".join(traceback.format_tb(error.__traceback__)),
                        )
                        self.repository.finish(
                            identifier, "failed", "检测执行失败，请检查模型、插件和存储后重试"
                        )
            except Exception:
                logging.getLogger(__name__).exception("Detection scheduler failed")
                self.fail_closed()
            self.frame_ready.wait(0.05)
