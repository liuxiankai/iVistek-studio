"""Frozen evaluation, matching, RPC integrity, cancellation and restart checkpoints."""

import hashlib
import json
import os
import subprocess
import threading
import time
from pathlib import Path
from uuid import UUID, uuid4

import grpc
import pytest
from conftest import free_port
from fastapi import FastAPI
from fastapi.testclient import TestClient
from ivistek_contracts.v1 import inference_pb2 as pb
from ivistek_contracts.v1.inference_pb2_grpc import InferenceStub, add_InferenceServicer_to_server
from ivistek_inference.service import Inference
from ivistek_platform.modules.annotations.service import AnnotationInput
from ivistek_platform.modules.projects.models import BusinessError, CategoryInput, ProjectInput
from ivistek_platform.modules.validation.client import InferenceClient
from ivistek_platform.modules.validation.matching import match, metrics
from ivistek_platform.modules.validation.models import ResultBox, ValidationCreate
from ivistek_platform.modules.validation.routes import validation_routes
from ivistek_platform.modules.validation.service import Validations
from ivistek_runtime.health import serve
from ivistek_runtime.rpc import connect, credentials
from pydantic import ValidationError
from test_training import dataset as dataset_fixture
from test_training import finish, options
from test_training import services as services_fixture
from test_training import trainer as trainer_fixture
from test_training import training as training_fixture

dataset = dataset_fixture
services = services_fixture
trainer = trainer_fixture
training = training_fixture


def box(category="a", **kwargs):
    return ResultBox(
        id=uuid4().hex, category_id=category, x=0.1, y=0.2, width=0.3, height=0.4, **kwargs
    )


def test_one_to_one_matching_duplicates_wrong_class_and_empty_images():
    truth = [box(), box("b")]
    predictions = [box(confidence=0.8), box(confidence=0.9), box("c", confidence=0.7)]
    assert match(truth, predictions, 0.5) == {
        "a": {"tp": 1, "fp": 1, "fn": 0},
        "b": {"tp": 0, "fp": 0, "fn": 1},
        "c": {"tp": 0, "fp": 1, "fn": 0},
    }
    assert predictions[0].status == "fp" and predictions[1].status == "tp"
    assert truth[1].status == "fn"
    assert match([], [], 0.5) == {}
    assert match([], [box(confidence=0.5)], 0.5)["a"]["fp"] == 1
    assert match([box()], [], 0.5)["a"]["fn"] == 1
    shifted = box(confidence=0.9).model_copy(update={"x": 0.25})
    assert match([box()], [shifted], 0.5)["a"] == {"tp": 0, "fp": 1, "fn": 1}
    assert match([box()], [shifted], 0.3)["a"]["tp"] == 1
    assert metrics(0, 0, 0)["precision"] is None
    assert metrics(1, 1, 1)["f1"] == 0.5


@pytest.fixture
def inference(node, tmp_path):
    target = node.model_copy(
        update={
            "service_id": "inference-test",
            "data_dir": tmp_path / "inference",
            "endpoint": node.endpoint.model_copy(update={"address": f"127.0.0.1:{free_port()}"}),
        }
    )
    remote = Inference(target)
    remote.prepare()
    client = InferenceClient(target.endpoint)
    with serve("inference", target, lambda server: add_InferenceServicer_to_server(remote, server)):
        try:
            yield remote, client
        finally:
            client.close()
            remote.engine.close()


@pytest.fixture
def evaluation(training, inference, monkeypatch):
    platform, trainer_remote, project, version = training
    task = platform.create(project.id, options(version))
    platform.reconcile(task["id"])
    finish(trainer_remote, task["id"])
    platform.reconcile(task["id"])
    remote, client = inference

    def predict(*args):
        return pb.Prediction(
            names=["valve"],
            width=80,
            height=60,
            elapsed_ms=12,
            detections=[
                pb.Detection(class_index=0, confidence=0.9, x=0.1, y=0.2, width=0.3, height=0.4),
                pb.Detection(class_index=0, confidence=0.8, x=0.1, y=0.2, width=0.3, height=0.4),
            ],
        )

    monkeypatch.setattr(remote.engine, "predict", predict)
    service = Validations(platform.db, platform.datasets, platform, client)
    values = ValidationCreate(
        request_id=uuid4(),
        name="V1 验证",
        model_id=task["id"],
        dataset_id=version["id"],
        image_size=64,
    )
    return service, project, values, remote


def row(service, project, run_id):
    with service.db.connect() as connection:
        return service.require(connection, project.id, run_id)


def test_rpc_evaluation_frozen_truth_idempotency_filters_and_scope(evaluation, dataset):
    service, project, values, _ = evaluation
    projects, _, _, annotations, _, category, ids, _ = dataset
    run = service.create(project.id, values)
    assert service.create(project.id, values)["id"] == run["id"]
    with pytest.raises(BusinessError, match="相同请求"):
        service.create(project.id, values.model_copy(update={"confidence": 0.4}))
    for identifier in ids:
        annotations.save(
            project.id,
            identifier,
            AnnotationInput(revision=1, mutation_id=uuid4(), state="empty", objects=[]),
        )
    projects.save_category(project.id, CategoryInput(name="renamed", color="#000000"), category.id)
    service.evaluate(row(service, project, run["id"]))
    completed = service.get(project.id, run["id"])
    assert completed["state"] == "succeeded"
    assert completed["completed"] == completed["total"] == 2
    assert completed["report"]["tp"] == 2 and completed["report"]["fp"] == 2
    assert completed["report"]["recall"] == 1
    assert completed["context"]["categories"][0]["name"] == "valve"
    assert (
        service.results(project.id, run["id"], 1, "false_positive", UUID(category.id))["total"] == 2
    )
    assert service.results(project.id, run["id"], 1, "false_negative", None)["total"] == 0
    assert service.results(project.id, run["id"], 1, "problems", uuid4())["total"] == 0
    item = service.results(project.id, run["id"], 1, "all", None)["items"][0]
    detail = service.result(project.id, run["id"], item["image_id"])
    assert [b["status"] for b in detail["truth"]] == ["tp"]
    assert [b["status"] for b in detail["predictions"]] == ["tp", "fp"]
    assert len(service.client.endpoint.address) > 0
    with pytest.raises(BusinessError, match="验证记录引用"):
        service.datasets.delete(project.id, values.dataset_id.hex)
    other = projects.create(ProjectInput(name="another"))
    for action in (
        lambda: service.get(other.id, run["id"]),
        lambda: service.cancel(other.id, run["id"]),
        lambda: service.result(other.id, run["id"], item["image_id"]),
    ):
        with pytest.raises(BusinessError):
            action()
    app = FastAPI()
    app.include_router(validation_routes(service))
    with TestClient(app) as client:
        assert (
            client.get(
                f"/api/projects/{project.id}/validations/{run['id']}/images?kind=invalid"
            ).status_code
            == 422
        )
        assert (
            client.get(f"/api/projects/{project.id}/validations/{run['id']}").json()["completed"]
            == 2
        )


def test_filtered_result_cards_count_only_selected_category(evaluation):
    service, project, values, _ = evaluation
    run = service.create(project.id, values)
    service.evaluate(row(service, project, run["id"]))
    other = uuid4()
    with service.db.connect(write=True) as connection:
        image = connection.execute(
            "SELECT image_id,result_json FROM validation_results WHERE run_id=? LIMIT 1",
            (run["id"],),
        ).fetchone()
        result = json.loads(image["result_json"])
        result["counts"][other.hex] = {"tp": 0, "fp": 0, "fn": 3}
        connection.execute(
            "UPDATE validation_results SET fn=3,result_json=? WHERE run_id=? AND image_id=?",
            (json.dumps(result), run["id"], image["image_id"]),
        )
    matches = service.results(project.id, run["id"], 1, "false_negative", other)
    assert matches["total"] == 1
    assert matches["items"][0]["category_counts"] == {"tp": 0, "fp": 0, "fn": 3}
    assert matches["items"][0]["fp"] == 1
    assert service.results(project.id, run["id"], 1, "false_positive", other)["total"] == 0


def test_restart_resumes_without_double_counting(evaluation, monkeypatch):
    service, project, values, remote = evaluation
    run = service.create(project.id, values)
    original = remote.engine.predict
    calls = 0

    def intermittent(*args):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise OSError("lost worker")
        return original(*args)

    monkeypatch.setattr(remote.engine, "predict", intermittent)
    with pytest.raises(grpc.RpcError):
        service.evaluate(row(service, project, run["id"]))
    assert service.get(project.id, run["id"])["completed"] == 1
    resumed = Validations(service.db, service.datasets, service.training, service.client)
    resumed.evaluate(row(resumed, project, run["id"]))
    assert calls == 3
    assert resumed.get(project.id, run["id"])["report"]["tp"] == 2


def test_cancel_interrupts_inflight_rpc_and_preserves_partial_results(evaluation, monkeypatch):
    service, project, values, remote = evaluation
    started, stopped = threading.Event(), threading.Event()

    def slow(path, content, spec, active):
        started.set()
        while active():
            time.sleep(0.02)
        stopped.set()
        raise InterruptedError("cancelled")

    monkeypatch.setattr(remote.engine, "predict", slow)
    run = service.create(project.id, values)
    service.start()
    try:
        assert started.wait(5)
        service.cancel(project.id, run["id"])
        deadline = time.monotonic() + 5
        while (
            service.get(project.id, run["id"])["state"] != "cancelled"
            and time.monotonic() < deadline
        ):
            time.sleep(0.05)
        assert stopped.wait(2)
        assert service.get(project.id, run["id"])["state"] == "cancelled"
        assert service.get(project.id, run["id"])["completed"] == 0
    finally:
        service.close()
    assert not service.thread.is_alive()


def test_empty_split_invalid_parameters_and_model_class_mismatch(evaluation, monkeypatch):
    service, project, values, remote = evaluation
    with pytest.raises(BusinessError, match="没有图片"):
        service.create(project.id, values.model_copy(update={"split": "test"}))
    for changes in (
        {"confidence": float("nan")},
        {"match_iou": 0},
        {"image_size": 65},
        {"device": "0,1"},
        {"unexpected": True},
    ):
        with pytest.raises(ValidationError):
            ValidationCreate.model_validate(values.model_dump() | changes)
    run = service.create(project.id, values)
    monkeypatch.setattr(
        remote.engine, "predict", lambda *args: pb.Prediction(names=["wrong"], width=80, height=60)
    )
    with pytest.raises(ValueError, match="实际类别"):
        service.evaluate(row(service, project, run["id"]))
    assert service.get(project.id, run["id"])["completed"] == 0


def test_gpu_inventory_preserves_unreported_and_empty_results(inference, monkeypatch):
    _, client = inference

    def reply(output, status=0):
        return lambda cmd, **_: subprocess.CompletedProcess(cmd, status, output, "")

    monkeypatch.setattr(subprocess, "run", reply("NVIDIA GPU A, 8192\nNVIDIA GPU B, 24576\n"))
    assert client.info()["gpus"] is None
    assert client.info(include_gpu=True)["gpus"] == [
        {"name": "NVIDIA GPU A", "memory_mib": 8192},
        {"name": "NVIDIA GPU B", "memory_mib": 24576},
    ]
    monkeypatch.setattr(subprocess, "run", reply(""))
    assert client.info(include_gpu=True)["gpus"] == []
    monkeypatch.setattr(subprocess, "run", reply("", 9))
    assert client.info(include_gpu=True)["gpus"] is None


def test_rpc_rejects_unauthorized_corrupt_and_oversize_payloads(inference, tmp_path):
    remote, client = inference
    sha = hashlib.sha256(b"model").hexdigest()
    with connect(client.endpoint) as channel:
        stub, metadata = InferenceStub(channel), credentials(client.endpoint)
        with pytest.raises(grpc.RpcError) as error:
            stub.Info(pb.InferenceEmpty(), timeout=2)
        assert error.value.code() == grpc.StatusCode.UNAUTHENTICATED
        for chunks in (
            [pb.ModelChunk(sha256=sha, size=5), pb.ModelChunk(data=b"wrong")],
            [pb.ModelChunk(sha256="../outside", size=5)],
            [pb.ModelChunk(sha256=sha, size=2 * 1024**3 + 1)],
        ):
            with pytest.raises(grpc.RpcError) as error:
                stub.UploadModel(iter(chunks), timeout=2, metadata=metadata)
            assert error.value.code() == grpc.StatusCode.INVALID_ARGUMENT
        assert not list(remote.root.glob("*.part"))
        model = tmp_path / "model.pt"
        model.write_bytes(b"model")
        client.upload(model, sha, lambda: False)
        assert remote.path(sha).read_bytes() == b"model"
        # Corrupt cached resources must be repaired on the next upload.
        remote.path(sha).write_bytes(b"broken")
        client.upload(model, sha, lambda: False)
        assert remote.path(sha).read_bytes() == b"model"
        spec = pb.PredictSpec(
            model_sha256=sha,
            image_sha256=sha,
            image_size_bytes=5,
            confidence=0.25,
            image_size=64,
            device="cpu",
        )
        with pytest.raises(grpc.RpcError) as error:
            stub.Predict(
                iter([pb.PredictChunk(spec=spec), pb.PredictChunk(data=b"wrong")]),
                timeout=2,
                metadata=metadata,
            )
        assert error.value.code() == grpc.StatusCode.INVALID_ARGUMENT


@pytest.mark.skipif(
    os.environ.get("IVISTEK_REAL_INFERENCE") != "1", reason="Opt-in real engine test"
)
def test_real_inference_rpc_and_cached_worker(inference, tmp_path):
    from PIL import Image

    remote, client = inference
    model = Path(os.environ["IVISTEK_TEST_WEIGHTS"])
    with model.open("rb") as source:
        sha = hashlib.file_digest(source, "sha256").hexdigest()
    client.upload(model, sha, lambda: False)
    path = tmp_path / "image.png"
    with Image.new("RGB", (80, 60), (120, 100, 170)) as image:
        image.save(path)
    spec = pb.PredictSpec(
        model_sha256=sha,
        image_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        image_size_bytes=path.stat().st_size,
        confidence=0.25,
        image_size=64,
        device="0",
    )
    result = client.predict(path, spec, lambda: False)
    assert (result.width, result.height) == (80, 60)
    assert len(result.names) > 0 and result.elapsed_ms > 0
    assert result.runtime["precision"] == "fp32"
    assert result.runtime["device"].startswith("cuda")
    assert result.runtime["ultralytics"]
    assert result.runtime["preprocessing"] == "exif-bgr-square114-v1"
    pid = remote.engine.process.pid
    assert client.predict(path, spec, lambda: False).names == result.names
    assert remote.engine.process.pid == pid
    remote.engine.close()
    assert remote.engine.process is None


@pytest.mark.skipif(
    os.environ.get("IVISTEK_REAL_INFERENCE") != "1",
    reason="Opt-in real training and validation flow",
)
def test_real_trained_model_validation(training, inference):
    from test_training import test_real_training_roundtrip as train_model

    train_model(training)
    platform, _, project, version = training
    _, client = inference
    model = platform.models(project.id, 1)["items"][0]
    service = Validations(platform.db, platform.datasets, platform, client)
    run = service.create(
        project.id,
        ValidationCreate(
            request_id=uuid4(),
            name="真实训练模型验证",
            model_id=model["id"],
            dataset_id=version["id"],
            image_size=64,
            device="0",
        ),
    )
    service.evaluate(row(service, project, run["id"]))
    result = service.get(project.id, run["id"])
    assert result["state"] == "succeeded" and result["completed"] == 2
    assert result["report"]["tp"] + result["report"]["fn"] == 2
