"""Live detection lifecycle, frozen bindings, cancellation, RPC and scene boundaries."""

import io
import os
import shutil
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4

import psutil
import pytest
from conftest import free_port
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from ivistek_contracts.v1 import inference_pb2 as inference_pb
from ivistek_contracts.v1 import station_pb2 as pb
from ivistek_contracts.v1.station_pb2_grpc import add_StationGatewayServicer_to_server
from ivistek_platform.modules.detection.models import ApplicationInput, PlanInput, StartInput
from ivistek_platform.modules.detection.plugins import Plugins
from ivistek_platform.modules.detection.repository import Repository
from ivistek_platform.modules.detection.routes import detection_routes
from ivistek_platform.modules.detection.scene_process import SceneProcess
from ivistek_platform.modules.detection.service import Detections, InputFrame
from ivistek_platform.modules.projects.models import BusinessError, CategoryInput
from ivistek_platform.modules.stations.models import SourceInput, StationConfigInput
from ivistek_platform.modules.stations.rpc import Gateway
from ivistek_platform.modules.stations.service import Stations
from ivistek_plugin_sdk import Category, ObjectDetection, Observation
from ivistek_runtime.health import serve
from test_stations import wait_until
from test_validation import dataset as dataset_fixture
from test_validation import evaluation as evaluation_fixture
from test_validation import inference as inference_fixture
from test_validation import services as services_fixture
from test_validation import trainer as trainer_fixture
from test_validation import training as training_fixture

dataset, evaluation, inference = dataset_fixture, evaluation_fixture, inference_fixture
services, trainer, training = services_fixture, trainer_fixture, training_fixture


@pytest.fixture
def live(evaluation, monkeypatch):
    validation, project, options, remote = evaluation
    monkeypatch.setattr(
        remote, "Info", lambda request, context: inference_pb.InferenceInfo(installed=True)
    )
    stations = Stations(validation.db)
    identity = pb.StationIdentity(
        station_id="station-detection", registration_key="d" * 64, boot_id=uuid4().hex
    )
    heartbeat = pb.StationHeartbeat(identity=identity, protocol_major=1, detection_protocol=1)
    stations.heartbeat(heartbeat)
    source = SourceInput(id=uuid4(), name="camera", kind="file", address="C:/video.mp4")
    stations.configure(
        identity.station_id,
        StationConfigInput(revision=0, request_id=uuid4(), name="工位", sources=[source]),
    )
    heartbeat.applied_revision = 1
    stations.heartbeat(heartbeat)
    repository = Repository(validation.db, Plugins())
    runtime = Detections(repository, validation.training, validation.client)
    stations.detection = runtime
    values = ApplicationInput(
        request_id=uuid4(),
        name="现场检测",
        plans=[
            PlanInput(
                project_id=project.id,
                source_id=source.id,
                id="default",
                name="Default",
                inspection_item="default",
                model_id=options.model_id,
                image_size=64,
            )
        ],
        station_id=identity.station_id,
        duration_seconds=60,
    )
    try:
        yield repository, runtime, stations, heartbeat, values
    finally:
        runtime.close()


def create_session(live):
    repository, runtime, _, _, values = live
    app = repository.save(values)
    session = repository.start_session(app["id"], StartInput(request_id=uuid4(), revision=1))
    with repository.db.connect() as connection:
        row = repository.require_session(connection, session["id"])
    runtime.prepare(row)
    with repository.db.connect() as connection:
        return app, repository.require_session(connection, session["id"])


def publish(live, row, sequence=1):
    from PIL import Image

    _, _, stations, heartbeat, _ = live
    content = io.BytesIO()
    with Image.new("RGB", (80, 60), "green") as image:
        image.save(content, format="JPEG")
    return stations.frame(
        pb.StationFrame(
            identity=heartbeat.identity,
            source_id=row["source_id"],
            revision=row["station_revision"],
            session_id=row["id"],
            sequence=sequence,
            jpeg=content.getvalue(),
        )
    )


def test_application_revision_idempotency_and_session_exclusivity(live):
    repository, _, _, _, values = live
    app = repository.save(values)
    assert repository.save(values)["id"] == app["id"]
    with pytest.raises(BusinessError):
        repository.save(values.model_copy(update={"name": "different"}))
    with pytest.raises(BusinessError):
        repository.save(
            values.model_copy(
                update={
                    "request_id": uuid4(),
                    "plans": [values.plans[0].model_copy(update={"model_id": uuid4()})],
                }
            )
        )
    updated = values.model_copy(
        update={
            "request_id": uuid4(),
            "revision": 1,
            "plans": [values.plans[0].model_copy(update={"confidence": 0.5})],
        }
    )
    assert repository.save(updated, app["id"])["revision"] == 2
    with pytest.raises(BusinessError):
        repository.save(updated.model_copy(update={"request_id": uuid4()}), app["id"])
    options = StartInput(request_id=uuid4(), revision=2)
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda _: repository.start_session(app["id"], options), range(2)))
    assert results[0]["id"] == results[1]["id"]
    assert repository.sessions(app["id"], 1)["total"] == 1
    with pytest.raises(BusinessError, match="已有检测"):
        repository.start_session(app["id"], options.model_copy(update={"request_id": uuid4()}))
    with pytest.raises(BusinessError, match="先停止"):
        repository.delete(app["id"], 2)
    repository.finish(results[0]["id"], "stopped")
    assert repository.start_session(app["id"], options)["state"] == "stopped"
    repository.delete(app["id"], 2)
    assert repository.list_apps(1)["total"] == 0
    assert repository.get_session(results[0]["id"])["state"] == "stopped"


def test_real_inference_rpc_maps_frozen_categories_and_exact_frame(live, dataset, monkeypatch):
    repository, runtime, stations, heartbeat, values = live
    app, row = create_session(live)
    assignment = stations.heartbeat(heartbeat)
    assert not assignment.preview_sources
    assert assignment.detection_captures[0].session_id == row["id"]
    assert assignment.detection_captures[0].width == 1280
    projects, project, _, _, _, category, *_ = dataset
    projects.save_category(project.id, CategoryInput(name="renamed", color="#000000"), category.id)
    assert publish(live, row)
    assert not publish(live, row)
    assert runtime.evaluate(row)
    result = runtime.latest(row["id"])
    assert result["session_id"] == row["id"] and result["sequence"] == 1
    assert result["scene"]["counts"] == {category.id: 2}
    assert result["scene"]["outcome"] == "pass"
    assert result["jpeg_base64"]
    assert repository.get_session(row["id"])["context"]["categories"][0]["name"] == "valve"
    assert not runtime.evaluate(row)
    for seq in range(2, 102):
        assert publish(live, row, seq)
    assert len(runtime.inputs) == 1
    assert runtime.evaluate(row)
    assert runtime.latest(row["id"])["sequence"] == 101
    assert repository.get_session(row["id"])["processed"] == 2
    predict = runtime.client.predict_bytes

    def no_detections(*args, **kwargs):
        result = predict(*args, **kwargs)
        result.ClearField("detections")
        return result

    monkeypatch.setattr(runtime.client, "predict_bytes", no_detections)
    assert publish(live, row, 102)
    assert runtime.evaluate(row)
    retained = runtime.latest(row["id"])
    assert retained["detections"] == []
    assert retained["scene"]["counts"] == {category.id: 2}
    assert retained["plugin_result_version"] == 3
    assert repository.get_session(row["id"])["last_result"]["scene"]["counts"] == {category.id: 2}
    with runtime.lock:
        current = runtime.outputs[row["id"]]
        runtime.outputs[row["id"]] = type(current)(
            InputFrame(current.frame.jpeg, 101, time.monotonic() - 9), current.data
        )
    assert runtime.latest(row["id"]) is None
    assert (
        repository.get(app["id"])["config"]["plans"][0]["model_id"] == values.plans[0].model_id.hex
    )


@pytest.mark.parametrize("mode", ["until_decision", "continuous"])
def test_assembly_completes_and_releases_station_with_persisted_verdict(live, mode):
    repository, runtime, stations, heartbeat, values = live
    category = repository.model_categories(
        values.plans[0].project_id.hex, values.plans[0].model_id.hex
    )[0]
    config = {
        "mode": mode,
        "parts": [
            {
                "id": "valve",
                "name": "阀体",
                "category_id": category["id"],
                "box": [0.1, 0.2, 0.3, 0.4],
            }
        ],
        "steps": [{"id": "check", "name": "阀体安装", "required": ["valve"]}],
    }
    assembly_values = values.model_copy(
        update={
            "plans": [
                values.plans[0].model_copy(
                    update={"plugin_id": "brake_valve", "plugin_config": config}
                )
            ]
        }
    )
    app, row = create_session((*live[:4], assembly_values))
    for sequence in range(1, 4):
        assert publish(live, row, sequence)
        assert runtime.evaluate(row)
    finished = repository.get_session(row["id"])
    if mode == "continuous":
        assert finished["state"] == "running"
        assert runtime.latest(row["id"])["judgment"] == {
            "version": 1,
            "scope": "current",
            "outcome": "pass",
        }
        assert stations.heartbeat(heartbeat).detection_captures
        repository.finish(row["id"], "stopped", "stop continuous inspection")
        runtime.monitor_once()
        stopped = repository.get_session(row["id"])
        assert stopped["judgment"] == {"version": 1, "scope": "historical", "outcome": "pass"}
        assert not runtime.scenes and runtime.latest(row["id"]) is None
        assert not stations.heartbeat(heartbeat).detection_captures
        newer = repository.start_session(app["id"], StartInput(revision=1, request_id=uuid4()))
        assert newer["last_result"] == {} and newer["judgment"]["scope"] == "none"
        return
    assert finished["state"] == "completed"
    assert finished["last_result"]["scene"]["outcome"] == "pass"
    assert finished["last_result"]["scene"]["terminal"]
    assert not stations.heartbeat(heartbeat).detection_captures
    assert not publish(live, row, 4)
    runtime.monitor_once()
    assert not runtime.scenes and runtime.latest(row["id"]) is None
    repository.finish(row["id"], "stopped", "late stop")
    assert repository.get_session(row["id"])["state"] == "completed"
    newer = repository.start_session(app["id"], StartInput(revision=1, request_id=uuid4()))
    assert newer["id"] != row["id"] and newer["last_result"] == {}


def test_stale_inference_does_not_reach_stateful_plugin(live, monkeypatch):
    repository, runtime, _, _, _ = live
    _, row = create_session(live)
    assert publish(live, row)
    original = runtime.client.predict_bytes

    def delayed(*args):
        prediction = original(*args)
        # Age the same frame while the predictor owns it; avoid a wall-clock sleep.
        frame = runtime.inputs[row["id"]]
        object.__setattr__(frame, "received", time.monotonic() - 7)
        return prediction

    monkeypatch.setattr(runtime.client, "predict_bytes", delayed)
    monkeypatch.setattr(
        runtime.scenes[row["id"]], "evaluate", lambda _: pytest.fail("stale frame reached plugin")
    )
    assert runtime.evaluate(row)
    assert repository.get_session(row["id"])["processed"] == 0


def test_stopped_session_cannot_publish_inflight_result_or_receive_late_frames(live, monkeypatch):
    repository, runtime, _, _, _ = live
    _, row = create_session(live)
    assert publish(live, row)
    original = runtime.client.predict_bytes
    entered, release = threading.Event(), threading.Event()

    def delayed(*args):
        result = original(*args)
        entered.set()
        release.wait(5)
        return result

    monkeypatch.setattr(runtime.client, "predict_bytes", delayed)
    with ThreadPoolExecutor(1) as pool:
        future = pool.submit(runtime.evaluate, row)
        try:
            assert entered.wait(5)
            repository.finish(row["id"], "stopped")
        finally:
            release.set()
        future.result(5)
    assert not runtime.latest(row["id"])
    assert not publish(live, row, 2)
    assert repository.get_session(row["id"])["processed"] == 0


@pytest.mark.parametrize(
    "change", ["revision", "offline", "boot", "disabled", "expired", "no_frames"]
)
def test_invalidated_sessions_hide_results_and_release_capture(live, change):
    repository, runtime, stations, heartbeat, _ = live
    _, row = create_session(live)
    assert publish(live, row)
    runtime.evaluate(row)
    with repository.db.connect(write=True) as connection:
        if change == "revision":
            connection.execute("UPDATE stations SET revision=revision+1")
        elif change == "offline":
            connection.execute("UPDATE stations SET last_seen=0")
        elif change == "boot":
            connection.execute("UPDATE stations SET boot_id=?", (uuid4().hex,))
        elif change == "disabled":
            connection.execute("UPDATE stations SET enabled=0")
        elif change == "expired":
            connection.execute("UPDATE detection_sessions SET expires_at=0")
        else:
            with runtime.lock:
                frame = runtime.inputs[row["id"]]
                runtime.inputs[row["id"]] = InputFrame(
                    frame.jpeg, frame.sequence, time.monotonic() - 26
                )
    runtime.monitor_once()
    assert repository.get_session(row["id"])["state"] in {"stopped", "failed"}
    assert runtime.latest(row["id"]) is None
    if change != "boot":
        assert not stations.heartbeat(heartbeat).detection_captures


def test_model_class_mismatch_fails_without_false_readiness(live, monkeypatch):
    repository, runtime, _, _, values = live
    monkeypatch.setattr(
        runtime.client,
        "predict_bytes",
        lambda *args: inference_pb.Prediction(names=["wrong"], width=80, height=60),
    )
    runtime.start()
    app = repository.save(values)
    run = repository.start_session(app["id"], StartInput(request_id=uuid4(), revision=1))
    wait_until(lambda: repository.get_session(run["id"])["state"] == "waiting")
    with repository.db.connect() as connection:
        row = repository.require_session(connection, run["id"])
    publish(live, row)
    wait_until(lambda: repository.get_session(run["id"])["state"] == "failed")
    assert runtime.latest(run["id"]) is None
    assert repository.get_session(run["id"])["processed"] == 0


def test_restart_does_not_restart_equipment_automatically(live):
    repository, runtime, stations, heartbeat, _ = live
    _, row = create_session(live)
    runtime.start()
    assert repository.get_session(row["id"])["state"] == "failed"
    assert not stations.heartbeat(heartbeat).detection_captures


def test_plugin_contract_rejects_unknown_configuration_and_incompatible_task():
    plugin = Plugins().get("object_detection", "1.3.0")
    categories = (Category(id="a", name="valve", color="#3366ff", class_index=0),)
    with pytest.raises(ValueError):
        plugin.validate({"unknown": True}, categories)
    with pytest.raises(BusinessError):
        Plugins().get("object_detection", "2.0.0")
    scene = plugin.create({}, categories)
    with pytest.raises(ValueError):
        scene.evaluate(Observation(task="segment", sequence=1, detections=()))
    detection = ObjectDetection(
        category_id="a", confidence=0.9, x=0.1, y=0.1, width=0.2, height=0.2
    )
    result = scene.evaluate(
        Observation(task="detect", sequence=1, detections=(detection,), truncated=True)
    )
    assert result.outcome == "pass"
    assert scene.evaluate(Observation(task="detect", sequence=2, detections=())).counts == {"a": 1}


def test_plugin_end_receipt_persists_without_turning_stop_into_success(live):
    repository, runtime, _, _, _ = live
    _, row = create_session(live)
    repository.finish(row["id"], "stopped", "replaced", reason="replaced")
    runtime.monitor_once()
    result = repository.get_session(row["id"])
    assert result["state"] == "stopped" and result["end_reason"] == "replaced"
    assert result["plugin_end"]["status"] == "finished"
    assert result["last_result"] == {} and runtime.latest(row["id"]) is None
    runtime.monitor_once()
    assert repository.get_session(row["id"])["plugin_end"] == result["plugin_end"]


def test_stop_before_plugin_creation_is_recorded_and_legacy_contract_requires_resave(live):
    repository, runtime, _, _, values = live
    app = repository.save(values)
    session = repository.start_session(app["id"], StartInput(request_id=uuid4(), revision=1))
    repository.finish(session["id"], "stopped")
    runtime.monitor_once()
    assert repository.get_session(session["id"])["plugin_end"]["status"] == "not_created"
    with repository.db.connect(write=True) as connection:
        import json

        config = app["config"].copy()
        config["plans"][0].pop("plugin_contract")
        connection.execute(
            "UPDATE detection_apps SET config_json=? WHERE id=?", (json.dumps(config), app["id"])
        )
    with pytest.raises(BusinessError, match="重新核对"):
        repository.start_session(app["id"], StartInput(request_id=uuid4(), revision=1))


def test_http_application_lifecycle_and_invalid_input(live):
    repository, runtime, _, _, values = live
    app = FastAPI()
    app.include_router(detection_routes(repository, runtime))

    @app.exception_handler(BusinessError)
    async def business(request: Request, error: BusinessError):
        return JSONResponse({"message": error.message}, status_code=error.status)

    with TestClient(app) as client:
        assert {item["id"] for item in client.get("/api/detection/plugins").json()} >= {
            "object_detection",
            "brake_valve",
        }
        response = client.post("/api/detection/apps", json=values.model_dump(mode="json"))
        assert response.status_code == 201
        application = response.json()
        path = f"/api/detection/apps/{application['id']}"
        resolved = client.post(f"{path}/resolve", json={"revision": 1, "plan_id": "default"})
        assert (
            resolved.status_code == 200
            and resolved.json()["model_id"] == values.plans[0].model_id.hex
        )
        assert repository.sessions(application["id"], 1)["total"] == 0
        assert (
            client.post(f"{path}/resolve", json={"revision": 2, "plan_id": "default"}).status_code
            == 409
        )
        assert (
            client.post(
                f"{path}/resolve", json={"revision": 1, "inspection_item": "missing"}
            ).status_code
            == 422
        )
        assert (
            client.post(
                f"{path}/resolve",
                json={"revision": 1, "plan_id": "default", "inspection_item": "default"},
            ).status_code
            == 422
        )
        options = {"request_id": uuid4().hex, "revision": 1}
        run = client.post(f"{path}/sessions", json=options).json()
        assert client.request("DELETE", path, json={"revision": 1}).status_code == 409
        assert client.post(f"/api/detection/sessions/{run['id']}/stop").status_code == 200
        latest = client.get(f"/api/detection/sessions/{run['id']}/latest")
        assert latest.json() is None and latest.headers["cache-control"] == "no-store"
        assert client.request("DELETE", path, json={"revision": 1}).status_code == 204
        assert client.get(path).status_code == 404
        assert client.get("/api/detection/apps?page=0").status_code == 422


def test_independent_station_captures_for_detection_without_preview(live, node, root, tmp_path):
    repository, runtime, stations, _, values = live
    binary = root / "station/.venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    video = tmp_path / "live.avi"
    subprocess.run(
        [
            str(binary),
            "-c",
            "import cv2,numpy as np,sys; w=cv2.VideoWriter(sys.argv[1],cv2.VideoWriter_fourcc(*'MJPG'),10,(80,60)); [w.write(np.full((60,80,3),i*3,np.uint8)) for i in range(80)]; w.release()",
            str(video),
        ],
        check=True,
        timeout=15,
    )
    gateway_node = node.model_copy(
        update={
            "service_id": "platform-gateway",
            "data_dir": tmp_path / "gateway",
            "endpoint": node.endpoint.model_copy(update={"address": f"127.0.0.1:{free_port()}"}),
        }
    )
    config = tmp_path / "station.toml"
    capture_root = tmp_path / "capture-station"
    config.write_text(
        f'[nodes.station]\nservice_id="station-real"\ndata_dir="{capture_root.as_posix()}"\n[nodes.station.endpoint]\naddress="127.0.0.1:{free_port()}"\n[remotes.platform]\nservice_id="platform-gateway"\n[remotes.platform.endpoint]\naddress="{gateway_node.endpoint.address}"\n',
        encoding="utf-8",
    )
    runtime.start()
    with serve(
        "platform",
        gateway_node,
        lambda server: add_StationGatewayServicer_to_server(
            Gateway(stations, gateway_node), server
        ),
    ):
        process = subprocess.Popen(
            [str(binary), "-m", "ivistek_station", "--config", str(config)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        children = []
        try:
            wait_until(lambda: stations.list(1)["total"] == 2)
            source = SourceInput(id=uuid4(), name="现场视频", kind="file", address=str(video))
            stations.configure(
                "station-real",
                StationConfigInput(revision=0, request_id=uuid4(), name="real", sources=[source]),
            )
            wait_until(lambda: stations.get("station-real")["applied_revision"] == 1)
            app = repository.save(
                values.model_copy(
                    update={
                        "station_id": "station-real",
                        "plans": [values.plans[0].model_copy(update={"source_id": source.id})],
                    }
                )
            )
            run = repository.start_session(app["id"], StartInput(request_id=uuid4(), revision=1))
            result = wait_until(lambda: runtime.latest(run["id"]))
            assert result["scene"]["outcome"] == "pass"
            assert not stations.previews.wanted("station-real")
            children = [
                child
                for child in psutil.Process(process.pid).children(recursive=True)
                if "ivistek_station.capture_worker" in child.cmdline()
            ]
            assert children
            # Detection demand is independent of a browser preview lease and persists beyond 5s.
            sequence = result["sequence"]
            wait_until(
                lambda: (current := runtime.latest(run["id"]))
                and current["sequence"] >= sequence + 18
            )
            repository.finish(run["id"], "stopped")
            assert runtime.latest(run["id"]) is None
            wait_until(lambda: not list((capture_root / "capture").iterdir()))
            wait_until(lambda: all(not child.is_running() for child in children), seconds=8)
        finally:
            children.extend(psutil.Process(process.pid).children(recursive=True))
            process.terminate()
            process.wait(timeout=10)
            wait_until(lambda: all(not child.is_running() for child in children), seconds=10)


def hanging_plugin_worker(pipe):
    pipe.recv_bytes()
    pipe.send_bytes(b'{"ready":true}')
    pipe.recv_bytes()
    time.sleep(60)


def crashing_plugin_worker(pipe):
    pipe.recv_bytes()
    pipe.send_bytes(b'{"ready":true}')
    pipe.recv_bytes()
    os._exit(2)


@pytest.mark.parametrize("worker", [hanging_plugin_worker, crashing_plugin_worker])
def test_plugin_hang_or_crash_is_bounded_and_process_is_reaped(monkeypatch, worker):
    monkeypatch.setattr("ivistek_platform.modules.detection.scene_process.worker", worker)
    category = Category(id="a", name="valve", color="#3366ff", class_index=0)
    scene = SceneProcess("object_detection", "1.3.0", {}, (category,), lambda: False)
    child = psutil.Process(scene.process.pid)
    try:
        started = time.monotonic()
        with pytest.raises((ValueError, OSError, EOFError)):
            scene.evaluate(Observation(task="detect", sequence=1, detections=()))
        assert time.monotonic() - started < 4
    finally:
        scene.close()
        scene.close()
    assert not child.is_running()


@pytest.mark.skipif(
    os.environ.get("IVISTEK_REAL_DETECTION") != "1",
    reason="Opt-in real training, inference and station flow",
)
def test_real_yolo_model_with_independent_station(training, inference, node, root, tmp_path):
    from test_training import test_real_training_roundtrip as train_model

    # Use a local font on Windows so this transport test does not depend on a font CDN.
    font = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts/arial.ttf"
    if font.is_file():
        cache = training[1].store.root / "engine-config/Ultralytics"
        cache.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(font, cache / "Arial.ttf")
    train_model(training)
    platform, _, project, _ = training
    model = platform.models(project.id, 1)["items"][0]
    _, client = inference
    stations = Stations(platform.db)
    identity = pb.StationIdentity(
        station_id="station-placeholder", registration_key="f" * 64, boot_id=uuid4().hex
    )
    heartbeat = pb.StationHeartbeat(identity=identity, protocol_major=1, detection_protocol=1)
    stations.heartbeat(heartbeat)
    repository = Repository(platform.db, Plugins())
    runtime = Detections(repository, platform, client)
    stations.detection = runtime
    values = ApplicationInput(
        request_id=uuid4(),
        name="YOLO26 real detection",
        plans=[
            PlanInput(
                project_id=project.id,
                source_id=uuid4(),
                id="default",
                name="Default",
                inspection_item="default",
                model_id=model["id"],
                image_size=64,
            )
        ],
        station_id=identity.station_id,
        duration_seconds=120,
    )
    try:
        test_independent_station_captures_for_detection_without_preview(
            (repository, runtime, stations, heartbeat, values), node, root, tmp_path
        )
    finally:
        runtime.close()
