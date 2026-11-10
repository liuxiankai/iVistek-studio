"""Independent deadline-bound RPC senders; network stalls never block capture/control."""

import threading
import time
from collections.abc import Iterator

import grpc
from ivistek_contracts.v1 import station_pb2 as pb
from ivistek_contracts.v1.station_pb2_grpc import StationGatewayStub
from ivistek_runtime.config import Endpoint
from ivistek_runtime.rpc import connect, credentials

from .capture import Capture


class Delivery:
    def __init__(
        self,
        endpoint: Endpoint,
        identity: pb.StationIdentity,
        revision: int,
        capture: Capture,
        session_id: str | None,
    ) -> None:
        self.endpoint, self.identity, self.revision = endpoint, identity, revision
        self.capture, self.session_id = capture, session_id
        self.stop = threading.Event()
        self.channel: grpc.Channel | None = None
        self.lock = threading.Lock()
        self.thread = threading.Thread(
            target=self.run,
            name="station-video" if session_id is None else "station-frames",
            daemon=True,
        )
        self.thread.start()

    def close(self) -> None:
        self.stop.set()
        with self.lock:
            if self.channel:
                self.channel.close()
        self.thread.join(4)

    def fragments(self) -> Iterator[pb.VideoFragment]:
        epoch, sequence = "", -1
        deadline = time.monotonic() + 45
        while (
            not self.stop.is_set()
            and not self.capture.closed.is_set()
            and time.monotonic() < deadline
        ):
            for packet in self.capture.video.read(epoch, sequence):
                if self.stop.is_set():
                    return
                epoch, sequence = packet.epoch, packet.sequence
                yield pb.VideoFragment(
                    identity=self.identity,
                    revision=self.revision,
                    source_id=self.capture.source.id,
                    epoch=epoch,
                    sequence=sequence,
                    init=packet.init,
                    keyframe=packet.keyframe,
                    data=packet.data,
                )

    def run(self) -> None:
        try:
            with connect(self.endpoint) as channel:
                with self.lock:
                    if self.stop.is_set():
                        return
                    self.channel = channel
                stub = StationGatewayStub(channel)
                metadata = credentials(self.endpoint)
                previous: tuple[float, int] | None = None
                while not self.stop.is_set() and not self.capture.closed.is_set():
                    try:
                        if self.session_id is None:
                            reply = stub.PublishVideo(
                                self.fragments(), timeout=50, metadata=metadata
                            )
                            if not reply.accepted:
                                self.stop.wait(0.5)
                        else:
                            packet = self.capture.packet(self.session_id)
                            if packet:
                                status, data = packet
                                marker = (status["updated"], status["sequence"])
                                if marker != previous:
                                    previous = marker
                                    stub.PublishFrame(
                                        pb.StationFrame(
                                            identity=self.identity,
                                            revision=self.revision,
                                            source_id=self.capture.source.id,
                                            session_id=self.session_id,
                                            sequence=time.monotonic_ns() // 1000,
                                            jpeg=data,
                                            capture_time_ms=status["updated"] * 1000,
                                        ),
                                        timeout=1,
                                        metadata=metadata,
                                    )
                            with self.capture.changed:
                                current = self.capture.frames.get(self.session_id)
                                if (
                                    current is None
                                    or (current[0]["updated"], current[0]["sequence"]) == previous
                                ):
                                    self.capture.changed.wait(0.1)
                    except grpc.RpcError:
                        self.stop.wait(0.5)
        finally:
            with self.lock:
                self.channel = None
