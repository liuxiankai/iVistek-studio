"""Read independent process health through RPC, including platform itself."""

from typing import Literal

import grpc
from ivistek_contracts.v1 import health_pb2 as messages
from ivistek_contracts.v1 import health_pb2_grpc as protocol
from ivistek_runtime.config import Remote, Role
from ivistek_runtime.rpc import connect, credentials
from pydantic import BaseModel


class ServiceStatus(BaseModel):
    role: Role
    service_id: str
    state: Literal["online", "offline", "unauthorized", "incompatible"]
    capabilities: list[str]


def inspect(role: Role, target: Remote) -> ServiceStatus:
    result = ServiceStatus(
        role=role, service_id=target.service_id, state="offline", capabilities=[]
    )
    try:
        with connect(target.endpoint) as channel:
            reply = protocol.HealthStub(channel).Check(
                messages.HealthRequest(protocol_major=1),
                metadata=credentials(target.endpoint),
                timeout=1,
            )
        if reply.service_id != target.service_id or reply.role != role or reply.protocol_major != 1:
            result.state = "incompatible"
        else:
            result.state = "online"
            result.capabilities = list(reply.capabilities)
    except grpc.RpcError as error:
        if error.code() in (grpc.StatusCode.UNAUTHENTICATED, grpc.StatusCode.PERMISSION_DENIED):
            result.state = "unauthorized"
        elif error.code() == grpc.StatusCode.FAILED_PRECONDITION:
            result.state = "incompatible"
    except (ValueError, OSError):
        result.state = "unauthorized"
    return result
