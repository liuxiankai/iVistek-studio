"""Opt-in tests against actual executables; no production data or fixed ports.

Set IVISTEK_COMPILED_PLATFORM and IVISTEK_COMPILED_INFERENCE to the built executable paths.
"""

import hashlib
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


def test_compiled_platform_serves_projects_and_web(tmp_path, evaluation):
    platform = executable("platform")
    validation, project, _, remote = evaluation
    platform_node = Node(
        service_id="compiled-platform",
        data_dir=tmp_path / "compiled-platform-data",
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
    server_config = tmp_path / "server.toml"
    write_config(server_config, config)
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
        for route in ("/projects", "/system"):
            response = client.get(route)
            assert response.status_code == 200 and response.text == page.text, route
        assert client.get(f"/api/projects/{project.id}").status_code == 200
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
