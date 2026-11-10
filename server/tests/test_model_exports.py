"""Export lifecycle, isolation, retry safety and optional real conversion."""

import hashlib
import io
import os
import time
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import grpc
import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from ivistek_contracts.v1 import training_pb2 as pb
from ivistek_contracts.v1.training_pb2_grpc import TrainingStub
from ivistek_platform.modules.projects.models import BusinessError
from ivistek_platform.modules.training.exports import ExportCreate, ModelExports
from ivistek_platform.modules.training.routes import training_routes
from ivistek_runtime.rpc import connect, credentials
from ivistek_trainer import service as trainer_service
from ivistek_trainer.storage import ExportSpec, Store, TrainerError, artifact_path, digest
from pydantic import ValidationError
from test_training import dataset, finish, options, services, trainer  # noqa: F401
from test_training import training as training_fixture

training = training_fixture


@pytest.fixture
def model(training):
    platform, remote, project, version = training
    task = platform.create(project.id, options(version))
    platform.reconcile(task["id"])
    finish(remote, task["id"])
    platform.reconcile(task["id"])
    return platform, remote, project.id, task["id"]


def finish_export(remote, job_id):
    job = remote.store.get(job_id)
    path = artifact_path(remote.store.directory(job_id), job)
    path.write_bytes(b"export-artifact")
    job.state = "succeeded"
    job.artifact_sha256, job.artifact_size = digest(path), path.stat().st_size
    remote.store.save(job)


def test_export_idempotency_restart_download_and_scope(model):
    platform, remote, project_id, model_id = model
    exports = platform.exports
    values = ExportCreate(request_id=uuid4(), image_size=320, dynamic=True)
    task = exports.create(project_id, model_id, values)
    job_id = task["id"]
    assert exports.create(project_id, model_id, values)["id"] == job_id
    with pytest.raises(BusinessError, match="相同请求"):
        exports.create(project_id, model_id, values.model_copy(update={"image_size": 640}))
    with pytest.raises(BusinessError, match="正在处理"):
        exports.create(project_id, model_id, values.model_copy(update={"request_id": uuid4()}))
    with pytest.raises(BusinessError):
        exports.create(uuid4().hex, model_id, values)
    with pytest.raises(BusinessError):
        exports.get(project_id, uuid4().hex, job_id)
    with pytest.raises(BusinessError, match="尚未"):
        exports.file(project_id, model_id, job_id)
    exports.reconcile(project_id, model_id, job_id)
    remote_spec = remote.store.get(job_id).spec
    assert isinstance(remote_spec, ExportSpec)
    assert remote_spec.dynamic and remote_spec.image_size == 320
    # A lost reply can be reconciled by ID after platform restart.
    exports.update(job_id, remote_accepted=0, state="transferring")
    replacement = ModelExports(platform)
    replacement.reconcile(project_id, model_id, job_id)
    assert len(remote.store.jobs) == 2
    finish_export(remote, job_id)
    replacement.reconcile(project_id, model_id, job_id)
    assert replacement.file(project_id, model_id, job_id).read_bytes() == b"export-artifact"
    assert exports.list(project_id, model_id, 1)["total"] == 1
    assert platform.model_file(project_id, model_id).read_bytes() == b"test-model-artifact"
    replacement.file(project_id, model_id, job_id).write_bytes(b"corrupt")
    with pytest.raises(BusinessError, match="校验失败"):
        replacement.file(project_id, model_id, job_id)


def test_export_cancel_archive_and_missing_remote(model):
    platform, remote, project_id, model_id = model
    exports = platform.exports
    job = exports.create(project_id, model_id, ExportCreate(request_id=uuid4()))
    exports.cancel(project_id, model_id, job["id"])
    exports.reconcile(project_id, model_id, job["id"])
    assert exports.get(project_id, model_id, job["id"])["state"] == "cancelled"
    assert job["id"] not in remote.store.jobs
    job = exports.create(project_id, model_id, ExportCreate(request_id=uuid4()))
    exports.reconcile(project_id, model_id, job["id"])
    remote.store.jobs.pop(job["id"])
    with pytest.raises(BusinessError, match="未自动重新执行"):
        exports.reconcile(project_id, model_id, job["id"])
    job = exports.create(project_id, model_id, ExportCreate(request_id=uuid4(), image_size=320))
    exports.reconcile(project_id, model_id, job["id"])
    with platform.db.connect(write=True) as connection:
        connection.execute("UPDATE projects SET archived=1 WHERE id=?", (project_id,))
    with pytest.raises(BusinessError, match="归档"):
        exports.create(project_id, model_id, ExportCreate(request_id=uuid4()))
    exports.cancel(project_id, model_id, job["id"])
    exports.reconcile(project_id, model_id, job["id"])
    assert remote.store.get(job["id"]).state == "cancelled"


def test_export_failed_download_recovers_and_restart_marks_running(model, monkeypatch):
    platform, remote, project_id, model_id = model
    exports = platform.exports
    job = exports.create(project_id, model_id, ExportCreate(request_id=uuid4()))
    exports.reconcile(project_id, model_id, job["id"])
    finish_export(remote, job["id"])
    original = exports.client.download

    def broken(*args):
        raise OSError("disk full")

    monkeypatch.setattr(exports.client, "download", broken)
    with pytest.raises(OSError):
        exports.reconcile(project_id, model_id, job["id"])
    assert exports.get(project_id, model_id, job["id"])["state"] == "collecting"
    monkeypatch.setattr(exports.client, "download", original)
    exports.reconcile(project_id, model_id, job["id"])
    assert exports.get(project_id, model_id, job["id"])["state"] == "succeeded"
    current = remote.store.get(job["id"])
    current.state = "running"
    remote.store.save(current)
    replacement = Store(remote.store.root)
    replacement.prepare()
    assert replacement.get(job["id"]).state == "interrupted"


def test_export_rpc_auth_validation_and_immutable_spec(model, node):
    platform, remote, project_id, model_id = model
    with connect(node.endpoint) as channel:
        stub = TrainingStub(channel)
        with pytest.raises(grpc.RpcError) as error:
            stub.SubmitExport(pb.OnnxExportSpec(), timeout=2)
        assert error.value.code() == grpc.StatusCode.UNAUTHENTICATED
        for values in ({"id": "../bad"}, {"image_size": 65}, {"weights_sha256": "z" * 64}):
            spec = {"id": uuid4().hex, "image_size": 640, "weights_sha256": "a" * 64} | values
            with pytest.raises(grpc.RpcError) as error:
                stub.SubmitExport(
                    pb.OnnxExportSpec(**spec), timeout=2, metadata=credentials(node.endpoint)
                )
            assert error.value.code() == grpc.StatusCode.INVALID_ARGUMENT
    job = platform.exports.create(project_id, model_id, ExportCreate(request_id=uuid4()))
    platform.exports.reconcile(project_id, model_id, job["id"])
    current = remote.store.get(job["id"])
    with pytest.raises(TrainerError, match="相同任务"):
        remote.store.submit(current.spec.model_copy(update={"dynamic": True}))


def test_export_http_routes_validation_and_download(model):
    platform, remote, project_id, model_id = model
    app = FastAPI()
    app.include_router(training_routes(platform))

    @app.exception_handler(BusinessError)
    async def handle(request, error):
        return JSONResponse({"message": error.message}, status_code=error.status)

    base = f"/api/projects/{project_id}/models/{model_id}/exports"
    with TestClient(app) as client:
        assert (
            client.post(base, json={"request_id": str(uuid4()), "image_size": 65}).status_code
            == 422
        )
        assert (
            client.post(base, json={"request_id": str(uuid4()), "format": "engine"}).status_code
            == 422
        )
        created = client.post(base, json={"request_id": str(uuid4())})
        assert created.status_code == 201
        job_id = created.json()["id"]
        assert client.get(f"{base}/{job_id}/download").status_code == 409
        assert client.get(base).json()["total"] == 1
        platform.exports.reconcile(project_id, model_id, job_id)
        finish_export(remote, job_id)
        platform.exports.reconcile(project_id, model_id, job_id)
        response = client.get(f"{base}/{job_id}/download")
        assert response.content == b"export-artifact"
        assert ".onnx" in response.headers["content-disposition"]
        assert client.get(base.replace(project_id, uuid4().hex)).status_code == 404
        assert client.post(f"{base}/{job_id}/cancel").json()["state"] == "succeeded"


@pytest.mark.parametrize(
    "values", [{"image_size": 0}, {"image_size": 641}, {"image_size": 1312}, {"half": True}]
)
def test_export_invalid_options(values):
    with pytest.raises(ValidationError):
        ExportCreate(request_id=uuid4(), **values)


@pytest.mark.parametrize("reason", ["timeout", "cancel"])
def test_export_subprocess_timeout_and_cancellation_stop_tree(model, monkeypatch, reason):
    platform, remote, project_id, model_id = model
    task = platform.exports.create(project_id, model_id, ExportCreate(request_id=uuid4()))
    platform.exports.reconcile(project_id, model_id, task["id"])
    job = remote.store.get(task["id"])
    job.state = "running" if reason == "timeout" else "cancelling"
    remote.store.save(job)

    class Process:
        pid = 123456
        stdin = io.BytesIO()
        stdout = io.BytesIO(b"export worker log\n")
        returncode = None

        def poll(self):
            return self.returncode

        def wait(self, timeout):
            self.returncode = 1

    process = Process()
    stopped = []
    monkeypatch.setattr(trainer_service.subprocess, "Popen", lambda *args, **kwargs: process)
    monkeypatch.setattr(trainer_service, "engine_info", lambda: pb.TrainingInfo(installed=True))
    ticks = iter([0, 901])
    monkeypatch.setattr(trainer_service, "time", SimpleNamespace(monotonic=lambda: next(ticks)))
    monkeypatch.setattr(trainer_service, "stop_process_tree", lambda pid: stopped.append(pid))
    remote.execute(job)
    result = remote.store.get(job.spec.id)
    assert stopped == [process.pid]
    assert result.state == ("failed" if reason == "timeout" else "cancelled")
    if reason == "timeout":
        assert "15 分钟" in result.error
    assert not result.artifact_sha256
    assert process.stdin.closed and process.stdout.closed


@pytest.mark.skipif(
    not os.environ.get("IVISTEK_ONNX_TEST_WEIGHTS"), reason="Opt-in real ONNX conversion"
)
@pytest.mark.parametrize("dynamic", [False, True])
def test_real_onnx_roundtrip(training, dynamic):
    import numpy as np
    import onnxruntime as ort

    platform, remote, project, version = training
    weights = Path(os.environ["IVISTEK_ONNX_TEST_WEIGHTS"])
    before = digest(weights)
    seed = platform.create(project.id, options(version))
    platform.reconcile(seed["id"])
    finish(remote, seed["id"], weights.read_bytes())
    platform.reconcile(seed["id"])
    exports = platform.exports
    task = exports.create(project.id, seed["id"], ExportCreate(request_id=uuid4(), dynamic=dynamic))
    remote.start()
    try:
        deadline = time.monotonic() + 180
        while time.monotonic() < deadline:
            exports.reconcile(project.id, seed["id"], task["id"])
            result = exports.get(project.id, seed["id"], task["id"])
            if result["state"] in {"succeeded", "failed", "interrupted"}:
                break
            time.sleep(0.5)
        assert result["state"] == "succeeded", dict(result)
        path = exports.file(project.id, seed["id"], task["id"])
        session_options = ort.SessionOptions()
        session_options.intra_op_num_threads = 2
        session = ort.InferenceSession(
            str(path), sess_options=session_options, providers=["CPUExecutionProvider"]
        )
        shapes = [(1, 3, 640, 640)] + ([(2, 3, 320, 320)] if dynamic else [])
        for shape in shapes:
            tensor = np.random.default_rng(42).random(shape, dtype=np.float32)
            outputs = session.run(None, {session.get_inputs()[0].name: tensor})
            assert outputs and outputs[0].shape[0] == shape[0]
            assert all(np.isfinite(output).all() for output in outputs)
        assert digest(weights) == before
        assert (
            hashlib.sha256(platform.model_file(project.id, seed["id"]).read_bytes()).hexdigest()
            == before
        )
    finally:
        remote.close()
