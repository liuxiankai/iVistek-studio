"""Bounded RPC transport with token authentication and optional mutual TLS."""

import hmac
from collections.abc import Iterator
from contextlib import contextmanager

import grpc

from .config import Endpoint, Node

OPTIONS = (
    ("grpc.so_reuseport", 0),
    ("grpc.max_receive_message_length", 2 * 1024 * 1024),
    ("grpc.max_send_message_length", 2 * 1024 * 1024),
    ("grpc.enable_retries", 0),
)


def credentials(endpoint: Endpoint) -> tuple[tuple[str, str], ...]:
    return (("authorization", f"Bearer {endpoint.token()}"),)


def authenticate(context: grpc.ServicerContext, token: str, peers: tuple[str, ...]) -> None:
    supplied = [value for key, value in context.invocation_metadata() if key == "authorization"]
    if (
        len(supplied) != 1
        or not isinstance(supplied[0], str)
        or not hmac.compare_digest(supplied[0].encode(), f"Bearer {token}".encode())
    ):
        context.abort(grpc.StatusCode.UNAUTHENTICATED, "service credential required")
    if peers and not set(context.auth_context().get("x509_common_name", ())).intersection(
        p.encode() for p in peers
    ):
        context.abort(grpc.StatusCode.PERMISSION_DENIED, "service identity rejected")


@contextmanager
def connect(endpoint: Endpoint) -> Iterator[grpc.Channel]:
    endpoint.token()
    if tls := endpoint.tls:
        auth = grpc.ssl_channel_credentials(
            tls.ca.read_bytes(), tls.key.read_bytes(), tls.certificate.read_bytes()
        )
        channel = grpc.secure_channel(endpoint.address, auth, options=OPTIONS)
    else:
        channel = grpc.insecure_channel(endpoint.address, options=OPTIONS)
    try:
        yield channel
    finally:
        channel.close()


def bind(server: grpc.Server, node: Node) -> None:
    address = node.bind or node.endpoint.address
    if tls := node.endpoint.tls:
        auth = grpc.ssl_server_credentials(
            [(tls.key.read_bytes(), tls.certificate.read_bytes())],
            root_certificates=tls.ca.read_bytes(),
            require_client_auth=True,
        )
        port = server.add_secure_port(address, auth)
    else:
        port = server.add_insecure_port(address)
    if not port:
        raise RuntimeError("服务端口不可用")
