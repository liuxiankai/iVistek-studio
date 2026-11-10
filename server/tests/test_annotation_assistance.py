"""Candidate generation uses real RPC without mutating manual annotations."""

import asyncio
import threading
from uuid import UUID, uuid4

import grpc
import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from ivistek_contracts.v1 import inference_pb2 as pb
from ivistek_platform.modules.annotations.assistance import (
    Assistance,
    AssistanceInput,
    assistance_routes,
)
from ivistek_platform.modules.annotations.service import AnnotationInput, Box
from ivistek_platform.modules.projects.models import BusinessError, CategoryInput, ProjectInput
from pydantic import ValidationError
from test_detection import create_session
from test_detection import live as live_fixture
from test_validation import dataset as dataset_fixture
from test_validation import evaluation as evaluation_fixture
from test_validation import inference as inference
from test_validation import services as services
from test_validation import trainer as trainer
from test_validation import training as training

dataset, evaluation, live = dataset_fixture, evaluation_fixture, live_fixture


@pytest.fixture
def assistance(evaluation, dataset):
    validation, project, values, remote = evaluation
    service = Assistance(validation.training, dataset[2].files, validation.client)
    return (
        service,
        project.id,
        dataset[6][0],
        AssistanceInput(model_id=values.model_id, revision=1, image_size=64),
        remote,
    )


def test_candidates_use_frozen_model_names_current_ids_and_do_not_write(
    assistance, dataset, monkeypatch
):
    service, project, image, values, remote = assistance
    projects, _, _, annotations, _, category, *_ = dataset
    projects.save_category(
        project, CategoryInput(name="renamed", description="新名称", color="#123456"), category.id
    )
    extra = projects.save_category(project, CategoryInput(name="new_class", color="#123456"))
    before = annotations.get(project, image)
    original = remote.engine.predict

    def predict(*args):
        result = original(*args)
        result.detections.append(
            pb.Detection(class_index=0, confidence=0.75, x=0.65, y=0.2, width=0.2, height=0.3)
        )
        result.limit_reached = True
        return result

    monkeypatch.setattr(remote.engine, "predict", predict)
    reply = service.generate(project, image, values, threading.Event())
    assert reply["skipped"] == 2
    assert reply["limit_reached"]
    assert reply["untrained_category_ids"] == [extra.id]
    assert len(reply["candidates"]) == 1
    box = reply["candidates"][0]
    assert UUID(box["category_id"]).hex == category.id
    assert box["confidence"] == 0.75
    assert annotations.get(project, image) == before


def test_empty_image_deduplicates_predictions_without_marking_complete(assistance, dataset):
    service, project, image, values, _ = assistance
    annotations = dataset[3]
    annotations.save(
        project,
        image,
        AnnotationInput(revision=1, mutation_id=uuid4(), state="unannotated", objects=[]),
    )
    reply = service.generate(
        project, image, values.model_copy(update={"revision": 2}), threading.Event()
    )
    assert len(reply["candidates"]) == 1 and reply["skipped"] == 1
    assert annotations.get(project, image)["state"] == "unannotated"
    candidate = {k: v for k, v in reply["candidates"][0].items() if k != "confidence"}
    saved = annotations.save(
        project,
        image,
        AnnotationInput(
            revision=2, mutation_id=uuid4(), state="draft", objects=[Box.model_validate(candidate)]
        ),
    )
    assert saved["state"] == "completed" and len(saved["objects"]) == 1


@pytest.mark.parametrize(
    "fault",
    ["class", "names", "dimensions", "nan", "geometry", "nan_geometry", "elapsed", "too_many"],
)
def test_malformed_prediction_rejected_without_writes(assistance, dataset, monkeypatch, fault):
    service, project, image, values, remote = assistance
    original = remote.engine.predict
    before = dataset[3].get(project, image)

    def predict(*args):
        result = original(*args)
        if fault == "class":
            result.detections[0].class_index = 10
        if fault == "names":
            result.names[0] = "wrong"
        if fault == "dimensions":
            result.width = 81
        if fault == "nan":
            result.detections[0].confidence = float("nan")
        if fault == "geometry":
            result.detections[0].width = 1
        if fault == "nan_geometry":
            result.detections[0].width = float("nan")
        if fault == "elapsed":
            result.elapsed_ms = float("inf")
        if fault == "too_many":
            result.detections.extend([result.detections[0]] * 1000)
        return result

    monkeypatch.setattr(remote.engine, "predict", predict)
    with pytest.raises(BusinessError) as error:
        service.generate(project, image, values, threading.Event())
    assert error.value.status == 409
    assert dataset[3].get(project, image) == before


def test_revision_archive_and_cross_project_checks(assistance, dataset):
    service, project, image, values, _ = assistance
    with pytest.raises(BusinessError, match="标注已变化"):
        service.generate(
            project, image, values.model_copy(update={"revision": 0}), threading.Event()
        )
    other = dataset[0].create(ProjectInput(name="other"))
    with pytest.raises(BusinessError):
        service.generate(other.id, image, values, threading.Event())
    with pytest.raises(BusinessError, match="本项目"):
        service.generate(
            project, image, values.model_copy(update={"model_id": uuid4()}), threading.Event()
        )
    dataset[0].archive(project, True)
    with pytest.raises(BusinessError, match="归档"):
        service.generate(project, image, values, threading.Event())


def test_changed_document_during_rpc_drops_candidates(assistance, dataset, monkeypatch):
    service, project, image, values, remote = assistance
    original = remote.engine.predict

    def predict(*args):
        dataset[3].save(
            project,
            image,
            AnnotationInput(revision=1, mutation_id=uuid4(), state="empty", objects=[]),
        )
        return original(*args)

    monkeypatch.setattr(remote.engine, "predict", predict)
    with pytest.raises(BusinessError, match="生成期间标注已变化"):
        service.generate(project, image, values, threading.Event())
    assert dataset[3].get(project, image)["state"] == "empty"


def test_capacity_cancellation_and_image_integrity(assistance):
    service, project, image, values, _ = assistance
    service.slot.acquire()
    try:
        with pytest.raises(BusinessError) as error:
            service.generate(project, image, values, threading.Event())
        assert error.value.status == 429
    finally:
        service.slot.release()
    cancelled = threading.Event()
    cancelled.set()
    with pytest.raises(BusinessError) as error:
        service.generate(project, image, values, cancelled)
    assert error.value.status == 408
    path = service.files.original(image)
    content = path.read_bytes()
    path.write_bytes(content[:-1] + bytes([content[-1] ^ 1]))
    with pytest.raises(BusinessError, match="原图内容"):
        service.generate(project, image, values, threading.Event())


def test_real_http_route_and_input_contract(assistance):
    service, project, image, values, _ = assistance
    app = FastAPI()
    app.include_router(assistance_routes(service))
    app.add_exception_handler(
        BusinessError,
        lambda request, error: JSONResponse({"message": error.message}, status_code=error.status),
    )
    path = f"/api/projects/{project}/images/{image}/annotation/suggestions"
    with TestClient(app) as client:
        response = client.post(path, json=values.model_dump(mode="json"))
        assert response.status_code == 200
        assert response.json()["revision"] == 1
        assert (
            client.post(path, json=values.model_dump(mode="json") | {"replace": True}).status_code
            == 422
        )
        assert (
            client.post(
                path, json=values.model_dump(mode="json") | {"model_id": uuid4().hex}
            ).status_code
            == 404
        )
    for change in (
        {"image_size": 65},
        {"confidence": float("nan")},
        {"device": "cuda:any"},
        {"revision": True},
    ):
        with pytest.raises(ValidationError):
            AssistanceInput.model_validate(values.model_dump() | change)


def test_http_disconnect_cancels_worker_and_releases_slot(assistance, monkeypatch):
    service, project, image, values, _ = assistance
    observed = threading.Event()

    def upload(path, sha, cancelled):
        for _ in range(100):
            if cancelled():
                observed.set()
                raise InterruptedError()
            threading.Event().wait(0.01)
        raise AssertionError("disconnect did not cancel")

    monkeypatch.setattr(service.client, "upload", upload)

    class Disconnected:
        async def is_disconnected(self):
            return True

    endpoint = assistance_routes(service).routes[0].endpoint
    with pytest.raises(BusinessError):
        asyncio.run(endpoint(UUID(project), UUID(image), values, Disconnected()))
    assert observed.is_set()
    assert service.slot.acquire(blocking=False)
    service.slot.release()


def test_float32_image_edge_is_clamped_to_valid_annotation(assistance, monkeypatch):
    service, project, image, values, remote = assistance
    original = remote.engine.predict

    def predict(*args):
        result = original(*args)
        del result.detections[:]
        result.detections.append(
            pb.Detection(class_index=0, confidence=0.9, x=0.6, y=0.7, width=0.4, height=0.3)
        )
        return result

    monkeypatch.setattr(remote.engine, "predict", predict)
    reply = service.generate(project, image, values, threading.Event())
    candidate = {k: v for k, v in reply["candidates"][0].items() if k != "confidence"}
    box = Box.model_validate(candidate)
    assert box.x + box.width <= 1 and box.y + box.height <= 1


def test_active_field_detection_blocks_assistance_before_rpc(assistance, live, monkeypatch):
    service, project, image, values, _ = assistance
    create_session(live)

    def unexpected(*args):
        raise AssertionError("must reject before inference upload")

    monkeypatch.setattr(service.client, "upload", unexpected)
    with pytest.raises(BusinessError, match="现场检测"):
        service.generate(project, image, values, threading.Event())


@pytest.mark.parametrize(
    ("code", "status"),
    [(grpc.StatusCode.RESOURCE_EXHAUSTED, 429), (grpc.StatusCode.UNAVAILABLE, 503)],
)
def test_rpc_failure_preserves_annotations_and_allows_retry(
    assistance, dataset, monkeypatch, code, status
):
    service, project, image, values, _ = assistance
    before = dataset[3].get(project, image)

    class Failure(grpc.RpcError):
        def code(self):
            return code

    original = service.client.upload

    def unavailable(*args):
        raise Failure()

    monkeypatch.setattr(service.client, "upload", unavailable)
    with pytest.raises(BusinessError) as error:
        service.generate(project, image, values, threading.Event())
    assert error.value.status == status
    assert dataset[3].get(project, image) == before
    monkeypatch.setattr(service.client, "upload", original)
    assert service.generate(project, image, values, threading.Event())["revision"] == 1
