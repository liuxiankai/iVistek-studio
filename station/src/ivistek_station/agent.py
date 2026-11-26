"""Station initiated control and preview transport. No platform business imports."""

import logging
import os
import platform
import re
import secrets
import subprocess
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

import grpc
from ivistek_contracts.v1 import station_pb2 as pb
from ivistek_contracts.v1.station_pb2_grpc import StationGatewayStub
from ivistek_runtime.config import Endpoint, Node
from ivistek_runtime.rpc import connect, credentials
from ivistek_runtime.video import MAX_CAPTURE_FPS, MAX_FRAME_DIMENSION, MIN_FRAME_WIDTH

from .capture import Capture
from .capture_pipeline import Consumers, DetectionSample
from .communication import FieldBridge
from .delivery import Delivery
from .diagnostics import Commissioning


def registration_key(root: Path) -> str:
    path = root / "registration.key"
    if not path.exists():
        descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(descriptor, "w", encoding="ascii") as output:
            output.write(secrets.token_hex(32))
    value = path.read_text(encoding="ascii").strip()
    if not re.fullmatch(r"[0-9a-f]{64}", value):
        raise ValueError("工位注册身份文件损坏，请恢复备份，不要直接覆盖该文件")
    return value


def valid_assignment(value: pb.StationAssignment) -> bool:
    if (
        value.protocol_major != 1
        or len(value.sources) > 8
        or len(value.detection_captures) > 1
        or not 1 <= value.preview_lease_seconds <= 10
    ):
        return False
    ids = set()
    for source in value.sources:
        if (
            not re.fullmatch(r"[0-9a-f]{32}", source.id)
            or source.id in ids
            or not 1 <= len(source.name) <= 80
            or not 1 <= len(source.address) <= 2048
            or not 1 <= source.preview_fps <= MAX_CAPTURE_FPS
            or not MIN_FRAME_WIDTH <= source.preview_width <= MAX_FRAME_DIMENSION
            or len(source.username) > 200
            or len(source.password) > 500
        ):
            return False
        ids.add(source.id)
        if source.kind == "rtsp":
            try:
                parsed = urlsplit(source.address)
                if (
                    parsed.scheme != "rtsp"
                    or not parsed.hostname
                    or parsed.username is not None
                    or parsed.password is not None
                    or parsed.fragment
                    or (parsed.port is not None and parsed.port < 1)
                ):
                    return False
            except ValueError:
                return False
        elif source.kind in {"file", "image"}:
            if (
                not Path(source.address).is_absolute()
                or source.address.startswith(("\\\\", "//"))
                or Path(source.address).suffix.lower()
                not in (
                    {".jpg", ".jpeg", ".png", ".bmp", ".webp"}
                    if source.kind == "image"
                    else {".mp4", ".avi", ".mov", ".mkv", ".webm", ".m4v"}
                )
                or source.username
                or source.password
            ):
                return False
        else:
            return False
    if any(
        not re.fullmatch(r"[0-9a-f]{32}", job.session_id)
        or job.source_id not in ids
        or not 1 <= job.fps <= MAX_CAPTURE_FPS
        or not MIN_FRAME_WIDTH <= job.width <= MAX_FRAME_DIMENSION
        for job in value.detection_captures
    ):
        return False
    return (
        len(value.preview_sources) <= 8
        and len(set(value.preview_sources)) == len(value.preview_sources)
        and set(value.preview_sources) <= ids
        and len(value.video_sources) <= 8
        and len(set(value.video_sources)) == len(value.video_sources)
        and set(value.video_sources) <= ids
    )


class Agent:
    def __init__(self, node: Node, endpoint: Endpoint) -> None:
        self.node, self.endpoint = node, endpoint
        self.identity: pb.StationIdentity | None = None
        self.stop = threading.Event()
        self.capture_ready = threading.Event()
        self.thread: threading.Thread | None = None
        self.channel: grpc.Channel | None = None
        self.lock = threading.Lock()
        self.assignment: pb.StationAssignment | None = None
        self.applied_revision = 0
        self.config_error = ""
        self.captures: dict[str, Capture] = {}
        self.detection_captures: dict[str, Capture] = {}
        self.deliveries: dict[str, Delivery] = {}
        self.lease_until = 0.0
        self.sequence = 0
        self.connection_state = ""
        self.field: FieldBridge | None = None
        self.commissioning = Commissioning(node)

    def prepare(self) -> None:
        self.node.data_dir.mkdir(parents=True, exist_ok=True)
        (self.node.data_dir / "capture").mkdir(exist_ok=True)
        self.identity = pb.StationIdentity(
            station_id=self.node.service_id,
            registration_key=registration_key(self.node.data_dir),
            boot_id=uuid4().hex,
        )
        self.field = FieldBridge(self.node, self.endpoint, self.identity)

    def start(self) -> None:
        if self.field:
            self.field.start()
        self.thread = threading.Thread(target=self.run, name="station-control", daemon=True)
        self.thread.start()

    def close(self) -> None:
        self.stop.set()
        self.capture_ready.set()
        if self.field:
            self.field.close()
        with self.lock:
            if self.channel:
                self.channel.close()
        if self.thread:
            self.thread.join(15)
        self.commissioning.close()

    def clear(self) -> None:
        for delivery in self.deliveries.values():
            delivery.close()
        self.deliveries.clear()
        unique = {id(capture): capture for capture in self.captures.values()}
        for capture in unique.values():
            capture.close()
        self.captures.clear()
        self.detection_captures.clear()

    def statuses(self) -> list[pb.SourceStatus]:
        if not self.assignment:
            return []
        return [
            self.captures[source.id].status()
            if source.id in self.captures
            else pb.SourceStatus(
                source_id=source.id,
                state="idle" if self.assignment.enabled and source.enabled else "disabled",
            )
            for source in self.assignment.sources
        ]

    def apply(self, assignment: pb.StationAssignment) -> None:
        if not valid_assignment(assignment):
            self.clear()
            self.config_error = "config_invalid"
            self.lease_until = 0
            if self.field:
                self.field.pause()
            return
        changed = self.assignment is None or assignment.revision != self.applied_revision
        if changed:
            self.clear()
        self.assignment = assignment
        self.config_error = ""
        self.applied_revision = assignment.revision
        self.lease_until = time.monotonic() + assignment.preview_lease_seconds
        if self.field:
            self.field.apply(
                assignment.field_revision, assignment.field_config_json, self.lease_until
            )
        self.commissioning.live.apply(
            assignment.diagnostic_live_json, assignment.field_revision, assignment.field_config_json
        )
        self.commissioning.apply(
            assignment.diagnostic_task, assignment.field_revision, assignment.field_config_json
        )
        sources = {
            source.id: source
            for source in assignment.sources
            if source.enabled and assignment.enabled
        }
        snapshots = set(assignment.preview_sources) & set(sources)
        videos = set(assignment.video_sources) & set(sources)
        jobs = {
            job.source_id: job for job in assignment.detection_captures if job.source_id in sources
        }
        wanted = snapshots | videos | set(jobs)
        specs: dict[str, tuple[Capture, str | None]] = {}
        for source_id in list(self.captures):
            if source_id not in wanted:
                self.captures.pop(source_id).close()
        for source_id in wanted:
            source = sources[source_id]
            capture = self.captures.get(source_id)
            if capture is None:
                capture = Capture(self.node.data_dir / "capture", source, self.capture_ready)
                self.captures[source_id] = capture
            job = jobs.get(source_id)
            capture.configure(
                Consumers(
                    snapshot=source_id in snapshots,
                    video=source_id in videos,
                    detection=DetectionSample(
                        session_id=job.session_id, fps=job.fps, width=job.width
                    )
                    if job
                    else None,
                )
            )
            if source_id in snapshots:
                specs[f"snapshot:{source_id}"] = (capture, "")
            if source_id in videos:
                specs[f"video:{source_id}"] = (capture, None)
            if job:
                specs[f"detection:{job.session_id}"] = (capture, job.session_id)
        for key in list(self.deliveries):
            if key not in specs or self.deliveries[key].capture is not specs[key][0]:
                self.deliveries.pop(key).close()
        assert self.identity is not None
        for key, (capture, session_id) in specs.items():
            if key not in self.deliveries:
                self.deliveries[key] = Delivery(
                    self.endpoint, self.identity, assignment.revision, capture, session_id
                )
        self.detection_captures = {
            job.session_id: self.captures[source_id] for source_id, job in jobs.items()
        }

    def mark(self, state: str) -> None:
        if state != self.connection_state:
            self.connection_state = state
            # Logs intentionally exclude endpoint payloads, RTSP URLs and registration secrets.
            logging.getLogger(__name__).warning("station connection: %s", state)

    def run(self) -> None:
        assert self.identity is not None
        try:
            with connect(self.endpoint) as channel:
                with self.lock:
                    if self.stop.is_set():
                        return
                    self.channel = channel
                stub = StationGatewayStub(channel)
                metadata = credentials(self.endpoint)
                heartbeat_at = 0.0
                while not self.stop.is_set():
                    self.capture_ready.clear()
                    if time.monotonic() >= heartbeat_at:
                        field_revision, field_state, field_error = (
                            self.field.status() if self.field else (0, "disabled", "")
                        )
                        try:
                            assignment = stub.Heartbeat(
                                pb.StationHeartbeat(
                                    identity=self.identity,
                                    hostname=platform.node()[:200],
                                    os=f"{platform.system()} {platform.release()}"[:100],
                                    agent_version="0.1.0",
                                    protocol_major=1,
                                    applied_revision=self.applied_revision,
                                    sources=self.statuses(),
                                    config_error=self.config_error,
                                    detection_protocol=1,
                                    field_protocol=1,
                                    field_revision=field_revision,
                                    field_state=field_state,
                                    field_error=field_error,
                                    diagnostic_protocol=2,
                                    diagnostic_live_json=self.commissioning.live.json(),
                                    field_metrics_json=self.field.metrics_json()
                                    if self.field
                                    else "{}",
                                    diagnostic_report=self.commissioning.report(),
                                    detection_statuses=[
                                        pb.DetectionCaptureStatus(
                                            session_id=key, status=capture.status()
                                        )
                                        for key, capture in self.detection_captures.items()
                                    ],
                                ),
                                timeout=3,
                                metadata=metadata,
                            )
                            self.apply(assignment)
                            self.mark(
                                "connected" if not self.config_error else "configuration rejected"
                            )
                        except grpc.RpcError as error:
                            if self.field:
                                self.field.pause()
                            self.clear()
                            self.lease_until = 0
                            self.mark(f"unavailable ({error.code().name}); retrying")
                            if error.code() == grpc.StatusCode.FAILED_PRECONDITION:
                                self.applied_revision = 0
                                self.assignment = None
                        heartbeat_at = time.monotonic() + 2
                    if time.monotonic() > self.lease_until:
                        self.clear()
                    for capture in self.captures.values():
                        if self.stop.is_set() or time.monotonic() > self.lease_until:
                            break
                        try:
                            capture.tick()
                        except (OSError, ValueError, subprocess.SubprocessError):
                            capture.stop_process()
                            capture.latest["state"] = "retrying"
                            capture.latest["error_code"] = "worker_stopped"
                            capture.retry_at = time.monotonic() + 2
                    # Windows timed waits may round 5 ms to ~16 ms. Wake on a
                    # complete decoder packet instead of repeatedly missing frames.
                    self.capture_ready.wait(0.1)
        except Exception:
            # Fail visibly without putting credentials from native/library exceptions in logs.
            if not self.stop.is_set():
                self.mark("control loop stopped; restart station")
        finally:
            if self.field:
                self.field.close()
            self.commissioning.close()
            self.clear()
            with self.lock:
                self.channel = None
