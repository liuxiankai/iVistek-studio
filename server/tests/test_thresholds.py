"""Threshold reports preserve source evidence and reject incomparable execution facts."""

import json
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from ivistek_contracts.v1 import inference_pb2 as pb
from ivistek_platform.modules.projects.models import BusinessError, ProjectInput
from ivistek_platform.modules.validation.provenance import runtime
from ivistek_platform.modules.validation.routes import validation_routes
from ivistek_platform.modules.validation.thresholds import (
    SweepRequest,
    ThresholdRequest,
    Thresholds,
)
from test_validation import dataset as dataset_fixture
from test_validation import evaluation as evaluation_fixture
from test_validation import inference as inference_fixture
from test_validation import row
from test_validation import services as services_fixture
from test_validation import trainer as trainer_fixture
from test_validation import training as training_fixture

dataset, services, trainer, training = (
    dataset_fixture,
    services_fixture,
    trainer_fixture,
    training_fixture,
)
evaluation, inference = evaluation_fixture, inference_fixture
RUNTIME = {
    "ultralytics": "test-engine",
    "torch": "test-torch",
    "cuda": "none",
    "device": "cpu",
    "device_name": "test CPU",
    "precision": "fp32",
    "preprocessing": "square-test-v1",
    "postprocessing": "nms-test-v1",
}


@pytest.fixture
def threshold_setup(evaluation, monkeypatch):
    service, project, values, remote = evaluation

    def predict(path, content, spec, active):
        detections = [
            pb.Detection(class_index=0, confidence=0.3, x=0.1, y=0.2, width=0.3, height=0.4),
            pb.Detection(class_index=0, confidence=0.2, x=0.7, y=0.7, width=0.1, height=0.1),
        ]
        return pb.Prediction(
            names=["valve"],
            width=80,
            height=60,
            runtime=RUNTIME,
            detections=[d for d in detections if d.confidence >= spec.confidence],
        )

    monkeypatch.setattr(remote.engine, "predict", predict)
    values = values.model_copy(update={"confidence": 0.1})
    source = service.create(project.id, values)
    service.evaluate(row(service, project, source["id"]))
    return service, project, source, remote


def test_threshold_sweep_replays_and_preserves_original_predictions(threshold_setup):
    service, project, source, _ = threshold_setup
    thresholds = Thresholds(service)
    before = service.get(project.id, source["id"])
    request = SweepRequest(request_id=uuid4())
    tasks = thresholds.sweep(project.id, source["id"], request)["items"]
    assert [t["options"]["confidence"] for t in tasks] == [0.1, 0.25, 0.4, 0.6]
    assert [t["id"] for t in thresholds.sweep(project.id, source["id"], request)["items"]] == [
        t["id"] for t in tasks
    ]
    for task in tasks:
        service.evaluate(row(service, project, task["id"]))
    report = thresholds.list(project.id, source["id"])
    assert report["total"] == 4
    assert all(not t["reason"] for t in report["items"])
    higher = tasks[2]
    comparison = thresholds.compare(
        project.id, source["id"], higher["id"], report["reference"]["id"], 1, "fp_less"
    )
    assert comparison["images"]["total"] == 2
    assert comparison["changes"]["tradeoff"] == 2
    assert comparison["candidate"]["report"]["fn"] == 2
    assert comparison["baseline"]["report"]["fp"] == 2
    assert service.get(project.id, source["id"]) == before
    assert thresholds.list(project.id, higher["id"])["source"]["id"] == source["id"]
    image = comparison["images"]["items"][0]["image_id"]
    assert service.result(project.id, higher["id"], image)["predictions"] == []
    assert len(service.result(project.id, source["id"], image)["predictions"]) == 2


def test_partial_sweep_retry_recovers_without_duplicate_tasks(threshold_setup, monkeypatch):
    service, project, source, _ = threshold_setup
    thresholds = Thresholds(service)
    original = thresholds.create
    calls = 0

    def fail_second(*args):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise BusinessError(429, "队列繁忙")
        return original(*args)

    monkeypatch.setattr(thresholds, "create", fail_second)
    request = SweepRequest(request_id=uuid4())
    with pytest.raises(BusinessError):
        thresholds.sweep(project.id, source["id"], request)
    assert thresholds.list(project.id, source["id"])["total"] == 1
    thresholds.sweep(project.id, source["id"], request)
    assert thresholds.list(project.id, source["id"])["total"] == 4


def test_runtime_change_stops_before_mixing_counts_and_persists_across_resume(
    threshold_setup, monkeypatch
):
    service, project, source, remote = threshold_setup
    task = Thresholds(service).create(
        project.id, source["id"], ThresholdRequest(request_id=uuid4(), confidence=0.25)
    )
    original = remote.engine.predict
    calls = 0

    def changed(*args):
        nonlocal calls
        result = original(*args)
        calls += 1
        if calls > 1:
            result.runtime["preprocessing"] = "different"
        return result

    monkeypatch.setattr(remote.engine, "predict", changed)
    with pytest.raises(ValueError, match="口径"):
        service.evaluate(row(service, project, task["id"]))
    assert service.get(project.id, task["id"])["completed"] == 1
    assert service.get(project.id, task["id"])["context"]["runtime"] == RUNTIME
    with pytest.raises(ValueError, match="口径"):
        service.evaluate(row(service, project, task["id"]))
    monkeypatch.setattr(remote.engine, "predict", original)
    service.evaluate(row(service, project, task["id"]))
    assert service.get(project.id, task["id"])["completed"] == 2


def test_unknown_runtime_must_be_revalidated_and_mismatched_environment_is_excluded(
    threshold_setup,
):
    service, project, source, _ = threshold_setup
    thresholds = Thresholds(service)
    task = thresholds.create(
        project.id, source["id"], ThresholdRequest(request_id=uuid4(), confidence=0.4)
    )
    service.evaluate(row(service, project, task["id"]))
    with service.db.connect(write=True) as connection:
        context = json.loads(service.require(connection, project.id, source["id"])["context_json"])
        context.pop("runtime")
        connection.execute(
            "UPDATE validation_runs SET context_json=? WHERE id=?",
            (json.dumps(context), source["id"]),
        )
    assert "口径" in thresholds.list(project.id, source["id"])["items"][0]["reason"]
    with pytest.raises(BusinessError, match="口径"):
        thresholds.compare(project.id, source["id"], task["id"], source["id"], 1, "all")
    reference = thresholds.create(
        project.id, source["id"], ThresholdRequest(request_id=uuid4(), confidence=0.1)
    )
    service.evaluate(row(service, project, reference["id"]))
    assert thresholds.list(project.id, source["id"])["reference"]["id"] == reference["id"]
    assert (
        thresholds.compare(project.id, source["id"], task["id"], reference["id"], 1, "fn_more")[
            "images"
        ]["total"]
        == 2
    )
    with service.db.connect(write=True) as connection:
        context = json.loads(service.require(connection, project.id, task["id"])["context_json"])
        context["runtime"]["precision"] = "fp16"
        connection.execute(
            "UPDATE validation_runs SET context_json=? WHERE id=?",
            (json.dumps(context), task["id"]),
        )
    with pytest.raises(BusinessError, match="精度"):
        thresholds.compare(project.id, source["id"], task["id"], reference["id"], 1, "all")


def test_threshold_scope_parameters_archive_cancel_and_truncation(
    threshold_setup, dataset, monkeypatch
):
    service, project, source, remote = threshold_setup
    thresholds = Thresholds(service)
    request = ThresholdRequest(request_id=uuid4(), confidence=0.25)
    task = thresholds.create(project.id, source["id"], request)
    with pytest.raises(BusinessError, match="相同请求"):
        thresholds.create(project.id, source["id"], request.model_copy(update={"confidence": 0.5}))
    other = dataset[0].create(ProjectInput(name="其他阈值项目"))
    with pytest.raises(BusinessError):
        thresholds.list(other.id, source["id"])
    with pytest.raises(BusinessError):
        thresholds.create(other.id, source["id"], request)
    from ivistek_platform.modules.validation.models import ValidationCreate

    values = ValidationCreate.model_validate(task["options"]).model_copy(
        update={"request_id": uuid4(), "image_size": 128}
    )
    with pytest.raises(BusinessError, match="只能更改"):
        service.create(project.id, values)
    service.cancel(project.id, task["id"])
    service.evaluate(row(service, project, task["id"]))
    assert service.get(project.id, task["id"])["state"] == "cancelled"
    original = remote.engine.predict

    def limited(*args):
        result = original(*args)
        result.limit_reached = True
        return result

    monkeypatch.setattr(remote.engine, "predict", limited)
    truncated = thresholds.create(
        project.id, source["id"], ThresholdRequest(request_id=uuid4(), confidence=0.4)
    )
    service.evaluate(row(service, project, truncated["id"]))
    assert service.get(project.id, truncated["id"])["context"]["limited_images"] == 2
    assert thresholds.compare(project.id, source["id"], truncated["id"], source["id"], 1, "all")[
        "warnings"
    ]
    with service.db.connect(write=True) as connection:
        connection.execute("UPDATE projects SET archived=1 WHERE id=?", (project.id,))
    with pytest.raises(BusinessError):
        thresholds.sweep(project.id, source["id"], SweepRequest(request_id=uuid4()))
    assert thresholds.list(project.id, source["id"])["total"] == 2


def test_threshold_api_rejects_invalid_values_and_oversized_runtime(threshold_setup):
    service, project, source, _ = threshold_setup
    app = FastAPI()
    app.include_router(validation_routes(service))
    with TestClient(app) as client:
        endpoint = f"/api/projects/{project.id}/validations/{source['id']}/thresholds"
        for value in [0, 1.1, "nan"]:
            assert (
                client.post(
                    endpoint, json={"request_id": str(uuid4()), "confidence": value}
                ).status_code
                == 422
            )
        result = client.post(endpoint, json={"request_id": str(uuid4()), "confidence": 0.4})
        assert result.status_code == 201
        assert UUID(result.json()["options"]["threshold_source_id"]).hex == source["id"]
    with pytest.raises(ValueError):
        runtime(RUNTIME | {"unexpected": "data"})
    with pytest.raises(ValueError):
        runtime(RUNTIME | {"device_name": "x" * 301})


def test_changed_matching_revision_cannot_resume_partial_results(threshold_setup, monkeypatch):
    service, project, source, remote = threshold_setup
    task = Thresholds(service).create(
        project.id, source["id"], ThresholdRequest(request_id=uuid4(), confidence=0.4)
    )
    original = remote.engine.predict
    calls = 0

    def stop_second(*args):
        nonlocal calls
        calls += 1
        if calls > 1:
            raise OSError("connection lost")
        return original(*args)

    monkeypatch.setattr(remote.engine, "predict", stop_second)
    # The RPC service maps worker I/O failures to a transport failure.
    import grpc

    with pytest.raises(grpc.RpcError):
        service.evaluate(row(service, project, task["id"]))
    monkeypatch.setattr(remote.engine, "predict", original)
    with service.db.connect(write=True) as connection:
        context = json.loads(service.require(connection, project.id, task["id"])["context_json"])
        context["evaluator"] = "previous-matching-version"
        connection.execute(
            "UPDATE validation_runs SET context_json=? WHERE id=?",
            (json.dumps(context), task["id"]),
        )
    with pytest.raises(ValueError, match="匹配算法"):
        service.evaluate(row(service, project, task["id"]))
    assert service.get(project.id, task["id"])["completed"] == 1
