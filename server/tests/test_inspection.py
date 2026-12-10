"""Session isolation, physical-device RPC boundaries and field configuration."""

import base64
import json
import os
import secrets
import shutil
import sqlite3
import subprocess
import time
from contextlib import closing, contextmanager
from io import BytesIO
from uuid import uuid4

import grpc
import pytest
from conftest import free_port, sign_in_owner
from fastapi.testclient import TestClient
from ivistek_contracts.v1 import inspection_pb2 as pb
from ivistek_contracts.v1 import inspection_pb2_grpc as rpc
from ivistek_inspection_rules import Box, Condition, Definition, Rect, Rule, evaluate
from ivistek_platform.app import create_app
from ivistek_platform.infrastructure import database as schema
from ivistek_platform.modules.inspection.catalog import AppDraft, Setup
from ivistek_platform.modules.inspection.execution import Predictor
from ivistek_platform.modules.projects.models import BusinessError, ProjectInput
from ivistek_platform.modules.projects.repository import Projects
from ivistek_platform.modules.projects.transfers import ProjectTransfers
from ivistek_runtime.config import Deployment, Endpoint, Remote
from PIL import Image, ImageDraw
from pydantic import ValidationError
from test_datasets import create as create_dataset
from test_project_transfers import exported, import_package
from test_training import finish as finish_training
from test_training import options as training_options
from test_validation import dataset as dataset_fixture
from test_validation import evaluation as evaluation_fixture
from test_validation import inference as inference_fixture
from test_validation import services as services
from test_validation import trainer as trainer
from test_validation import training as training_fixture

evaluation = evaluation_fixture
inference = inference_fixture
dataset = dataset_fixture
training = training_fixture


def test_latched_alternative_and_independent_stateless_count():
    model = uuid4().hex
    c = Condition(reason="零件就位", model_id=model, category="insert", region="工装")
    alt = c.model_copy(update={"reason": "盖板就位", "category": "cover"})
    rule = Rule(name="装配", hold=True, conditions=[c, alt])
    latest = Rule(
        name="此帧两件",
        conditions=[c.model_copy(update={"category": "cover", "operator": "eq", "expected": 2})],
    )
    definition = Definition(name="装配模板", mode="continuous", rules=[rule, latest])
    regions = {"工装": Rect(x=0, y=0, width=0.7, height=0.9)}
    b = Box(x=0.1, y=0.1, width=0.1, height=0.1, confidence=0.9, model_id=model, category="cover")
    outside = b.model_copy(update={"x": 0.9})
    first = evaluate(definition, regions, [b, b, outside], [], 1)
    assert [i.passed for i in first] == [True, True]
    assert [o.passed for o in first[0].observations] == [False, True]
    second = evaluate(definition, regions, [], first, 2)
    assert [(i.passed, i.frame) for i in second] == [(True, 1), (False, 2)]
    assert not evaluate(definition, regions, [], [], 1)[0].passed
    with pytest.raises(ValidationError):
        Definition(name="单帧", mode="single", rules=[rule])


def test_kit_counts_simultaneous_parts_and_isolates_cycles():
    model = uuid4().hex
    graph = {
        "nodes": [
            {"kind": "input", "id": "i", "name": "输入"},
            {"kind": "detect", "id": "d", "name": "检测", "model_id": model},
            {
                "kind": "kit",
                "id": "k",
                "name": "齐套",
                "parts": [
                    {"category": "cap", "expected": 2},
                    {"category": "spring", "expected": 1},
                ],
            },
            {"kind": "output", "id": "o", "name": "结果"},
        ],
        "edges": [
            {"source": "i", "target": "d"},
            {"source": "d", "target": "k"},
            {"source": "k", "target": "o"},
        ],
    }
    definition = Definition.model_validate(
        {"name": "装配", "mode": "continuous", "workflow": graph}
    )
    assert definition.workflow and not definition.workflow.issues("continuous")
    cap = Box(x=0.1, y=0.1, width=0.1, height=0.1, model_id=model, category="cap", confidence=0.8)
    spring = cap.model_copy(update={"category": "spring"})
    low = cap.model_copy(update={"confidence": 0.1})
    first = evaluate(definition, {}, [cap, low], [], 1)
    partial = evaluate(definition, {}, [cap, spring], first, 2)
    assert not partial[-1].passed and [o.actual for o in partial[0].observations] == [1, 1]
    full = evaluate(definition, {}, [cap, cap], partial, 3)
    assert full[-1].passed and [o.actual for o in full[0].observations] == [2, 1]
    assert evaluate(definition, {}, [], full, 4)[0].frame == 3
    assert not evaluate(definition, {}, [cap, cap], [], 1)[-1].passed
    assert not evaluate(definition.model_copy(update={"mode": "single"}), {}, [cap, cap], full, 1)[
        -1
    ].passed


def png():
    with BytesIO() as image:
        Image.new("RGB", (80, 60), "white").save(image, "PNG")
        return image.getvalue()


def label_image(dx=0, dy=0, *, present=True, size=(320, 240)):
    with Image.new("RGB", size, "#353a3f") as image, BytesIO() as data:
        if present:
            draw = ImageDraw.Draw(image)
            x, y = 84 + dx, 64 + dy
            draw.rectangle((x, y, x + 87, y + 63), fill="#e8eadf")
            draw.rectangle((x + 8, y + 9, x + 24, y + 43), fill="#184679")
            draw.polygon([(x + 34, y + 13), (x + 73, y + 20), (x + 46, y + 46)], fill="#21272b")
            draw.line((x + 7, y + 54, x + 79, y + 54), fill="#333333", width=3)
        image.save(data, "PNG")
        return data.getvalue()


def test_incomplete_workflows_round_trip_but_cannot_run_or_replace_a_release(node):
    cfg = Deployment(
        nodes={"platform": node},
        remotes={
            role: Remote(service_id=role, endpoint=Endpoint(address=f"127.0.0.1:{free_port()}"))
            for role in ("trainer", "inference")
        },
    )
    path = "/api/inspection"
    with TestClient(
        create_app(cfg), base_url="http://127.0.0.1", client=("127.0.0.1", 51000)
    ) as web:
        sign_in_owner(web)
        graph = {"version": 1, "nodes": [], "edges": []}
        definition = {"name": "从零搭建", "mode": "single", "workflow": graph}
        body = {"definition": definition}
        created = web.post(path + "/templates", json=body)
        created.raise_for_status()
        template = path + "/templates/" + created.json()["id"]
        assert web.get(path).json()["templates"][0]["definition"]["workflow"] == graph
        assert len(web.post(path + "/workflow-check", json=definition).json()) == 2
        assert web.post(path + "/previews", json=body).status_code == 422
        sample = web.post(
            path + "/reference-sample",
            params={"x": 0.25, "y": 0.25, "width": 0.3, "height": 0.3},
            content=label_image(),
        ).json()
        graph["nodes"] = [
            {"id": "in", "kind": "input", "name": "图像"},
            {
                "id": "ref",
                "kind": "reference",
                "name": "贴标",
                "x": 150.5,
                "y": 80,
                "sample": sample,
            },
            {"id": "out", "kind": "output", "name": "结果"},
        ]
        graph["edges"] = [{"source": "in", "target": "ref"}]
        web.put(template, json=body | {"revision": 1}).raise_for_status()
        assert web.put(template, json=body | {"revision": 1}).status_code == 409
        stored = web.get(path).json()["templates"][0]
        assert (
            stored["revision"] == 2 and stored["definition"]["workflow"]["edges"] == graph["edges"]
        )
        assert stored["definition"]["workflow"]["nodes"][1]["x"] == 150.5
        assert {i["node"] for i in web.post(path + "/workflow-check", json=definition).json()} == {
            "out",
            "ref",
        }
        dev = web.post(path + "/devices", json={"name": "测试台"}).json()["id"]
        device = path + "/devices/" + dev
        camera = web.post(device + "/cameras", json={"name": "相机", "source": "0"}).json()["id"]
        draft = {"name": "检测", "camera_id": camera, **body}
        app = device + "/apps/" + web.post(device + "/apps", json={"draft": draft}).json()["id"]
        assert web.post(app + "/publish", json={"revision": 1}).status_code == 422
        graph["edges"].append({"source": "ref", "target": "out"})
        assert web.post(path + "/workflow-check", json=definition).json() == []
        web.put(app, json={"draft": draft, "revision": 1}).raise_for_status()
        assert web.post(app + "/publish", json={"revision": 2}).json() == {"published": 2}
        graph["edges"].append({"source": "out", "target": "ref"})
        issues = web.post(path + "/workflow-check", json=definition).json()
        assert any("循环" in issue["message"] for issue in issues)
        assert any(issue["node"] == "ref" and "不匹配" in issue["message"] for issue in issues)
        web.put(app, json={"draft": draft, "revision": 2}).raise_for_status()
        assert web.post(path + "/previews", json=body).status_code == 422
        assert web.post(app + "/publish", json={"revision": 3}).status_code == 422
        assert web.get(path).json()["devices"][0]["applications"][0]["published"] == 2
        graph["edges"].append({"source": "missing", "target": "out"})
        assert web.put(template, json=body | {"revision": 2}).status_code == 422


def test_workspace_migration_preserves_an_installed_device_and_its_history(tmp_path, monkeypatch):
    db = schema.Database(tmp_path / "platform.sqlite3")
    with monkeypatch.context() as patch:
        patch.setattr(schema, "MIGRATIONS", tuple(m for m in schema.MIGRATIONS if m[0] <= 41))
        db.migrate()
    with db.connect(write=True) as conn:
        conn.execute("INSERT INTO workspaces VALUES('factory','现场空间')")
    project = Projects(db).create(ProjectInput(name="旧项目"), "factory").id
    app, device, camera, template, piece = (uuid4().hex for _ in range(5))
    definition = Definition(
        name="旧模板",
        mode="single",
        rules=[
            Rule(
                name="标签",
                conditions=[Condition(reason="有标签", model_id=uuid4().hex, category="label")],
            )
        ],
    )
    setup = Setup(definition=definition).model_dump_json()
    draft = AppDraft(name="旧应用", definition=definition, camera_id=camera).model_dump_json()
    image = png()
    with db.connect(write=True) as conn:
        conn.execute(
            "INSERT INTO inspection_devices VALUES(?,?,?,?,?,?)",
            (device, project, "设备", "digest", 123, "{}"),
        )
        conn.execute(
            "INSERT INTO inspection_cameras VALUES(?,?,?,?)", (camera, device, "相机", "0")
        )
        conn.execute(
            "INSERT INTO inspection_templates VALUES(?,?,4,?,'then')",
            (template, project, definition.model_dump_json()),
        )
        conn.execute("INSERT INTO inspection_apps VALUES(?,?,2,?,1)", (app, device, draft))
        conn.execute("INSERT INTO inspection_releases VALUES(?,1,?)", (app, draft))
        for scope, version in [(app, 1), ("preview/" + project, 0)]:
            conn.execute(
                """INSERT INTO inspection_cycles(scope,id,project_id,version,setup,device,sequence,state,updated)
                            VALUES(?,?,?,?,?,?,1,'finished',?)""",
                (scope, piece, project, version, setup, device, time.time()),
            )
            conn.execute("INSERT INTO inspection_evidence VALUES(?,?,1,?)", (scope, piece, image))
    db.migrate()
    db.migrate()
    with db.connect(write=True) as conn:
        conn.execute("DELETE FROM projects WHERE id=?", (project,))
        assert tuple(conn.execute("SELECT * FROM inspection_devices").fetchone()) == (
            device,
            "factory",
            "设备",
            "digest",
            123,
            "{}",
        )
        assert tuple(conn.execute("SELECT * FROM inspection_cameras").fetchone()) == (
            camera,
            device,
            "相机",
            "0",
        )
        assert tuple(conn.execute("SELECT * FROM inspection_templates").fetchone()) == (
            template,
            "factory",
            4,
            definition.model_dump_json(),
            "then",
        )
        assert tuple(conn.execute("SELECT * FROM inspection_apps").fetchone()) == (
            app,
            device,
            2,
            draft,
            1,
        )
        assert tuple(conn.execute("SELECT * FROM inspection_releases").fetchone()) == (
            app,
            1,
            draft,
        )
        assert {
            tuple(r)
            for r in conn.execute("SELECT workspace_id,scope,id,setup FROM inspection_cycles")
        } == {("factory", scope, piece, setup) for scope in (app, "preview/factory")}
        assert {tuple(r) for r in conn.execute("SELECT * FROM inspection_evidence")} == {
            (scope, piece, 1, image) for scope in (app, "preview/factory")
        }
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []


@pytest.mark.parametrize("graph", [False, True], ids=["stored-rules", "workflow"])
def test_cross_project_inspection_and_revoked_model_access(
    evaluation, dataset, training, inference, node, tmp_path, graph
):
    validation, first, options, _ = evaluation
    projects, _, data, _, datasets, _, ids, _ = dataset
    training_service, remote, _, _ = training
    transfers = ProjectTransfers(data.db, data.files, tmp_path / "copy")
    transfers.root.mkdir()
    archive = exported((projects, first, data, transfers, ids))
    second = import_package(transfers, archive)["project_id"]
    version, _ = create_dataset(datasets, second)
    model = training_service.create(second, training_options(version))["id"]
    training_service.reconcile(model)
    finish_training(remote, model)
    training_service.reconcile(model)
    models_dir = tmp_path / "training" / "models"
    models_dir.mkdir(parents=True)
    for project, identifier in [(first.id, options.model_id.hex), (second, model)]:
        shutil.copy(training_service.model_file(project, identifier), models_dir)
    platform = node.model_copy(
        update={
            "data_dir": validation.db.path.parent,
            "endpoint": Endpoint(address=f"127.0.0.1:{free_port()}"),
        }
    )
    app = create_app(
        Deployment(
            nodes={"platform": platform},
            remotes={
                "trainer": Remote(service_id="trainer", endpoint=node.endpoint),
                "inference": Remote(service_id="inference", endpoint=inference[1].endpoint),
            },
        )
    )
    origin = "http://127.0.0.1"
    browser = {
        "base_url": origin,
        "client": ("127.0.0.1", 51000),
        "headers": {"Origin": origin, "X-Workspace": "default"},
    }
    with TestClient(app, **browser) as owner, closing(TestClient(app, **browser)) as engineer:
        sign_in_owner(owner)
        path = "/api/inspection"
        space = "/api/account/spaces/default"
        email = "engineer@example.test"
        invite = owner.post(
            space + "/invites",
            json={"email": email, "project_id": first.id, "project_role": "engineer"},
        ).json()["token"]
        engineer.post(
            "/api/account/accept",
            json={"email": email, "password": secrets.token_urlsafe(30), "token": invite},
        ).raise_for_status()
        session = engineer.get("/api/account/session").json()
        assert session["can_use_inspection"]
        membership = space + f"/projects/{second}/members/" + session["user_id"]
        assert {m["id"] for m in engineer.get(path).json()["models"]} == {options.model_id.hex}
        assert engineer.post(path + "/devices", json={"name": "越权登记"}).status_code == 403
        definition = Definition(
            name="联合检测",
            mode="single",
            rules=[
                Rule(
                    name="阀体和标签",
                    conditions=[
                        Condition(reason="外观", model_id=options.model_id.hex, category="valve"),
                        Condition(reason="贴标", model_id=model, category="valve"),
                    ],
                )
            ],
        ).model_dump(mode="json")
        if graph:
            definition = {
                "name": "联合检测",
                "mode": "single",
                "workflow": {
                    "nodes": [
                        {"id": "in", "kind": "input", "name": "输入"},
                        {"id": "out", "kind": "output", "name": "结果"},
                    ],
                    "edges": [],
                },
            }
            for i, identifier in enumerate((options.model_id.hex, model)):
                definition["workflow"]["nodes"].extend(
                    [
                        {"id": f"d{i}", "kind": "detect", "name": "检测", "model_id": identifier},
                        {"id": f"q{i}", "kind": "count", "name": "数量", "category": "valve"},
                    ]
                )
                definition["workflow"]["edges"].extend(
                    [
                        {"source": "in", "target": f"d{i}"},
                        {"source": f"d{i}", "target": f"q{i}"},
                        {"source": f"q{i}", "target": "out"},
                    ]
                )
        both = {"definition": definition}
        assert engineer.post(path + "/templates", json=both).status_code == 422
        owner.put(membership, json={"role": "lead"}).raise_for_status()
        template = engineer.post(path + "/templates", json=both).json()["id"]
        dev = owner.post(path + "/devices", json={"name": "共用设备"}).json()
        devices = path + "/devices/" + dev["id"]
        camera = owner.post(devices + "/cameras", json={"name": "相机", "source": "0"}).json()["id"]
        draft = {"name": "检测", "camera_id": camera, **both}
        application = engineer.post(devices + "/apps", json={"draft": draft}).json()["id"]
        deployment = devices + "/apps/" + application
        engineer.post(deployment + "/publish", json={"revision": 1}).raise_for_status()
        preview = (
            path + "/previews/" + engineer.post(path + "/previews", json=both).json()["request_id"]
        )
        frame = engineer.post(preview + "/frames/1", content=png())
        assert {b["model_id"] for b in frame.json()["boxes"]} == {model, options.model_id.hex}, (
            frame.text
        )
        cycle = pb.Cycle(
            application_id=application, device_id=dev["id"], request_id=uuid4().hex, version=1
        )
        with grpc.insecure_channel(platform.endpoint.address) as channel:
            rpc.DeviceLinkStub(channel).Frame(
                pb.InspectionFrame(cycle=cycle, sequence=1, image=png()),
                metadata=(("authorization", "Bearer " + dev["token"]),),
                timeout=15,
            )
        results = path + "/apps/" + application + "/results"
        evidence = results + "/" + cycle.request_id + "/frames/1"
        assert engineer.get(evidence).content == png()
        delete = {
            "method": "DELETE",
            "url": "/api/projects/" + second,
            "json": {"name": "导入副本"},
        }
        assert owner.request(**delete).status_code == 409

        owner.put(membership, json={"role": "viewer"}).raise_for_status()
        directory = engineer.get(path).json()
        assert not directory["templates"] and not directory["devices"][0]["applications"]
        assert engineer.post(preview + "/frames/1", content=png()).status_code == 404
        assert engineer.post(preview + "/finish").status_code == 404
        assert engineer.get(evidence).status_code == 404
        if graph:
            workflow = definition["workflow"]
            workflow["nodes"] = [n for n in workflow["nodes"] if n["id"] not in {"d1", "q1"}]
            workflow["edges"] = [
                e for e in workflow["edges"] if {e["source"], e["target"]}.isdisjoint({"d1", "q1"})
            ]
        else:
            definition["rules"][0]["conditions"].pop()
        assert (
            engineer.put(path + "/templates/" + template, json={**both, "revision": 1}).status_code
            == 404
        )
        assert engineer.put(deployment, json={"draft": draft, "revision": 1}).status_code == 404
        assert engineer.post(deployment + "/publish", json={"revision": 1}).status_code == 404
        owner.put(deployment, json={"draft": draft, "revision": 1}).raise_for_status()
        assert engineer.post(deployment + "/publish", json={"revision": 2}).status_code == 404
        owner.post(deployment + "/publish", json={"revision": 2}).raise_for_status()
        assert engineer.get(results).json() == []
        assert engineer.get(evidence).status_code == 404
        owner.request(**delete).raise_for_status()
        assert owner.get(evidence).content == png()
        assert owner.get(path).json()["devices"][0]["id"] == dev["id"]
        owner.put(path + "/templates/" + template, json={**both, "revision": 1}).raise_for_status()


def test_device_compute_uses_the_assigned_inference_endpoint(evaluation, inference, node):
    validation, _, options, _ = evaluation
    device, model = uuid4().hex, options.model_id.hex
    cfg = Deployment(
        nodes={"trainer": node},
        remotes={
            "inference": Remote(
                service_id="unused", endpoint=Endpoint(address=f"127.0.0.1:{free_port()}")
            )
        },
        device_inference={device: inference[1].endpoint},
    )
    predictor = Predictor(validation.training, cfg)
    definition = Definition(
        name="边缘模型",
        mode="single",
        device_models={model},
        rules=[
            Rule(
                name="计数",
                conditions=[Condition(reason="目标出现", model_id=model, category="valve")],
            )
        ],
    )
    setup = Setup(definition=definition)
    try:
        with pytest.raises(BusinessError, match="设备推理"):
            predictor.predict("default", uuid4().hex, setup, png(), time.monotonic() + 5)
        with pytest.raises(BusinessError, match="不可用"):
            predictor.predict("another-space", device, setup, png(), time.monotonic() + 5)
        assert len(predictor.predict("default", device, setup, png(), time.monotonic() + 5)) == 2
    finally:
        predictor.close()


@contextmanager
def connected_device(root, tmp_path, platform, dev, web, app):
    control_port = free_port()
    config = tmp_path / "device.toml"
    config.write_text(
        (root / "station/device.example.toml")
        .read_text(encoding="utf-8")
        .replace("0" * 32, dev["id"])
        .replace("127.0.0.1:45101", platform.endpoint.address)
        .replace("45201", str(control_port)),
        encoding="utf-8",
    )
    token = secrets.token_urlsafe(36)
    env = os.environ | {
        "IVISTEK_DEVICE_TOKEN": dev["token"],
        "IVISTEK_CONTROL_TOKEN": token,
        "PYTHONUTF8": "1",
        "IVISTEK_STOP_FILE": str(tmp_path / "device.stop"),
    }
    process = subprocess.Popen(
        [
            "uv",
            "run",
            "--project",
            str(root / "station"),
            "--frozen",
            "python",
            str(root / "server/tests/fixtures/replay_device.py"),
            "--config",
            str(config),
        ],
        env=env,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
    )
    try:
        deadline = time.monotonic() + 35
        while time.monotonic() < deadline:
            assert process.poll() is None
            if (
                web.get("/api/inspection")
                .json()["devices"][0]["report"]
                .get("applied", {})
                .get(app)
                == 1
            ):
                break
            time.sleep(0.15)
        else:
            pytest.fail("设备未确认发布版本")
        yield control_port, (("authorization", "Bearer " + token),)
    finally:
        (tmp_path / "device.stop").touch()
        assert process.wait(timeout=20) == 0


def test_label_calibration_preview_and_device_without_models(node, root, tmp_path, monkeypatch):
    def unexpected_prediction(*args, **kwargs):
        pytest.fail("贴标比对调用了模型推理")

    monkeypatch.setattr(Predictor, "predict", unexpected_prediction)
    cfg = Deployment(
        nodes={"platform": node},
        remotes={
            role: Remote(service_id=role, endpoint=Endpoint(address=f"127.0.0.1:{free_port()}"))
            for role in ("trainer", "inference")
        },
    )
    path = "/api/inspection"
    region = {"x": 0.25, "y": 0.25, "width": 0.3, "height": 0.3}
    sample_path = path + "/reference-sample"
    origin = "http://127.0.0.1"
    with TestClient(create_app(cfg), base_url=origin, client=("127.0.0.1", 51000)) as web:
        assert (
            web.post(
                sample_path, params=region, content=png(), headers={"Origin": origin}
            ).status_code
            == 401
        )
        sign_in_owner(web)
        assert web.get(path).json() == {"models": [], "templates": [], "devices": []}
        good = label_image()
        for bad in (b"invalid", label_image(present=False)):
            assert web.post(sample_path, params=region, content=bad).status_code == 422
        sampled = web.post(sample_path, params=region, content=good)
        assert sampled.status_code == 200, sampled.text
        sample = sampled.json()
        assert sample["region"] == region and (sample["frame_width"], sample["frame_height"]) == (
            320,
            240,
        )
        definition = {
            "name": "包装盒正面标签",
            "mode": "single",
            "rules": [],
            "reference_check": {"sample": sample},
        }
        saved = web.post(path + "/templates", json={"definition": definition})
        assert saved.status_code == 201, saved.text
        stored = web.get(path).json()["templates"][0]["definition"]
        assert stored["reference_check"] == {"sample": sample, "min_similarity": 85, "max_shift": 8}

        def trial(image):
            opened = web.post(path + "/previews", json={"definition": stored})
            opened.raise_for_status()
            return web.post(
                path + "/previews/" + opened.json()["request_id"] + "/frames/1", content=image
            )

        for dx, dy, visible, passed in [
            (0, 0, True, True),
            (3, -2, True, True),
            (-15, 0, True, False),
            (0, 12, True, False),
            (0, 0, False, False),
        ]:
            result = trial(label_image(dx, dy, present=visible))
            result.raise_for_status()
            body = result.json()
            item = body["items"][0]
            assert body["passed"] is passed and body["state"] == "finished" and not body["boxes"]
            observations = item["observations"]
            assert observations[0]["passed"] is visible
            assert (item["match_region"] is not None) is visible
            if visible:
                assert observations[1]["actual"] == pytest.approx(100 * abs(dx) / 96, abs=1)
                assert observations[2]["actual"] == pytest.approx(100 * abs(dy) / 72, abs=1)
        assert trial(label_image(size=(320, 180))).status_code == 422

        dev = web.post(path + "/devices", json={"name": "贴标设备"}).json()
        device = path + "/devices/" + dev["id"]
        camera = web.post(device + "/cameras", json={"name": "正面", "source": "0"}).json()["id"]
        draft = {"name": "包装贴标", "camera_id": camera, "definition": stored}
        app = web.post(device + "/apps", json={"draft": draft}).json()["id"]
        publish = web.post(device + "/apps/" + app + "/publish", json={"revision": 1})
        assert publish.json() == {"published": 1}
        with (
            connected_device(root, tmp_path, node, dev, web, app) as (port, meta),
            grpc.insecure_channel(f"127.0.0.1:{port}") as channel,
        ):
            client = rpc.InspectionControlStub(channel)
            for image, passed in [(good, True), (b"", False)]:
                cycle = pb.Cycle(application_id=app, request_id=uuid4().hex)
                reply = client.Inspect(
                    pb.InspectionFrame(cycle=cycle, image=image), metadata=meta, timeout=20
                )
                body = json.loads(reply.result_json)
                assert body["passed"] is passed and body["version"] == 1 and body["frame"] == 1
                history = path + f"/apps/{app}/results"
                assert web.get(history).json()[0]["request_id"] == cycle.request_id
                evidence = web.get(history + f"/{cycle.request_id}/frames/1")
                evidence.raise_for_status()
                if image:
                    assert evidence.content == image
                else:
                    with Image.open(BytesIO(evidence.content)) as frame:
                        assert frame.size == (80, 60)


@contextmanager
def engineering_workspace(evaluation, inference, node, tmp_path):
    validation, project, options, _ = evaluation
    database = validation.db
    # The app's normal composition reads its owned database at platform.sqlite3.
    platform_dir = tmp_path / "field-platform"
    platform_dir.mkdir()
    with (
        closing(sqlite3.connect(database.path)) as src,
        closing(sqlite3.connect(platform_dir / "platform.sqlite3")) as dst,
    ):
        src.backup(dst)
    weights = platform_dir / "training/models"
    weights.mkdir(parents=True)
    shutil.copy(
        validation.training.model_file(project.id, options.model_id.hex),
        weights / (options.model_id.hex + ".pt"),
    )
    platform = node.model_copy(
        update={
            "data_dir": platform_dir,
            "service_id": "field-platform",
            "endpoint": Endpoint(address=f"127.0.0.1:{free_port()}"),
        }
    )
    cfg = Deployment(
        nodes={"platform": platform},
        remotes={
            "trainer": Remote(service_id="trainer", endpoint=node.endpoint),
            "inference": Remote(service_id="inference", endpoint=inference[1].endpoint),
        },
    )
    application = create_app(cfg)
    origin = "http://127.0.0.1"
    with TestClient(application, base_url=origin, client=("127.0.0.1", 51000)) as web:
        sign_in_owner(web)
        yield web, platform, project, options


def test_label_and_quantity_branches_in_preview_and_device(
    evaluation, inference, node, root, tmp_path
):
    with engineering_workspace(evaluation, inference, node, tmp_path) as (
        web,
        platform,
        _,
        options,
    ):
        path = "/api/inspection"
        good, missing = label_image(), label_image(present=False)
        region = {"x": 0.25, "y": 0.25, "width": 0.3, "height": 0.3}
        sample = web.post(path + "/reference-sample", params=region, content=good).json()
        graph = {
            "nodes": [
                {"id": "in", "kind": "input", "name": "工件图像"},
                {"id": "label", "kind": "reference", "name": "贴标", "sample": sample},
                {
                    "id": "det",
                    "kind": "detect",
                    "name": "零件模型",
                    "model_id": options.model_id.hex,
                },
                {"id": "qty", "kind": "count", "name": "数量", "category": "valve", "expected": 2},
                {"id": "out", "kind": "output", "name": "整件判定"},
            ],
            "edges": [
                {"source": "in", "target": "label"},
                {"source": "in", "target": "det"},
                {"source": "det", "target": "qty"},
                {"source": "label", "target": "out"},
                {"source": "qty", "target": "out"},
            ],
        }
        definition = {"name": "贴标和数量", "mode": "single", "workflow": graph}
        dev = web.post(path + "/devices", json={"name": "贴标台"}).json()
        device = path + "/devices/" + dev["id"]
        camera = web.post(device + "/cameras", json={"name": "正面", "source": "0"}).json()["id"]
        draft = {"name": "末检", "camera_id": camera, "definition": definition}
        app = web.post(device + "/apps", json={"draft": draft}).json()["id"]
        web.post(device + "/apps/" + app + "/publish", json={"revision": 1}).raise_for_status()

        def preview():
            response = web.post(path + "/previews", json={"definition": definition})
            response.raise_for_status()
            return path + "/previews/" + response.json()["request_id"]

        for image, expected, passed, label_ok, count_ok in [
            (good, 2, True, True, True),
            (missing, 2, False, False, True),
            (good, 3, False, True, False),
        ]:
            graph["nodes"][3]["expected"] = expected
            result = web.post(preview() + "/frames/1", content=image).json()
            checks = {i["node_id"]: i for i in result["items"]}
            assert result["passed"] is passed and checks["out"]["passed"] is passed
            assert checks["label"]["passed"] is label_ok and checks["qty"]["passed"] is count_ok
            assert checks["qty"]["observations"][0]["actual"] == 2

        with (
            connected_device(root, tmp_path, platform, dev, web, app) as (port, meta),
            grpc.insecure_channel(f"127.0.0.1:{port}") as channel,
        ):
            client = rpc.InspectionControlStub(channel)
            for image, passed in [(good, True), (missing, False)]:
                piece = pb.Cycle(application_id=app, request_id=uuid4().hex)
                reply = client.Inspect(
                    pb.InspectionFrame(cycle=piece, image=image), metadata=meta, timeout=20
                )
                result = json.loads(reply.result_json)
                assert result["version"] == 1 and result["passed"] is passed
                assert (
                    web.get(path + f"/apps/{app}/results/{piece.request_id}/frames/1").content
                    == image
                )

        definition["mode"] = "continuous"
        graph["nodes"].extend(
            [
                {"id": "either", "kind": "any", "name": "任一依据"},
                {"id": "kept", "kind": "hold", "name": "确认安装"},
            ]
        )
        for edge in graph["edges"]:
            if edge["target"] == "out":
                edge["target"] = "either"
        graph["edges"].extend(
            [{"source": "either", "target": "kept"}, {"source": "kept", "target": "out"}]
        )
        first = preview()
        web.post(first + "/frames/1", content=good).raise_for_status()
        last = first + "/frames/2?last_frame=true"
        end = web.post(last, content=missing).json()
        assert end["state"] == "finished"
        assert web.post(last, content=missing).json() == end
        assert web.post(first + "/finish").json() == end
        assert end["passed"] and end["frame"] == 2
        final = {i["node_id"]: (i["passed"], i["frame"]) for i in end["items"]}
        assert final["either"] == (False, 2) and final["kept"] == (True, 1)
        second = preview()
        web.post(second + "/frames/1", content=missing).raise_for_status()
        assert web.post(second + "/finish").json()["passed"] is False


def test_engineering_browser_and_real_device_process(evaluation, inference, node, root, tmp_path):
    with engineering_workspace(evaluation, inference, node, tmp_path) as (
        web,
        platform,
        project,
        options,
    ):
        path = "/api/inspection"
        devices = path + "/devices"
        model = web.get(path).json()["models"][0]
        assert (model["project_name"], model["project_id"], model["classes"]) == (
            project.name,
            project.id,
            ["valve"],
        )
        definition = Definition(
            name="数量",
            mode="single",
            rules=[
                Rule(
                    name="计数",
                    conditions=[
                        Condition(
                            reason="计数",
                            model_id=options.model_id.hex,
                            category="valve",
                            operator="eq",
                            expected=2,
                        )
                    ],
                )
            ],
        )
        template = {"definition": definition.model_dump(mode="json")}
        saved = web.post(path + "/templates", json=template)
        assert saved.status_code == 201
        tpl = saved.json()["id"]
        assert (
            web.put(path + "/templates/" + tpl, json=template | {"revision": 1}).status_code == 200
        )
        assert (
            web.put(path + "/templates/" + tpl, json=template | {"revision": 1}).status_code == 409
        )
        dev = web.post(devices, json={"name": "台架"}).json()
        dpath = devices + "/" + dev["id"]
        assert (
            web.post(
                dpath + "/cameras", json={"name": "无效", "source": "file:///tmp/a"}
            ).status_code
            == 422
        )
        cam = web.post(dpath + "/cameras", json={"name": "测试输入", "source": "0"}).json()["id"]
        broken = web.post(dpath + "/cameras", json={"name": "断开的相机", "source": "99"}).json()[
            "id"
        ]
        assert (
            web.post(dpath + "/cameras", json={"name": "重复", "source": "99"}).status_code == 409
        )
        assert web.post(dpath + "/cameras/" + cam + "/snapshot").status_code == 409
        draft = AppDraft(name="数量", definition=definition, camera_id=cam)

        def create_app_version(values):
            args = {"revision": 0, "draft": values.model_dump(mode="json")}
            created = web.post(dpath + "/apps", json=args)
            assert created.status_code == 201, created.text
            app = created.json()["id"]
            assert web.post(dpath + "/apps/" + app + "/publish", json={"revision": 1}).json() == {
                "published": 1
            }
            return app

        app = create_app_version(draft)
        continuous = draft.model_copy(deep=True)
        continuous.definition.mode = "continuous"
        continuous.definition.rules[0].hold = True
        stream_app = create_app_version(continuous)
        missing_app = create_app_version(continuous.model_copy(update={"camera_id": broken}))
        content = png()
        start = web.post(
            path + "/previews",
            json={"definition": continuous.definition.model_dump(mode="json"), "regions": {}},
        ).json()
        preview_path = path + "/previews/" + start["request_id"]
        for seq in [1, 1, 2]:
            result = web.post(preview_path + f"/frames/{seq}", content=content)
            assert result.status_code == 200, result.text
            assert result.json()["items"][0]["frame"] == 1
        assert web.post(preview_path + "/frames/4", content=content).status_code == 409
        assert web.post(preview_path + "/finish").json()["passed"]
        with connected_device(root, tmp_path, platform, dev, web, app) as (control_port, meta):
            photo = web.post(dpath + "/cameras/" + cam + "/snapshot")
            assert photo.status_code == 200, photo.text
            with Image.open(BytesIO(base64.b64decode(photo.json()["image"]))) as actual:
                assert actual.size == (80, 60)
            with grpc.insecure_channel(f"127.0.0.1:{control_port}") as channel:
                client = rpc.InspectionControlStub(channel)
                cycle = pb.Cycle(application_id=app, request_id=uuid4().hex)
                image = pb.InspectionFrame(cycle=cycle, image=content)
                with pytest.raises(grpc.RpcError) as denied:
                    client.Inspect(image, timeout=3)
                assert denied.value.code() == grpc.StatusCode.UNAUTHENTICATED
                first = client.Inspect(image, metadata=meta, timeout=20)
                assert client.Inspect(image, metadata=meta, timeout=10) == first
                result = json.loads(first.result_json)
                assert result["passed"] and result["items"][0]["observations"][0]["actual"] == 2
                assert (
                    web.get(path + f"/apps/{app}/results/{cycle.request_id}/frames/1").content
                    == content
                )
                assert web.get(path + f"/apps/{app}/results").json()[0]["version"] == 1
                stream = pb.Cycle(application_id=stream_app, request_id=uuid4().hex)
                assert (
                    json.loads(client.Start(stream, metadata=meta, timeout=10).result_json)["state"]
                    == "open"
                )
                assert (
                    web.post(
                        dpath + "/apps/" + stream_app + "/withdraw", json={"revision": 1}
                    ).status_code
                    == 409
                )
                with pytest.raises(grpc.RpcError):
                    client.Start(
                        pb.Cycle(application_id=stream_app, request_id=uuid4().hex),
                        metadata=meta,
                        timeout=10,
                    )
                # Publish new settings while the original workpiece is still active.
                assert (
                    web.put(
                        dpath + "/apps/" + stream_app,
                        json={"revision": 1, "draft": continuous.model_dump(mode="json")},
                    ).status_code
                    == 200
                )
                assert (
                    web.post(
                        dpath + "/apps/" + stream_app + "/publish", json={"revision": 2}
                    ).status_code
                    == 200
                )
                latest = client.Inspect(
                    pb.InspectionFrame(cycle=pb.Cycle(application_id=app, request_id=uuid4().hex)),
                    metadata=meta,
                    timeout=10,
                )
                assert json.loads(latest.result_json)["passed"]
                wait_until = time.monotonic() + 8
                while time.monotonic() < wait_until:
                    if (
                        json.loads(client.Start(stream, metadata=meta, timeout=5).result_json)[
                            "frame"
                        ]
                        >= 2
                    ):
                        break
                    time.sleep(0.1)
                else:
                    pytest.fail("设备没有连续提交摄像头画面")
                ended = json.loads(client.Finish(stream, metadata=meta, timeout=12).result_json)
                assert ended["state"] == "finished" and ended["passed"] and ended["version"] == 1
                assert ended["frame"] >= 2 and ended["items"][0]["frame"] == 1
                assert (
                    json.loads(client.Finish(stream, metadata=meta, timeout=10).result_json)
                    == ended
                )
                unavailable = pb.Cycle(application_id=missing_app, request_id=uuid4().hex)
                client.Start(unavailable, metadata=meta, timeout=10)
                failed = json.loads(
                    client.Finish(unavailable, metadata=meta, timeout=12).result_json
                )
                assert failed["state"] == "failed" and failed["passed"] is None and failed["error"]
                assert (
                    web.post(dpath + "/apps/" + app + "/withdraw", json={"revision": 1}).status_code
                    == 200
                )
                assert (
                    web.get(path + f"/apps/{app}/results/{cycle.request_id}/frames/1").content
                    == content
                )
                assert (
                    web.post(dpath + "/apps/" + app + "/publish", json={"revision": 1}).status_code
                    == 200
                )
            with grpc.insecure_channel(platform.endpoint.address) as channel:
                with pytest.raises(grpc.RpcError) as denied:
                    rpc.DeviceLinkStub(channel).Sync(
                        pb.DeviceReport(device_id=uuid4().hex),
                        metadata=(("authorization", "Bearer " + dev["token"]),),
                        timeout=5,
                    )
                assert denied.value.code() == grpc.StatusCode.UNAUTHENTICATED
