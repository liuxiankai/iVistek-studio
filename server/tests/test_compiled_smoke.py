"""Opt-in tests against actual executables; no production data or fixed ports.

Set IVISTEK_COMPILED_PLATFORM/STATION to the built executable paths.
"""

import hashlib
import io
import os
import shutil
import sqlite3
import subprocess
import time
from contextlib import closing, contextmanager
from pathlib import Path
from uuid import uuid4

import grpc
import httpx
import psutil
import pytest
import test_validation as fixtures
from conftest import free_port, sign_in_owner
from ivistek_contracts.v1 import inference_pb2 as inference_pb
from ivistek_platform.modules.validation.client import InferenceClient
from ivistek_runtime.config import Deployment, Endpoint, Node, Remote, Web, load
from ivistek_runtime.installation.releases import write_config
from PIL import Image

dataset, services, trainer, training = (
    fixtures.dataset,
    fixtures.services,
    fixtures.trainer,
    fixtures.training,
)
inference, evaluation = fixtures.inference, fixtures.evaluation


def executable(role):
    value = os.environ.get(f"IVISTEK_COMPILED_{role.upper()}")
    if not value:
        pytest.skip(f"No compiled {role} artifact selected")
    path = Path(value).resolve()
    assert path.is_file(), path
    return path


@contextmanager
def running(binary, config, directory, token):
    role = binary.stem
    if binary.name == "launch.py":
        nodes = load(config).nodes
        assert len(nodes) == 1
        role = next(iter(nodes))
    # Every launch owns its stop signal. Reusing a previous run's signal can
    # terminate a restart before its first HTTP request reaches the service.
    stop = directory / f"{role}-{uuid4().hex}.stop"
    env = {key: value for key, value in os.environ.items() if not key.upper().startswith("PYTHON")}
    for key in ("VIRTUAL_ENV", "IVISTEK_WEB_DIR"):
        env.pop(key, None)
    env.update(IVISTEK_RPC_TOKEN=token, IVISTEK_STOP_FILE=str(stop))
    with (directory / f"{role}.log").open("wb") as log:
        command = (
            [
                str(binary.parent / "runtime/python.exe"),
                "-I",
                "-B",
                str(binary.parent / "launch.py"),
                role,
            ]
            if binary.suffix == ".cmd" or binary.name == "launch.py"
            else [str(binary)]
        )
        process = subprocess.Popen(
            [*command, "--config", str(config)],
            cwd=directory,
            env=env,
            stdout=log,
            stderr=log,
        )
        try:
            yield process
        finally:
            children = (
                psutil.Process(process.pid).children(recursive=True)
                if process.poll() is None
                else []
            )
            stop.touch()
            try:
                process.wait(20)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(10)
            for child in children:
                try:
                    child.wait(5)
                except psutil.TimeoutExpired:
                    child.kill()
                    child.wait(5)
                except psutil.NoSuchProcess:
                    pass
            stop.unlink(missing_ok=True)


def wait_for(action, process, timeout=45):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        assert process.poll() is None, f"Compiled service exited: {process.returncode}"
        try:
            value = action()
            if value:
                return value
        except (httpx.TransportError, grpc.RpcError):
            pass
        time.sleep(0.1)
    pytest.fail("Compiled service did not complete the operation before timeout")


def test_compiled_web_plugin_discovery_station_registration_and_video(
    tmp_path, evaluation, monkeypatch
):
    platform, station = executable("platform"), executable("station")
    validation, project, options, remote = evaluation
    original_predict = remote.engine.predict

    def predict(*args):
        result = original_predict(*args)
        result.width, result.height = 320, 240
        return result

    monkeypatch.setattr(remote.engine, "predict", predict)
    monkeypatch.setattr(
        remote, "Info", lambda request, context: inference_pb.InferenceInfo(installed=True)
    )
    import av
    import cv2
    import numpy as np

    video = tmp_path / "sample.avi"
    writer = cv2.VideoWriter(str(video), cv2.VideoWriter_fourcc(*"MJPG"), 25, (320, 240))
    assert writer.isOpened()
    try:
        for index in range(75):
            writer.write(np.full((240, 320, 3), index * 3, dtype=np.uint8))
    finally:
        writer.release()
    platform_node = Node(
        service_id="compiled-platform",
        data_dir=tmp_path / "compiled-platform-data",
        endpoint=Endpoint(address=f"127.0.0.1:{free_port()}"),
    )
    station_node = Node(
        service_id="compiled-station",
        data_dir=tmp_path / "station",
        endpoint=Endpoint(address=f"127.0.0.1:{free_port()}"),
    )
    remotes = {
        "trainer": Remote(
            service_id="fixture-trainer", endpoint=validation.training.client.endpoint
        ),
        "inference": Remote(service_id="fixture-inference", endpoint=remote.node.endpoint),
    }
    platform_node.data_dir.mkdir(parents=True, exist_ok=True)
    with (
        validation.db.connect() as source,
        closing(sqlite3.connect(platform_node.data_dir / "platform.sqlite3")) as destination,
    ):
        source.backup(destination)
    shutil.copytree(validation.training.root, platform_node.data_dir / "training")
    config = Deployment(
        nodes={"platform": platform_node}, remotes=remotes, web=Web(port=free_port())
    )
    server_config, station_config = tmp_path / "server.toml", tmp_path / "station.toml"
    write_config(server_config, config)
    write_config(
        station_config,
        Deployment(
            nodes={"station": station_node},
            remotes={
                "platform": Remote(
                    service_id=platform_node.service_id, endpoint=platform_node.endpoint
                )
            },
        ),
    )
    token = os.environ["IVISTEK_RPC_TOKEN"]
    with (
        running(platform, server_config, tmp_path, token) as platform_process,
        httpx.Client(
            base_url=f"http://127.0.0.1:{config.web.port}", trust_env=False, timeout=15
        ) as client,
    ):
        wait_for(lambda: client.get("/api/account/session").status_code == 200, platform_process)
        sign_in_owner(client)
        page = client.get("/")
        assert page.status_code == 200 and '<div id="app">' in page.text
        for route in ("/projects", "/detection", "/detection-records", "/stations", "/system"):
            response = client.get(route)
            assert response.status_code == 200 and response.text == page.text, route
        records = client.get("/api/detection/records")
        assert records.status_code == 200 and "items" in records.json()
        plugins = client.get("/api/detection/plugins").json()
        assert {item["id"] for item in plugins} >= {
            "object_detection",
            "quantity_check",
            "presence_check",
            "brake_valve",
        }
        assert all(item["available"] for item in client.get("/api/detection/plugins/status").json())
        with running(station, station_config, tmp_path, token) as station_process:
            station_id = station_node.service_id
            wait_for(
                lambda: client.get(f"/api/stations/{station_id}").status_code == 200,
                station_process,
            )
            source_id = uuid4().hex
            response = client.put(
                f"/api/stations/{station_id}/configuration",
                json={
                    "revision": 0,
                    "request_id": uuid4().hex,
                    "name": "Compiled station",
                    "sources": [
                        {
                            "id": source_id,
                            "name": "Video",
                            "kind": "file",
                            "address": str(video),
                            "preview_fps": 25,
                            "preview_width": 320,
                        }
                    ],
                },
            )
            assert response.status_code == 200, response.text
            preview = f"/api/stations/{station_id}/sources/{source_id}/preview"
            wait_for(lambda: client.get(preview).status_code == 200, station_process)
            content = bytearray()
            with client.stream("GET", preview + "/video") as response:
                assert response.status_code == 200
                for chunk in response.iter_bytes():
                    content.extend(chunk)
                    if len(content) > 10000:
                        break
            with av.open(io.BytesIO(content)) as container:
                frames = list(container.decode(video=0))
            assert len(frames) >= 2
            assert all(frame.width == 320 and frame.height == 240 for frame in frames)
            response = client.post(
                "/api/detection/apps",
                json={
                    "request_id": uuid4().hex,
                    "name": "Compiled scene",
                    "station_id": station_id,
                    "duration_seconds": 60,
                    "plans": [
                        {
                            "id": "default",
                            "name": "Default",
                            "inspection_item": "default",
                            "project_id": project.id,
                            "source_id": source_id,
                            "model_id": options.model_id.hex,
                            "image_size": 64,
                        }
                    ],
                },
            )
            assert response.status_code == 201, response.text
            app = response.json()
            response = client.post(
                f"/api/detection/apps/{app['id']}/sessions",
                json={"request_id": uuid4().hex, "revision": 1},
            )
            assert response.status_code == 201, response.text
            session_id = response.json()["id"]

            def observed():
                row = client.get(f"/api/detection/sessions/{session_id}").json()
                assert row["state"] != "failed", row
                return client.get(f"/api/detection/sessions/{session_id}/latest").json()

            latest = wait_for(observed, platform_process)
            assert latest["scene"]["outcome"] == "pass"
            assert latest["judgment"]["scope"] == "current"
            assert sum(latest["scene"]["counts"].values()) == 2
            assert client.post(f"/api/detection/sessions/{session_id}/stop").status_code == 200
            ended = client.get(f"/api/detection/sessions/{session_id}").json()
            assert ended["state"] == "completed"
            assert ended["judgment"] == {"version": 1, "scope": "final", "outcome": "pass"}
            report = wait_for(
                lambda: client.get(f"/api/detection/sessions/{session_id}").json()["plugin_end"],
                platform_process,
            )
            assert report["status"] == "finished", report
            assert station_process.poll() is None
        assert station_process.returncode == 0
    assert platform_process.returncode == 0


@pytest.mark.parametrize("device", ["cpu", "0"])
def test_compiled_model_rpc_and_spawn(tmp_path, monkeypatch, device):
    binary = executable("inference")
    model = os.environ.get("IVISTEK_TEST_WEIGHTS")
    if not model:
        pytest.skip("Select a real detection model with IVISTEK_TEST_WEIGHTS")
    if device == "0":
        import torch

        if not torch.cuda.is_available():
            pytest.skip("No CUDA device on this validation machine")
    weights = Path(model).resolve()
    with weights.open("rb") as stream:
        checksum = hashlib.file_digest(stream, "sha256").hexdigest()
    node = Node(
        service_id="compiled-inference",
        data_dir=tmp_path / "inference",
        endpoint=Endpoint(address=f"127.0.0.1:{free_port()}"),
    )
    config = tmp_path / "inference.toml"
    write_config(config, Deployment(nodes={"inference": node}))
    token = "compiled-test-" + uuid4().hex
    monkeypatch.setenv("IVISTEK_RPC_TOKEN", token)
    picture = tmp_path / "sample.jpg"
    with Image.new("RGB", (320, 240), "green") as image:
        image.save(picture)
    with running(binary, config, tmp_path, token) as process:
        client = InferenceClient(node.endpoint)
        try:
            assert wait_for(lambda: client.info(), process)["installed"]
            client.upload(weights, checksum, lambda: False)
            for _ in range(2):
                result = client.predict(
                    picture,
                    inference_pb.PredictSpec(
                        model_sha256=checksum,
                        image_sha256=hashlib.sha256(picture.read_bytes()).hexdigest(),
                        image_size_bytes=picture.stat().st_size,
                        image_size=320,
                        confidence=0.25,
                        device=device,
                    ),
                    lambda: False,
                )
                assert (result.width, result.height) == (320, 240)
                assert result.names and result.model_ms > 0
        finally:
            client.close()
    assert process.returncode == 0
