"""Image plugin contract, real isolated evaluation, station snapshots and still-image decoding."""

import base64
import io
import os
from uuid import uuid4

import cv2
import numpy as np
import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from ivistek_contracts.v1 import station_pb2 as pb
from ivistek_platform.modules.detection.models import ApplicationInput, PlanInput, StartInput
from ivistek_platform.modules.detection.plugins import Plugins
from ivistek_platform.modules.detection.repository import Repository
from ivistek_platform.modules.detection.routes import detection_routes
from ivistek_platform.modules.detection.scene_process import SceneProcess
from ivistek_platform.modules.detection.service import Detections
from ivistek_platform.modules.projects.models import BusinessError
from ivistek_plugin_sdk import EndContext, Observation, manifest
from ivistek_plugin_sdk.image import ImageInspectionDetails
from ivistek_scene_label import LabelPlugin
from PIL import Image
from pydantic import ValidationError
from test_stations import beat, configuration, source
from test_stations import stations as stations_fixture

stations = stations_fixture


def sample(*, angle=0, center=(690, 620), missing=False, invalid=False):
    image = np.full((1000, 1000, 3), (50, 130, 35) if not invalid else (0, 0, 0), np.uint8)
    if not missing and not invalid:
        corners = cv2.boxPoints((center, (180, 90), angle)).astype(np.int32)
        cv2.fillConvexPoly(image, corners, (245, 245, 245))
    ok, encoded = cv2.imencode(".jpg", image)
    assert ok
    return encoded.tobytes()


@pytest.mark.parametrize(
    "changes,outcome,reason",
    [
        ({}, "pass", "符合"),
        ({"missing": True}, "fail", "漏贴"),
        ({"angle": 28}, "fail", "贴歪"),
        ({"center": (755, 490)}, "fail", "贴偏"),
        ({"invalid": True}, "incomplete", "无法判定"),
    ],
)
def test_label_pixels_not_filenames(changes, outcome, reason):
    scene = LabelPlugin().create({}, ())
    observation = Observation(
        task="image",
        sequence=1,
        detections=(),
        image_base64=base64.b64encode(sample(**changes)).decode(),
    )
    result = scene.evaluate(observation)
    assert result.outcome == outcome and reason in result.message
    ImageInspectionDetails.model_validate(result.details)
    # A missing frame must not inherit the preceding successful label.
    empty = observation.model_copy(
        update={"image_base64": base64.b64encode(sample(missing=True)).decode()}
    )
    assert scene.evaluate(empty).outcome == "fail"


def test_label_bad_config_and_image_are_rejected():
    plugin = LabelPlugin()
    for values in (
        {"unexpected": 1},
        {"angle_tolerance": -1},
        {"allowed": {"x": 0.9, "y": 0.1, "width": 0.2, "height": 0.2}},
    ):
        with pytest.raises(ValidationError):
            plugin.validate(values, ())
    with pytest.raises(ValueError):
        plugin.create({}, ()).evaluate(
            Observation(task="image", sequence=1, detections=(), image_base64="not-base64")
        )
    description = manifest(plugin)
    assert description.api_version == 4
    with pytest.raises(ValidationError):
        description.model_validate(description.model_dump() | {"api_version": 3})


def test_independent_image_plugin_receives_pixels_in_isolated_process(
    tmp_path, monkeypatch, stations
):  # noqa: F811
    # Independent of label rules; verifies the new general SDK input/presentation contract.
    (tmp_path / "pixel_probe.py").write_text(
        """
from ivistek_plugin_sdk import Capabilities, SceneResult
class Plugin:
    id='pixel_probe'
    version='1.0.0'
    api_version=4
    config_version=result_version=1
    name='Pixel probe'
    description='Independent image contract test'
    tasks=('image',)
    capabilities=Capabilities(inputs=('image',),can_complete=True)
    def validate(self, config, categories): return config
    def create(self, config, categories): return self
    def evaluate(self, observation):
        assert observation.task=='image' and observation.image_base64.startswith('/9j/')
        assert observation.detections==()
        return SceneResult(outcome='pass',terminal=True,message='pixels received',counts={},details={'checks':[]})
    def finish(self, context): return {}
    def close(self): pass
""",
        encoding="utf-8",
    )
    distribution = tmp_path / "pixel_probe-1.0.0.dist-info"
    distribution.mkdir()
    (distribution / "METADATA").write_text(
        "Metadata-Version: 2.1\nName: pixel-probe\nVersion: 1.0.0\n"
    )
    (distribution / "entry_points.txt").write_text(
        "[ivistek.scenes]\npixel_probe = pixel_probe:Plugin\n"
    )
    monkeypatch.syspath_prepend(str(tmp_path))
    scene = SceneProcess("pixel_probe", "1.0.0", {}, (), lambda: False)
    try:
        result = scene.evaluate(
            Observation(
                task="image",
                sequence=1,
                detections=(),
                image_base64=base64.b64encode(sample()).decode(),
            )
        )
        assert result.terminal and result.outcome == "pass"
        assert scene.close(EndContext(state="completed", reason="completed")).status == "finished"
    finally:
        scene.close()

    service, identity = stations
    camera = source(kind="image", address="D:/Samples/probe.jpg")
    service.configure(identity.station_id, configuration(sources=[camera]))
    beat(service, identity, 1, detection_protocol=1)
    repository = Repository(service.db, Plugins())
    runtime = Detections(repository, NoModelService(), NoModelService())
    service.detection = runtime
    try:
        app = repository.save(
            ApplicationInput(
                request_id=uuid4(),
                name="Independent image task",
                station_id=identity.station_id,
                plans=[
                    PlanInput(
                        id="probe",
                        name="Probe",
                        inspection_item="probe",
                        source_id=camera.id,
                        plugin_id="pixel_probe",
                    )
                ],
            )
        )
        session = repository.start_session(app["id"], StartInput(request_id=uuid4(), revision=1))
        with service.db.connect() as connection:
            row = repository.require_session(connection, session["id"])
        runtime.prepare(row)
        assert service.frame(
            pb.StationFrame(
                identity=identity,
                revision=1,
                source_id=camera.id.hex,
                session_id=session["id"],
                sequence=1,
                jpeg=sample(),
            )
        )
        with service.db.connect() as connection:
            row = repository.require_session(connection, session["id"])
        assert runtime.evaluate(row)
        result = repository.get_session(session["id"])
        assert result["state"] == "completed" and result["judgment"]["outcome"] == "pass"
    finally:
        runtime.close()


class NoModelService:
    def close(self):
        pass

    def __getattr__(self, name):
        raise AssertionError(f"Image inspection must not call model service: {name}")


def test_image_plans_use_regular_session_records_and_selected_source(stations):  # noqa: F811
    service, identity = stations
    cameras = [
        source(kind="image", name=f"Image {i}", address=f"D:/Samples/{i}.jpg") for i in range(4)
    ]
    service.configure(identity.station_id, configuration(sources=cameras))
    beat(service, identity, 1, detection_protocol=1)
    repository = Repository(service.db, Plugins())
    runtime = Detections(repository, NoModelService(), NoModelService())
    service.detection = runtime
    values = ApplicationInput(
        request_id=uuid4(),
        name="Label inspection",
        station_id=identity.station_id,
        plans=[
            PlanInput(
                id=f"p{i}",
                name=f"Image {i}",
                inspection_item=f"image_{i}",
                source_id=camera.id,
                plugin_id="label_placement",
            )
            for i, camera in enumerate(cameras)
        ],
    )
    app = FastAPI()

    @app.exception_handler(BusinessError)
    async def failure(request, error):
        return JSONResponse({"message": error.message}, status_code=error.status)

    app.include_router(detection_routes(repository, runtime))
    try:
        with TestClient(app) as client:
            response = client.post("/api/detection/apps", json=values.model_dump(mode="json"))
            assert response.status_code == 201, response.text
            application = response.json()
            assert all(
                p["model_id"] == "" and p["task"] == "image" for p in application["config"]["plans"]
            )
            for i, (changes, outcome) in enumerate(
                [
                    ({}, "pass"),
                    ({"missing": True}, "fail"),
                    ({"angle": 28}, "fail"),
                    ({"center": (755, 490)}, "fail"),
                ]
            ):
                selected = StartInput(request_id=uuid4(), revision=1, plan_id=f"p{i}")
                reply = client.post(
                    f"/api/detection/apps/{application['id']}/sessions",
                    json=selected.model_dump(mode="json"),
                )
                assert reply.status_code == 201, reply.text
                session = reply.json()
                assert session["source_id"] == cameras[i].id.hex
                with service.db.connect() as connection:
                    row = repository.require_session(connection, session["id"])
                runtime.prepare(row)
                beat(service, identity, 1, detection_protocol=1)
                packet = pb.StationFrame(
                    identity=identity,
                    revision=1,
                    source_id=cameras[i].id.hex,
                    session_id=session["id"],
                    sequence=1,
                    jpeg=sample(**changes),
                )
                wrong = pb.StationFrame()
                wrong.CopyFrom(packet)
                wrong.source_id = cameras[(i + 1) % 4].id.hex
                assert not runtime.accept(wrong)
                assert service.frame(packet)
                with service.db.connect() as connection:
                    row = repository.require_session(connection, session["id"])
                assert runtime.evaluate(row)
                finished = client.get(f"/api/detection/sessions/{session['id']}").json()
                assert finished["state"] == "completed" and finished["processed"] == 1
                assert (
                    finished["judgment"]["scope"] == "final"
                    and finished["judgment"]["outcome"] == outcome
                )
                assert finished["last_result"]["overlays"]
                evidence = client.get(f"/api/detection/records/{session['id']}/evidence").json()[
                    "items"
                ]
                assert len(evidence) == 1 and evidence[0]["has_image"]
                detail = client.get(
                    f"/api/detection/records/{session['id']}/evidence/{evidence[0]['id']}"
                ).json()["result"]
                assert detail["jpeg_base64"] and detail["source_id"] == cameras[i].id.hex
                assert detail["scene"]["outcome"] == outcome
                runtime.finalize_inactive()
            assert client.post("/api/detection/image-demo", json={}).status_code == 404
    finally:
        runtime.close()


def test_image_plan_rejects_model_binding_and_detection_plan_requires_model(stations):  # noqa: F811
    service, identity = stations
    camera = source(kind="image", address="D:/Samples/test.jpg")
    service.configure(identity.station_id, configuration(sources=[camera]))
    repository = Repository(service.db, Plugins())
    for plugin_id, model_id in [("label_placement", uuid4()), ("object_detection", None)]:
        values = ApplicationInput(
            request_id=uuid4(),
            name="Invalid",
            station_id=identity.station_id,
            plans=[
                PlanInput(
                    id="p",
                    name="Plan",
                    inspection_item="check",
                    source_id=camera.id,
                    plugin_id=plugin_id,
                    model_id=model_id,
                )
            ],
        )
        with pytest.raises(BusinessError):
            repository.save(values)


def test_still_image_decoder_unicode_path_and_cleanup(root, tmp_path):
    import subprocess
    import sys
    from concurrent.futures import ThreadPoolExecutor

    sys.path.insert(0, str(root / "station/src"))
    try:
        from ivistek_station.agent import valid_assignment
        from ivistek_station.capture_transport import read_packet

        camera = source(kind="image", address=str(tmp_path / "图片样本.png"), preview_width=640)
        Image.open(io.BytesIO(sample())).save(camera.address)
        assignment = pb.StationAssignment(
            protocol_major=1,
            preview_lease_seconds=5,
            sources=[
                pb.VideoSource(
                    **camera.model_dump(mode="json", exclude={"id", "password"}), id=camera.id.hex
                )
            ],
        )
        assert valid_assignment(assignment)
        binary = (
            root / "station/.venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        )
        process = subprocess.Popen(
            [str(binary), "-m", "ivistek_station.capture_worker"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
        try:
            assert process.stdin and process.stdout
            config = camera.model_dump(mode="json") | {
                "password": "",
                "consumers": {"snapshot": True},
            }
            import json

            process.stdin.write((json.dumps(config) + "\n").encode())
            process.stdin.flush()

            def receive():
                while packet := read_packet(process.stdout):
                    if packet[1]:
                        return packet
                    if packet[0]["state"] == "error":
                        raise AssertionError(packet[0])

            with ThreadPoolExecutor(1) as pool:
                future = pool.submit(receive)
                try:
                    metadata, jpeg = future.result(timeout=15)
                    assert metadata["state"] == "live"
                    assert Image.open(io.BytesIO(jpeg)).size == (640, 640)
                finally:
                    process.kill()
                    process.wait(timeout=5)
        finally:
            if process.poll() is None:
                process.kill()
            process.wait(timeout=5)
            if process.stdin:
                process.stdin.close()
            if process.stdout:
                process.stdout.close()
    finally:
        sys.path.remove(str(root / "station/src"))
