"""Station identity, configuration, preview leases and real isolated capture processes."""

import io
import json
import os
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import grpc
import psutil
import pytest
from conftest import free_port, owner_client
from fastapi import FastAPI
from fastapi.testclient import TestClient
from ivistek_contracts.v1 import station_pb2 as pb
from ivistek_contracts.v1.station_pb2_grpc import (
    StationGatewayStub,
    add_StationGatewayServicer_to_server,
)
from ivistek_platform.app import create_app
from ivistek_platform.infrastructure.database import Database
from ivistek_platform.modules.projects.models import BusinessError
from ivistek_platform.modules.stations.models import SourceInput, StationConfigInput
from ivistek_platform.modules.stations.preview import Frame, Previews
from ivistek_platform.modules.stations.routes import station_routes
from ivistek_platform.modules.stations.rpc import Gateway
from ivistek_platform.modules.stations.service import Stations
from ivistek_runtime.config import Deployment, Endpoint, Remote
from ivistek_runtime.health import serve
from ivistek_runtime.rpc import connect, credentials
from ivistek_runtime.video import MAX_FRAME_BYTES
from PIL import Image
from pydantic import ValidationError


@pytest.fixture
def stations(tmp_path):
    db = Database(tmp_path / "platform.sqlite3")
    db.migrate()
    service = Stations(db)
    identity = pb.StationIdentity(
        station_id="station-test", registration_key="a" * 64, boot_id=uuid4().hex
    )
    service.heartbeat(pb.StationHeartbeat(identity=identity, protocol_major=1))
    return service, identity


def configuration(revision=0, **changes):
    return StationConfigInput.model_validate(
        {"name": "Test station", "request_id": uuid4(), "revision": revision, **changes}
    )


def source(**changes):
    return SourceInput.model_validate(
        {
            "id": uuid4(),
            "name": "Camera",
            "kind": "rtsp",
            "address": "rtsp://localhost:554/video",
            **changes,
        }
    )


def beat(service, identity, revision=0, **changes):
    return service.heartbeat(
        pb.StationHeartbeat(
            identity=identity, protocol_major=1, applied_revision=revision, **changes
        )
    )


def jpeg():
    buffer = io.BytesIO()
    with Image.new("RGB", (80, 60), "blue") as image:
        image.save(buffer, format="JPEG")
    return buffer.getvalue()


def test_registration_prevents_takeover_and_duplicate_process(stations):
    service, identity = stations
    forged = pb.StationIdentity(
        station_id=identity.station_id, registration_key="b" * 64, boot_id=uuid4().hex
    )
    with pytest.raises(BusinessError) as error:
        beat(service, forged)
    assert error.value.status == 403
    forged.registration_key = identity.registration_key
    with pytest.raises(BusinessError) as error:
        beat(service, forged)
    assert error.value.status == 409
    with service.db.connect(write=True) as connection:
        connection.execute("UPDATE stations SET last_seen=0")
    beat(service, forged)
    with pytest.raises(BusinessError):
        beat(service, identity)
    assert service.get(identity.station_id)["online"]
    service.start()
    assert not service.get(identity.station_id)["online"]


def test_configuration_is_atomic_idempotent_and_passwords_are_private(stations):
    service, identity = stations
    camera = source(username="operator", password=" private-camera-password ")
    assert camera.password == " private-camera-password "
    values = configuration(sources=[camera])
    first = service.configure(identity.station_id, values)
    assert service.configure(identity.station_id, values) == first
    assert first["revision"] == 1
    assert first["config_state"] == "pending"
    assert "private-camera-password" not in json.dumps(first)
    assert "registration_hash" not in first
    assert "private-camera-password" not in json.dumps(service.history(identity.station_id, 1))
    with pytest.raises(BusinessError):
        service.configure(identity.station_id, values.model_copy(update={"name": "changed"}))
    assignment = beat(service, identity)
    assert assignment.sources[0].password == camera.password
    beat(service, identity, 1)
    assert service.get(identity.station_id)["config_state"] == "applied"
    retained = camera.model_copy(update={"password": None})
    service.configure(identity.station_id, configuration(1, sources=[retained]))
    assert beat(service, identity, 1).sources[0].password == camera.password
    with pytest.raises(BusinessError):
        service.configure(
            identity.station_id,
            configuration(
                2, sources=[retained.model_copy(update={"address": "rtsp://elsewhere/video"})]
            ),
        )
    assert service.get(identity.station_id)["revision"] == 2
    service.configure(
        identity.station_id,
        configuration(2, sources=[retained.model_copy(update={"password": ""})]),
    )
    assert beat(service, identity, 2).sources[0].password == ""
    assert service.history(identity.station_id, 1)["total"] == 3


def test_concurrent_configuration_does_not_lose_changes(stations):
    service, identity = stations

    def save(name):
        try:
            return service.configure(identity.station_id, configuration(name=name))["revision"]
        except BusinessError as error:
            return error.status

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(save, ["one", "two"])) == [1, 409]
    assert service.history(identity.station_id, 1)["total"] == 1


@pytest.mark.parametrize(
    "changes",
    [
        {"address": "rtsp://user:secret@camera/video"},
        {"address": "http://camera/video"},
        {"address": "rtsp://camera:99999/video"},
        {"kind": "file", "address": "relative.mp4"},
        {"kind": "file", "address": "//host/share/video.mp4"},
        {"kind": "file", "address": "C:/video.exe"},
        {"preview_fps": 31},
        {"preview_width": 4000},
    ],
)
def test_source_rejects_invalid_configuration(changes):
    with pytest.raises(ValidationError):
        source(**changes)


def test_frames_require_demand_current_identity_revision_and_freshness(stations, monkeypatch):
    service, identity = stations
    camera = source()
    service.configure(identity.station_id, configuration(sources=[camera]))
    beat(service, identity, 1)
    frame = pb.StationFrame(
        identity=identity, revision=1, source_id=camera.id.hex, sequence=1, jpeg=jpeg()
    )
    assert not service.frame(frame)
    assert service.preview(identity.station_id, camera.id.hex) is None
    assert beat(service, identity, 1).preview_sources == [camera.id.hex]
    assert service.frame(frame)
    assert not service.frame(frame)
    assert service.preview(identity.station_id, camera.id.hex).jpeg == frame.jpeg
    frame.sequence = 2
    frame.jpeg = b"invalid image"
    with pytest.raises(BusinessError):
        service.frame(frame)
    frame.jpeg = jpeg()[:-20]
    with pytest.raises(BusinessError):
        service.frame(frame)
    future = time.monotonic() + 4
    monkeypatch.setattr("ivistek_platform.modules.stations.preview.time.monotonic", lambda: future)
    assert service.preview(identity.station_id, camera.id.hex) is None
    service.configure(identity.station_id, configuration(1, sources=[camera]))
    frame.jpeg = jpeg()
    assert not service.frame(frame)
    with pytest.raises(BusinessError):
        service.preview(identity.station_id, camera.id.hex)
    beat(service, identity, 2)
    assert not beat(service, identity, 2).preview_sources


def test_preview_memory_and_demand_are_bounded(monkeypatch):
    cache = Previews()
    for index in range(32):
        cache.request("station", str(index), 1, "boot")
        assert cache.publish("station", str(index), Frame(b"jpeg", 1, "boot", 1, time.monotonic()))
    with pytest.raises(BlockingIOError):
        cache.request("station", "overflow", 1, "boot")
    future = time.monotonic() + 6
    monkeypatch.setattr("ivistek_platform.modules.stations.preview.time.monotonic", lambda: future)
    assert not cache.wanted("station")
    assert not cache.frames


def test_preview_wait_wakes_for_new_frame_or_configuration_clear():
    cache = Previews()
    cache.request("station", "source", 1, "boot")
    previous = Frame(b"first", 1, "boot", 1, time.monotonic())
    cache.publish("station", "source", previous)
    with ThreadPoolExecutor(1) as pool:
        pending = pool.submit(cache.wait_next, "station", "source", previous)
        following = Frame(b"next", 1, "boot", 2, time.monotonic())
        cache.publish("station", "source", following)
        assert pending.result(timeout=2) is following
        pending = pool.submit(cache.wait_next, "station", "source", following)
        cache.clear("station")
        assert pending.result(timeout=2) is None


def test_preview_http_waits_for_new_sequence_and_revalidates(stations, node, monkeypatch):
    service, identity = stations
    camera = source()
    service.configure(identity.station_id, configuration(sources=[camera]))
    beat(service, identity, 1)
    service.preview(identity.station_id, camera.id.hex)
    first = pb.StationFrame(
        identity=identity, revision=1, source_id=camera.id.hex, sequence=1, jpeg=jpeg()
    )
    first.capture_time_ms = 12345.0
    service.frame(first)
    app = FastAPI()
    app.include_router(station_routes(service, node))

    def next_frame(station_id, source_id, previous):
        assert previous.sequence == 1
        first.sequence = 2
        assert service.frame(first)
        return service.preview(station_id, source_id)

    monkeypatch.setattr(service.previews, "wait_next", next_frame)
    with TestClient(app) as client:
        url = f"/api/stations/{identity.station_id}/sources/{camera.id.hex}/preview"
        response = client.get(url, headers={"X-Last-Frame-Sequence": "1"})
        assert response.status_code == 200 and response.headers["X-Frame-Sequence"] == "2"
        assert float(response.headers["X-Frame-Time-Ms"]) == 12345.0
        assert 0 <= int(response.headers["X-Frame-Remaining-Ms"]) <= 3000
        monkeypatch.setattr(service.previews, "wait_next", lambda *_: None)
        assert client.get(url, headers={"X-Last-Frame-Sequence": "2"}).status_code == 204


@pytest.mark.parametrize("timestamp", [float("nan"), float("inf"), -1])
def test_preview_rejects_invalid_capture_timing(stations, timestamp):
    service, identity = stations
    with pytest.raises(BusinessError):
        service.frame(
            pb.StationFrame(
                identity=identity,
                source_id="a" * 32,
                sequence=1,
                jpeg=jpeg(),
                capture_time_ms=timestamp,
            )
        )


def test_2k_frames_fit_transport_and_enforce_byte_bound(stations):
    service, identity = stations
    camera = source(preview_fps=30, preview_width=2560)
    service.configure(identity.station_id, configuration(sources=[camera]))
    beat(service, identity, 1)
    service.preview(identity.station_id, camera.id.hex)
    output = io.BytesIO()
    with Image.new("RGB", (2560, 1440), "green") as image:
        image.save(output, format="JPEG")
    content = output.getvalue().ljust(MAX_FRAME_BYTES, b"\0")
    frame = pb.StationFrame(
        identity=identity, revision=1, source_id=camera.id.hex, sequence=1, jpeg=content
    )
    assert service.frame(frame)
    assert service.preview(identity.station_id, camera.id.hex).jpeg == content
    frame.sequence = 2
    frame.jpeg += b"\0"
    with pytest.raises(BusinessError):
        service.frame(frame)


def test_video_rpc_requires_auth_demand_identity_and_revision(stations, node, root, monkeypatch):
    import importlib

    import numpy as np

    monkeypatch.syspath_prepend(str(root / "station/src"))
    encoder_type = importlib.import_module("ivistek_station.video_encoder").VideoEncoder
    service, identity = stations
    camera = source()
    service.configure(identity.station_id, configuration(sources=[camera]))
    beat(service, identity, 1)
    encoder = encoder_type(320, 240)
    try:
        fragments = [encoder.encode(np.zeros((240, 320, 3), np.uint8), i / 25) for i in range(5)]
    finally:
        encoder.close()
    packets = [
        pb.VideoFragment(
            identity=identity,
            revision=1,
            source_id=camera.id.hex,
            epoch=p.epoch,
            sequence=p.sequence,
            init=p.init,
            keyframe=p.keyframe,
            data=p.data,
        )
        for p in fragments
    ]
    gateway = Gateway(service, node)
    with (
        serve(
            "platform", node, lambda server: add_StationGatewayServicer_to_server(gateway, server)
        ),
        connect(node.endpoint) as channel,
    ):
        stub = StationGatewayStub(channel)
        with pytest.raises(grpc.RpcError) as error:
            stub.PublishVideo(iter(packets), timeout=2)
        assert error.value.code() == grpc.StatusCode.UNAUTHENTICATED
        assert not stub.PublishVideo(
            iter(packets), timeout=2, metadata=credentials(node.endpoint)
        ).accepted
        buffer = service.video_preview(identity.station_id, camera.id.hex)
        assignment = beat(service, identity, 1)
        assert list(assignment.video_sources) == [camera.id.hex]
        assert not assignment.preview_sources
        assert stub.PublishVideo(
            iter(packets), timeout=2, metadata=credentials(node.endpoint)
        ).accepted
        assert buffer.read("", -1, 0)[1].data == fragments[1].data
        wrong = pb.VideoFragment()
        wrong.CopyFrom(packets[0])
        wrong.identity.registration_key = "0" * 64
        with pytest.raises(grpc.RpcError) as error:
            stub.PublishVideo(iter([wrong]), timeout=2, metadata=credentials(node.endpoint))
        assert error.value.code() == grpc.StatusCode.PERMISSION_DENIED
        wrong.CopyFrom(packets[0])
        wrong.revision = 2
        assert not stub.PublishVideo(
            iter([wrong]), timeout=2, metadata=credentials(node.endpoint)
        ).accepted
        wrong.CopyFrom(packets[0])
        wrong.data = b"not-mp4"
        with pytest.raises(grpc.RpcError) as error:
            stub.PublishVideo(iter([wrong]), timeout=2, metadata=credentials(node.endpoint))
        assert error.value.code() == grpc.StatusCode.INVALID_ARGUMENT
        service.configure(identity.station_id, configuration(1, sources=[camera], enabled=False))
        assert not service.videos.wanted(identity.station_id)
        assert buffer.header is None


def test_gateway_auth_and_http_redaction(node):
    config = Deployment(
        nodes={"platform": node},
        remotes={
            role: Remote(service_id=role, endpoint=Endpoint(address=f"127.0.0.1:{free_port()}"))
            for role in ("trainer", "inference")
        },
    )
    with owner_client(create_app(config)) as client, connect(node.endpoint) as channel:
        stub = StationGatewayStub(channel)
        identity = pb.StationIdentity(
            station_id="camera-test", registration_key="c" * 64, boot_id=uuid4().hex
        )
        request = pb.StationHeartbeat(identity=identity, protocol_major=1)
        with pytest.raises(grpc.RpcError) as error:
            stub.Heartbeat(request, timeout=2)
        assert error.value.code() == grpc.StatusCode.UNAUTHENTICATED
        stub.Heartbeat(request, timeout=2, metadata=credentials(node.endpoint))
        value = configuration(sources=[source(password="do-not-return")])
        response = client.put(
            "/api/stations/camera-test/configuration", json=value.model_dump(mode="json")
        )
        assert response.status_code == 200
        assert response.json()["sources"][0]["has_password"]
        assert "do-not-return" not in response.text
        assert (
            "do-not-return"
            not in client.get("/api/stations/camera-test/configuration/history").text
        )
        assert client.get("/api/stations?page=0").status_code == 422
        assert client.get("/api/stations/missing").status_code == 404
        bad = value.model_dump(mode="json")
        bad["sources"][0]["address"] = "rtsp://private:do-not-return@camera/video"
        response = client.put("/api/stations/camera-test/configuration", json=bad)
        assert response.status_code == 422 and "do-not-return" not in response.text
        field_path = "/api/stations/camera-test/communication"
        field_config = {
            "request_id": uuid4().hex,
            "revision": 0,
            "enabled": True,
            "token": "do-not-return-" + "x" * 32,
        }
        response = client.put(field_path, json=field_config)
        assert response.status_code == 200 and response.json()["has_token"]
        assert "token" not in response.json() and "do-not-return" not in response.text
        assert "do-not-return" not in client.get(field_path).text
        invalid = field_config | {"tcp_port": 0}
        response = client.put(field_path, json=invalid)
        assert response.status_code == 422 and "do-not-return" not in response.text
        assert "通信" in response.json()["message"]
        diagnostic_path = "/api/stations/camera-test/diagnostics"
        snapshot = client.get(diagnostic_path)
        assert snapshot.status_code == 200 and snapshot.headers["cache-control"] == "no-store"
        assert snapshot.json()["metrics"] is None and "do-not-return" not in snapshot.text
        probe = {
            "request_id": uuid4().hex,
            "transport": "controller",
            "command": {"version": 1, "type": "status", "request_id": uuid4().hex},
        }
        assert client.post(diagnostic_path, json=probe).status_code == 409
        request.diagnostic_protocol = 1
        request.applied_revision = 1
        request.field_revision = 1
        request.field_state = "listening"
        stub.Heartbeat(request, timeout=2, metadata=credentials(node.endpoint))
        response = client.post(diagnostic_path, json=probe)
        assert response.status_code == 202 and response.json()["state"] == "pending"
        assert client.post(diagnostic_path, json=probe).json()["id"] == response.json()["id"]
        task = stub.Heartbeat(
            request, timeout=2, metadata=credentials(node.endpoint)
        ).diagnostic_task
        assert task.id == response.json()["id"]
        assert "do-not-return" not in client.get(diagnostic_path).text


def wait_until(predicate, seconds=25):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        result = predicate()
        if result:
            return result
        time.sleep(0.1)
    raise AssertionError("Timed out waiting for station state")


def test_real_station_video_preview_errors_restart_and_cleanup(node, root, tmp_path):
    """Run the independent station environment, real OpenCV decoding and real RPC transport."""
    binary = root / "station/.venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    video = tmp_path / "sample.avi"
    subprocess.run(
        [
            str(binary),
            "-c",
            (
                "import cv2,numpy as np,sys; w=cv2.VideoWriter(sys.argv[1],cv2.VideoWriter_fourcc(*'MJPG'),10,(320,240)); "
                "[w.write(np.full((240,320,3),(i*4)%255,np.uint8)) for i in range(40)]; w.release()"
            ),
            str(video),
        ],
        check=True,
        timeout=15,
    )
    db = Database(tmp_path / "gateway.sqlite3")
    db.migrate()
    service = Stations(db)
    capture_root = tmp_path / "station-data"
    config = tmp_path / "station.toml"
    config.write_text(
        f'[nodes.station]\nservice_id="station-integration"\ndata_dir="{capture_root.as_posix()}"\n'
        f'[nodes.station.endpoint]\naddress="127.0.0.1:{free_port()}"\n'
        f'[remotes.platform]\nservice_id="{node.service_id}"\n'
        f'[remotes.platform.endpoint]\naddress="{node.endpoint.address}"\n',
        encoding="utf-8",
    )
    station_id = "station-integration"
    processes, descendants = [], []

    def start():
        process = subprocess.Popen(
            [str(binary), "-m", "ivistek_station", "--config", str(config)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        processes.append(process)
        return process

    def preview(source_id):
        try:
            return service.preview(station_id, source_id)
        except BusinessError:
            return None

    def decoders(process):
        return [
            child
            for child in psutil.Process(process.pid).children(recursive=True)
            if "ivistek_station.capture_worker" in child.cmdline()
        ]

    with serve(
        "platform",
        node,
        lambda server: add_StationGatewayServicer_to_server(Gateway(service, node), server),
    ):
        try:
            process = start()
            wait_until(lambda: service.list(1)["total"] == 1)
            camera = source(kind="file", address=str(video), preview_fps=5)
            service.configure(station_id, configuration(sources=[camera]))
            wait_until(lambda: service.get(station_id)["applied_revision"] == 1)
            assert not list(capture_root.joinpath("capture").iterdir())
            frame = wait_until(lambda: preview(camera.id.hex))
            assert Image.open(io.BytesIO(frame.jpeg)).size == (320, 240)
            descendants.extend(decoders(process))
            assert descendants
            wait_until(lambda: not list(capture_root.joinpath("capture").iterdir()), seconds=15)
            wait_until(lambda: all(not child.is_running() for child in descendants), seconds=8)
            wait_until(lambda: preview(camera.id.hex))
            active_children = decoders(process)
            descendants.extend(active_children)
            key = (capture_root / "registration.key").read_bytes()
            process.terminate()
            process.wait(timeout=10)
            wait_until(lambda: all(not child.is_running() for child in active_children), seconds=8)
            # A new boot waits for the previous online lease, then reuses its registered identity.
            with service.db.connect(write=True) as connection:
                connection.execute("UPDATE stations SET last_seen=0")
            process = start()
            wait_until(lambda: service.get(station_id)["online"])
            assert (capture_root / "registration.key").read_bytes() == key
            wait_until(lambda: service.get(station_id)["applied_revision"] == 1)
            wait_until(lambda: preview(camera.id.hex))
            descendants.extend(psutil.Process(process.pid).children(recursive=True))
            missing = camera.model_copy(update={"address": str(tmp_path / "missing.mp4")})
            service.configure(station_id, configuration(1, sources=[missing]))

            def missing_reported():
                preview(camera.id.hex)
                return any(
                    s["state"] == "error" and "文件" in s["error"]
                    for s in service.get(station_id)["statuses"]
                )

            wait_until(missing_reported)
            refused = source(id=camera.id, address=f"rtsp://127.0.0.1:{free_port()}/stream")
            service.configure(station_id, configuration(2, sources=[refused]))

            def retry_reported():
                preview(camera.id.hex)
                return any(s["state"] == "retrying" for s in service.get(station_id)["statuses"])

            wait_until(retry_reported)
            descendants.extend(psutil.Process(process.pid).children(recursive=True))
            service.configure(station_id, configuration(3, sources=[refused], enabled=False))
            wait_until(lambda: service.get(station_id)["applied_revision"] == 4)
            wait_until(lambda: not decoders(process))
        finally:
            for process in processes:
                if process.poll() is None:
                    descendants.extend(psutil.Process(process.pid).children(recursive=True))
                    process.terminate()
                process.wait(timeout=10)
            wait_until(lambda: all(not child.is_running() for child in descendants), seconds=8)
