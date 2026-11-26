"""Short-lived, one-use enrollment capabilities; normal RPC authentication is unchanged."""

import hashlib
import re
import secrets
import threading
import time

import grpc
from fastapi import APIRouter, Request, Response
from ivistek_contracts.v1 import pairing_pb2 as pb
from ivistek_contracts.v1.pairing_pb2_grpc import StationPairingServicer
from ivistek_runtime.config import Node

from ..projects.models import BusinessError


class Pairing(StationPairingServicer):
    def __init__(self, node: Node) -> None:
        self.node = node
        self.token = node.endpoint.token()
        self.lock = threading.Lock()
        self.digest = b""
        self.expires = 0.0
        self.attempts = 0

    def issue(self) -> dict[str, object]:
        code = secrets.token_urlsafe(24)
        with self.lock:
            self.digest = hashlib.sha256(code.encode()).digest()
            self.expires = time.monotonic() + 300
            self.attempts = 0
        return {"code": code, "expires_in": 300}

    def Exchange(
        self, request: pb.PairingRequest, context: grpc.ServicerContext
    ) -> pb.PairingReply:
        if not re.fullmatch(r"[a-zA-Z0-9_.-]{1,80}", request.station_id):
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, "invalid station identity")
        if request.platform_id != self.node.service_id:
            context.abort(grpc.StatusCode.FAILED_PRECONDITION, "platform identity mismatch")
        if self.node.endpoint.tls:
            identities = context.auth_context().get("x509_common_name", ())
            if (
                request.station_id not in self.node.allowed_peers
                or request.station_id.encode() not in identities
            ):
                context.abort(grpc.StatusCode.PERMISSION_DENIED, "station certificate rejected")
        elif not context.peer().startswith(("ipv4:127.0.0.1:", "ipv6:[::1]:")):
            context.abort(grpc.StatusCode.PERMISSION_DENIED, "local connection required")
        with self.lock:
            self.attempts += 1
            accepted = (
                len(request.code) == 32
                and self.attempts <= 10
                and time.monotonic() < self.expires
                and secrets.compare_digest(
                    hashlib.sha256(request.code.encode()).digest(), self.digest
                )
            )
            if not accepted:
                context.abort(grpc.StatusCode.UNAUTHENTICATED, "pairing code expired or invalid")
            self.digest = b""
            self.expires = 0
        return pb.PairingReply(platform_id=self.node.service_id, credential=self.token)


def pairing_routes(pairing: Pairing) -> APIRouter:
    router = APIRouter(prefix="/api/stations/connection")

    @router.post("/pairing")
    def issue(request: Request, response: Response) -> dict[str, object]:
        # This platform currently serves only a local browser. Reject browser CSRF
        # and DNS rebinding; do not expose a credential-minting unauthenticated GET.
        if (
            request.url.hostname not in {"127.0.0.1", "localhost", "::1"}
            or request.headers.get("sec-fetch-site") == "cross-site"
            or request.headers.get("content-type") != "application/json"
        ):
            raise BusinessError(403, "请从平台页面生成配对码。")
        origin = request.headers.get("origin")
        if origin and origin != str(request.base_url).rstrip("/"):
            raise BusinessError(403, "请从平台页面生成配对码。")
        response.headers["Cache-Control"] = "no-store"
        return pairing.issue()

    return router
