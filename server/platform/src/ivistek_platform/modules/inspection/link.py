import hmac
import json
import threading
import time
from dataclasses import dataclass, field
from uuid import UUID

import grpc
from ivistek_contracts.v1 import inspection_pb2 as pb
from ivistek_contracts.v1 import inspection_pb2_grpc as rpc
from ivistek_runtime.config import Node

from ..accounts.service import digest
from ..projects.models import BusinessError, new_id
from .catalog import AppDraft, Catalog, Setup
from .execution import MAX_FRAME, Sessions

CODES = {
    404: grpc.StatusCode.NOT_FOUND,
    409: grpc.StatusCode.FAILED_PRECONDITION,
    413: grpc.StatusCode.RESOURCE_EXHAUSTED,
    422: grpc.StatusCode.INVALID_ARGUMENT,
    429: grpc.StatusCode.RESOURCE_EXHAUSTED,
    503: grpc.StatusCode.UNAVAILABLE,
    408: grpc.StatusCode.DEADLINE_EXCEEDED,
}


@dataclass
class Sample:
    camera: str
    identifier: str = field(default_factory=new_id)
    done: threading.Event = field(default_factory=threading.Event)
    data: bytes = b""
    error: str = ""


class DeviceLink(rpc.DeviceLinkServicer):
    def __init__(self, catalog: Catalog, sessions: Sessions, node: Node) -> None:
        self.catalog, self.sessions, self.node = catalog, sessions, node
        self.samples: dict[str, Sample] = {}
        self.lock = threading.Lock()

    def auth(self, identifier: str, context: grpc.ServicerContext) -> None:
        if self.node.endpoint.tls and not set(
            context.auth_context().get("x509_common_name", ())
        ).intersection(p.encode() for p in self.node.allowed_peers):
            context.abort(grpc.StatusCode.PERMISSION_DENIED, "设备证书不受信任")
        values = [v for k, v in context.invocation_metadata() if k == "authorization"]
        if (
            len(values) != 1
            or not isinstance(values[0], str)
            or not values[0].startswith("Bearer ")
        ):
            context.abort(grpc.StatusCode.UNAUTHENTICATED, "设备凭据无效")
        with self.catalog.db.connect() as conn:
            row = conn.execute(
                "SELECT credential FROM inspection_devices WHERE id=?", (identifier,)
            ).fetchone()
        if not row or not hmac.compare_digest(row[0], digest(str(values[0])[7:])):
            context.abort(grpc.StatusCode.UNAUTHENTICATED, "设备凭据无效")

    def Sync(self, request: pb.DeviceReport, context: grpc.ServicerContext) -> pb.DevicePlan:
        device = request.device_id
        self.auth(device, context)
        if (
            not 0 <= request.cpu_percent <= 100
            or request.memory_used > request.memory_total
            or len(request.gpus) > 32
            or any(gpu.utilization > 100 for gpu in request.gpus)
            or len(request.applied) > 1000
        ):
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, "设备资源数据无效")
        report = {
            "cpu_percent": round(request.cpu_percent, 1),
            "memory_used": request.memory_used,
            "memory_total": request.memory_total,
            "gpus": [
                {
                    "name": g.name[:120],
                    "utilization": g.utilization if g.HasField("utilization") else None,
                    "used_mib": g.used_mib if g.HasField("used_mib") else None,
                    "total_mib": g.total_mib if g.HasField("total_mib") else None,
                }
                for g in request.gpus
            ],
            "applied": dict(request.applied),
        }
        plan = pb.DevicePlan()
        with self.catalog.db.connect(write=True) as conn:
            conn.execute(
                "UPDATE inspection_devices SET seen=?,report=? WHERE id=?",
                (time.time(), json.dumps(report), device),
            )
            for r in conn.execute(
                "SELECT id,source FROM inspection_cameras WHERE device_id=?", (device,)
            ):
                plan.cameras.add(id=r["id"], source=r["source"])
            for r in conn.execute(
                """SELECT a.id,a.published,r.body FROM inspection_apps a JOIN inspection_releases r
                    ON r.app_id=a.id AND r.version=a.published WHERE a.device_id=?""",
                (device,),
            ):
                draft = AppDraft.model_validate_json(r["body"])
                plan.applications.add(
                    id=r["id"],
                    version=r["published"],
                    camera_id=draft.camera_id,
                    mode=draft.definition.mode,
                    sample_fps=draft.sample_fps,
                )
        with self.lock:
            if sample := self.samples.get(device):
                plan.snapshot_id, plan.snapshot_camera = sample.identifier, sample.camera
        return plan

    def capture(self, workspace: str, device: str, camera: str) -> bytes:
        with self.catalog.db.connect() as conn:
            d = self.catalog.device(conn, workspace, device)
            if time.time() - d["seen"] >= 20:
                raise BusinessError(409, "设备离线，无法读取实拍图")
            if not conn.execute(
                "SELECT 1 FROM inspection_cameras WHERE id=? AND device_id=?", (camera, device)
            ).fetchone():
                raise BusinessError(404, "摄像头不存在")
        sample = Sample(camera)
        with self.lock:
            if device in self.samples:
                raise BusinessError(409, "正在读取该设备的实拍图")
            self.samples[device] = sample
        try:
            if not sample.done.wait(15):
                raise BusinessError(408, "摄像头取图超时，请检查设备和相机")
            if sample.error or not sample.data:
                raise BusinessError(409, sample.error or "摄像头未返回画面")
            return sample.data
        finally:
            with self.lock:
                self.samples.pop(device, None)

    def Snapshot(self, request: pb.CameraSample, context: grpc.ServicerContext) -> pb.InspectionAck:
        self.auth(request.device_id, context)
        with self.lock:
            sample = self.samples.get(request.device_id)
            if sample and sample.identifier == request.snapshot_id and not sample.done.is_set():
                sample.data = request.jpeg if len(request.jpeg) <= MAX_FRAME else b""
                sample.error = request.error[:240]
                sample.done.set()
        return pb.InspectionAck()

    def execute(
        self,
        cycle: pb.Cycle,
        context: grpc.ServicerContext,
        action: str,
        frame: pb.InspectionFrame | None = None,
    ) -> pb.InspectionReply:
        self.auth(cycle.device_id, context)
        try:
            identifier = UUID(cycle.request_id).hex
            app = UUID(cycle.application_id).hex
            workspace, draft = self.sessions.release(cycle.device_id, app, cycle.version)
            if action == "open" and draft.definition.mode != "continuous":
                raise BusinessError(409, "单帧应用请使用 Inspect")
            if action == "open" or (action == "frame" and draft.definition.mode == "single"):
                setup = Setup(definition=draft.definition, regions=draft.regions)
                result = self.sessions.open(
                    workspace, cycle.device_id, app, identifier, cycle.version, setup
                )
            else:
                with self.catalog.db.connect() as conn:
                    result = self.sessions.response(self.sessions.row(conn, app, identifier))
            if result["version"] != cycle.version:
                raise BusinessError(409, "请求的应用版本与本件已固定版本不同")
            if action == "frame" and frame:
                deadline = time.monotonic() + min(60.0, context.time_remaining() or 60.0)
                result = self.sessions.frame(app, identifier, frame.sequence, frame.image, deadline)
            elif action == "finish":
                result = self.sessions.finish(app, identifier, cycle.error)
            return pb.InspectionReply(result_json=json.dumps(result, ensure_ascii=False))
        except BusinessError as error:
            context.abort(CODES.get(error.status, grpc.StatusCode.INTERNAL), error.message)
        except ValueError:
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, "请求标识无效")

    def Open(self, request: pb.Cycle, context: grpc.ServicerContext) -> pb.InspectionReply:
        return self.execute(request, context, "open")

    def Frame(
        self, request: pb.InspectionFrame, context: grpc.ServicerContext
    ) -> pb.InspectionReply:
        return self.execute(request.cycle, context, "frame", request)

    def Finish(self, request: pb.Cycle, context: grpc.ServicerContext) -> pb.InspectionReply:
        return self.execute(request, context, "finish")
