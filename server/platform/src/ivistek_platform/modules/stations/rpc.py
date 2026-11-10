"""Authenticated station gateway. TLS identities are bound to station identifiers."""

import json
import logging
import sqlite3
import threading
from collections.abc import Iterator

import grpc
from ivistek_contracts.v1 import station_pb2 as pb
from ivistek_contracts.v1.station_pb2_grpc import StationGatewayServicer
from ivistek_runtime.config import Node
from ivistek_runtime.rpc import authenticate

from ..projects.models import BusinessError
from .service import Stations


class Gateway(StationGatewayServicer):
    def __init__(self, service: Stations, node: Node) -> None:
        self.service, self.node, self.token = service, node, node.endpoint.token()
        self.video_slots = threading.BoundedSemaphore(8)

    def auth(self, identity: pb.StationIdentity, context: grpc.ServicerContext) -> None:
        authenticate(
            context, self.token, tuple(self.node.allowed_peers) if self.node.endpoint.tls else ()
        )
        if (
            self.node.endpoint.tls
            and identity.station_id.encode()
            not in context.auth_context().get("x509_common_name", ())
        ):
            context.abort(grpc.StatusCode.PERMISSION_DENIED, "工位编号与证书身份不一致")

    @staticmethod
    def abort(error: BusinessError, context: grpc.ServicerContext) -> None:
        code = {
            403: grpc.StatusCode.PERMISSION_DENIED,
            404: grpc.StatusCode.NOT_FOUND,
            409: grpc.StatusCode.FAILED_PRECONDITION,
            422: grpc.StatusCode.INVALID_ARGUMENT,
            429: grpc.StatusCode.RESOURCE_EXHAUSTED,
        }.get(error.status, grpc.StatusCode.INTERNAL)
        context.abort(code, error.message)

    def Heartbeat(
        self, request: pb.StationHeartbeat, context: grpc.ServicerContext
    ) -> pb.StationAssignment:
        self.auth(request.identity, context)
        try:
            return self.service.heartbeat(request)
        except BusinessError as error:
            self.abort(error, context)
        except sqlite3.Error:
            logging.getLogger(__name__).exception("Station heartbeat storage failed")
            context.abort(grpc.StatusCode.UNAVAILABLE, "工位注册存储暂不可用")
        raise RuntimeError("unreachable")

    def PublishFrame(
        self, request: pb.StationFrame, context: grpc.ServicerContext
    ) -> pb.StationFrameAck:
        self.auth(request.identity, context)
        try:
            return pb.StationFrameAck(accepted=self.service.frame(request))
        except BusinessError as error:
            self.abort(error, context)
        except sqlite3.Error:
            context.abort(grpc.StatusCode.UNAVAILABLE, "工位状态暂不可用")
        raise RuntimeError("unreachable")

    def FieldCommand(
        self, request: pb.FieldCommandRequest, context: grpc.ServicerContext
    ) -> pb.FieldReply:
        self.auth(request.identity, context)
        try:
            if self.service.field is None:
                raise BusinessError(503, "现场指令服务未运行")
            payload = self.service.field.command(request)
        except BusinessError as error:
            # Domain rejection is a structured response; transport/authentication failures stay RPC errors.
            payload = {
                "version": 1,
                "type": "error",
                "code": error.status,
                "message": error.message,
            }
        except sqlite3.Error:
            context.abort(grpc.StatusCode.UNAVAILABLE, "现场指令存储暂不可用")
        return pb.FieldReply(payload_json=json.dumps(payload, ensure_ascii=False, allow_nan=False))

    def PublishVideo(
        self, requests: Iterator[pb.VideoFragment], context: grpc.ServicerContext
    ) -> pb.StationFrameAck:
        authenticate(
            context, self.token, tuple(self.node.allowed_peers) if self.node.endpoint.tls else ()
        )
        if not self.video_slots.acquire(blocking=False):
            context.abort(grpc.StatusCode.RESOURCE_EXHAUSTED, "视频上传连接已达上限")
        owner: tuple[str, str, str] | None = None
        try:
            for request in requests:
                self.auth(request.identity, context)
                current = (request.identity.station_id, request.identity.boot_id, request.source_id)
                if owner is not None and owner != current:
                    context.abort(grpc.StatusCode.INVALID_ARGUMENT, "视频连接不可切换工位或视频源")
                owner = current
                try:
                    if not self.service.video_fragment(request):
                        return pb.StationFrameAck(accepted=False)
                except BusinessError as error:
                    self.abort(error, context)
                except sqlite3.Error:
                    context.abort(grpc.StatusCode.UNAVAILABLE, "工位状态暂不可用")
            return pb.StationFrameAck(accepted=True)
        finally:
            self.video_slots.release()
