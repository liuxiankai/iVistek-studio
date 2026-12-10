import hashlib
import json
import sqlite3
import threading
import time
from collections import defaultdict
from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass, field
from uuid import UUID

import grpc
from ivistek_contracts.v1 import inspection_pb2 as pb
from ivistek_contracts.v1 import inspection_pb2_grpc as rpc
from ivistek_runtime.config import Endpoint, Node
from ivistek_runtime.rpc import authenticate, credentials

from .cameras import Cameras


@dataclass
class Active:
    cycle: pb.Cycle
    binding: pb.AppBinding
    stop: threading.Event = field(default_factory=threading.Event)
    error: str = ""
    thread: threading.Thread | None = None


class Control(rpc.InspectionControlServicer):
    def __init__(
        self,
        device: str,
        node: Node,
        endpoint: Endpoint,
        link: rpc.DeviceLinkStub,
        cameras: Cameras,
    ) -> None:
        self.device, self.node, self.endpoint, self.link = device, node, endpoint, link
        self.cameras = cameras
        self.path = node.data_dir / "requests.sqlite3"
        self.bindings: dict[str, pb.AppBinding] = {}
        self.active: dict[str, Active] = {}
        self.lock = threading.RLock()
        self.app_locks: defaultdict[str, threading.RLock] = defaultdict(threading.RLock)
        with self.db() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS requests(app TEXT,id TEXT,version INTEGER,mode TEXT,input_hash TEXT,
                image BLOB,result TEXT,created REAL,PRIMARY KEY(app,id))""")

    @contextmanager
    def db(self) -> Iterator[sqlite3.Connection]:
        with closing(sqlite3.connect(self.path, timeout=10)) as conn, conn:
            conn.row_factory = sqlite3.Row
            yield conn

    def apply(self, plan: pb.DevicePlan) -> None:
        self.cameras.configure({c.id: c.source for c in plan.cameras})
        with self.lock:
            self.bindings = {a.id: a for a in plan.applications}

    def receive(
        self, request: pb.Cycle, context: grpc.ServicerContext, action: str, image: bytes = b""
    ) -> pb.InspectionReply:
        authenticate(context, self.node.endpoint.token(), tuple(self.node.allowed_peers))
        try:
            app, identifier = UUID(request.application_id).hex, UUID(request.request_id).hex
            with self.lock:
                binding = self.bindings.get(app)
                if binding is None:
                    raise ValueError("设备尚未接收此应用")
                gate = self.app_locks[app]
            remaining = context.time_remaining()
            if not gate.acquire(timeout=min(65, remaining if remaining is not None else 65)):
                context.abort(grpc.StatusCode.DEADLINE_EXCEEDED, "等待应用执行超时")
            try:
                if not context.is_active():
                    context.abort(grpc.StatusCode.CANCELLED, "上位机已取消请求")
                return self.run(binding, identifier, action, image)
            finally:
                gate.release()
        except ValueError as error:
            context.abort(grpc.StatusCode.FAILED_PRECONDITION, str(error))
        except grpc.RpcError as error:
            context.abort(error.code(), error.details() or "平台未完成检测请求")

    def run(
        self, binding: pb.AppBinding, identifier: str, action: str, image: bytes
    ) -> pb.InspectionReply:
        app = binding.id
        mode = "single" if action == "inspect" else "continuous"
        if len(image) > 1900 * 1024:
            raise ValueError("图片超过单帧传输上限")
        fingerprint = hashlib.sha256(image).hexdigest() if image else "camera"
        with self.db() as db:
            db.execute(
                "DELETE FROM requests WHERE created<? AND (result<>'' OR mode='single')",
                (time.time() - 86400,),
            )
        with self.db() as db:
            row = db.execute(
                "SELECT * FROM requests WHERE app=? AND id=?", (app, identifier)
            ).fetchone()
            if (row["mode"] if row else binding.mode) != mode:
                raise ValueError("触发方式与应用检测模式不匹配")
            if row and action == "inspect" and fingerprint != row["input_hash"]:
                raise ValueError("同一请求标识不能更换输入图片")
            if row and row["result"]:
                return pb.InspectionReply(result_json=row["result"])
            if not row:
                if action == "finish":
                    raise ValueError("未找到本次开始请求")
                if (
                    action == "start"
                    and db.execute(
                        "SELECT 1 FROM requests WHERE app=? AND mode='continuous' AND result=''",
                        (app,),
                    ).fetchone()
                ):
                    raise ValueError("该应用还有一件工件未结束")
                if action == "inspect" and not image:
                    _, image = self.cameras.read(binding.camera_id)
                db.execute(
                    "INSERT INTO requests VALUES(?,?,?,?,?,?,'',?)",
                    (app, identifier, binding.version, mode, fingerprint, image, time.time()),
                )
            else:
                image = row["image"] or b""
        cycle = pb.Cycle(
            application_id=app,
            device_id=self.device,
            request_id=identifier,
            version=row["version"] if row else binding.version,
        )
        metadata = credentials(self.endpoint)
        with self.lock:
            active = self.active.get(app)
        if action == "start":
            reply = self.link.Open(cycle, timeout=12, metadata=metadata)
            if json.loads(reply.result_json)["state"] != "open":
                self.complete(cycle, reply)
            elif not active and row:
                # A process restart or a lost Open acknowledgement interrupted acquisition.
                cycle.error = "设备重启或开始请求中断，本件需要重新检测"
                reply = self.link.Finish(cycle, timeout=10, metadata=metadata)
                self.complete(cycle, reply)
            elif not active:
                active = Active(cycle, binding)
                active.thread = threading.Thread(target=self.capture, args=(active,), daemon=True)
                with self.lock:
                    self.active[app] = active
                active.thread.start()
            return reply
        if action == "inspect":
            reply = self.link.Frame(
                pb.InspectionFrame(cycle=cycle, sequence=1, image=image),
                timeout=65,
                metadata=metadata,
            )
        else:
            if active and active.cycle.request_id == identifier:
                active.stop.set()
                if active.thread:
                    active.thread.join(70)
                    if active.thread.is_alive():
                        raise ValueError("仍在结束上一帧处理，请重试结束请求")
                cycle.error = active.error
            else:
                cycle.error = "设备采集中断，本件需要重新检测"
                self.link.Open(cycle, timeout=12, metadata=metadata)
            reply = self.link.Finish(cycle, timeout=12, metadata=metadata)
            with self.lock:
                self.active.pop(app, None)
        self.complete(cycle, reply)
        return reply

    def complete(self, cycle: pb.Cycle, reply: pb.InspectionReply) -> None:
        with self.db() as db:
            db.execute(
                "UPDATE requests SET image=NULL,result=? WHERE app=? AND id=?",
                (reply.result_json, cycle.application_id, cycle.request_id),
            )

    def capture(self, active: Active) -> None:
        stamp, sequence = 0.0, 0
        try:
            while not active.stop.is_set():
                started = time.monotonic()
                stamp, frame = self.cameras.read(active.binding.camera_id, stamp)
                if active.stop.is_set():
                    break
                sequence += 1
                self.link.Frame(
                    pb.InspectionFrame(cycle=active.cycle, sequence=sequence, image=frame),
                    timeout=60,
                    metadata=credentials(self.endpoint),
                )
                active.stop.wait(
                    max(0, 1 / active.binding.sample_fps - (time.monotonic() - started))
                )
        except (grpc.RpcError, ValueError):
            active.error = "采集或推理中断，本件需要重新检测"

    def close(self) -> None:
        with self.lock:
            active = list(self.active.values())
        for item in active:
            item.stop.set()
        self.cameras.configure({})
        for item in active:
            if item.thread:
                item.thread.join(65)

    def Start(self, request: pb.Cycle, context: grpc.ServicerContext) -> pb.InspectionReply:
        return self.receive(request, context, "start")

    def Finish(self, request: pb.Cycle, context: grpc.ServicerContext) -> pb.InspectionReply:
        return self.receive(request, context, "finish")

    def Inspect(
        self, request: pb.InspectionFrame, context: grpc.ServicerContext
    ) -> pb.InspectionReply:
        return self.receive(request.cycle, context, "inspect", request.image)
