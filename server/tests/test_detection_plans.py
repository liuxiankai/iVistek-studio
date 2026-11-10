"""Generic routing, atomic configuration, frozen plan selection and field transport."""

import json
import shutil
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from ivistek_platform.modules.detection.models import (
    ApplicationInput,
    PlanRoute,
    SelectionInput,
    StartInput,
)
from ivistek_platform.modules.detection.plans import select_plan
from ivistek_platform.modules.projects.models import BusinessError
from ivistek_runtime.field import FieldCommand
from pydantic import ValidationError
from test_detection import dataset as dataset
from test_detection import evaluation as evaluation
from test_detection import inference as inference
from test_detection import live as live_fixture
from test_detection import publish
from test_detection import services as services
from test_detection import trainer as trainer
from test_detection import training as training
from test_field_communication import command
from test_field_communication import field as field_fixture

live, field = live_fixture, field_fixture


def plans(values):
    return [
        values.plans[0].model_copy(
            update={
                "id": identifier,
                "name": identifier,
                "inspection_item": "appearance",
                "match": {"product_type": kind},
                "confidence": confidence,
            }
        )
        for identifier, kind, confidence in [("standard", "A", 0.25), ("precision", "B", 0.8)]
    ]


def test_exact_routes_do_not_depend_on_order_and_never_guess():
    routes = [
        PlanRoute(id="a", name="A", inspection_item="appearance", match={"family": "A"}),
        PlanRoute(id="b", name="B", inspection_item="appearance", match={"family": "B"}),
    ]
    selection = SelectionInput(
        revision=1, inspection_item="appearance", attributes={"family": "B", "lot": "123"}
    )
    assert select_plan(routes, selection) == select_plan(routes[::-1], selection) == "b"
    for values in [
        {},
        {"inspection_item": "unknown"},
        {"inspection_item": "appearance", "attributes": {"family": "b"}},
        {"plan_id": "unknown"},
    ]:
        with pytest.raises(BusinessError):
            select_plan(routes, SelectionInput(revision=1, **values))
    with pytest.raises(BusinessError):
        select_plan(routes[:1], SelectionInput(revision=1))
    with pytest.raises(BusinessError, match="不唯一"):
        select_plan([routes[1], routes[1]], selection)
    with pytest.raises(ValidationError):
        SelectionInput(revision=1, plan_id="a", inspection_item="appearance")


def test_overlapping_routes_rejected_at_save_contract(live):
    *_, values = live
    base = values.model_dump(mode="json")
    a, b = plans(values)
    for changed in [{}, {"product_type": "A"}, {"lot": "1"}]:
        with pytest.raises(ValidationError, match="重叠"):
            ApplicationInput.model_validate(
                base | {"plans": [a.model_dump(), b.model_dump() | {"match": changed}]}
            )
    with pytest.raises(ValidationError, match="重复"):
        ApplicationInput.model_validate(
            base | {"plans": [a.model_dump(), b.model_dump() | {"id": a.id}]}
        )
    for attributes in [
        {"a": 1},
        {"1bad": "value"},
        {"a": ""},
        {"a": "line\nbreak"},
        {f"key{i}": "x" for i in range(17)},
    ]:
        with pytest.raises(ValidationError):
            SelectionInput(revision=1, inspection_item="appearance", attributes=attributes)
    assert ApplicationInput.model_validate(
        base | {"plans": [a.model_dump(), b.model_dump()]}
    ).plans == [a, b]


def test_selected_model_snapshot_replay_and_configuration_atomicity(live):
    repository, runtime, _, _, values = live
    configured = plans(values)
    model_id = uuid4()
    with repository.db.connect(write=True) as connection:
        for table in ("training_tasks", "model_versions"):
            row = dict(
                connection.execute(
                    f"SELECT * FROM {table} WHERE id=?", (values.plans[0].model_id.hex,)
                ).fetchone()
            )
            row["id"] = model_id.hex
            row["name"] = "Second model"
            if "request_id" in row:
                row["request_id"] = uuid4().hex
            connection.execute(
                f"INSERT INTO {table} ({','.join(row)}) VALUES ({','.join('?' for _ in row)})",
                tuple(row.values()),
            )
    configured[1] = configured[1].model_copy(update={"model_id": model_id})
    shutil.copyfile(
        runtime.training.model_file(values.project_id.hex, values.plans[0].model_id.hex),
        runtime.training.root / "models" / f"{model_id.hex}.pt",
    )
    app = repository.save(values.model_copy(update={"plans": configured}))
    options = StartInput(
        request_id=uuid4(),
        revision=1,
        inspection_item="appearance",
        attributes={"product_type": "B"},
        product_id="SN-42",
    )
    resolved = repository.resolve(app["id"], options)
    assert resolved["plan_id"] == "precision" and resolved["model_id"] == model_id.hex
    assert repository.sessions(app["id"], 1)["total"] == 0
    with ThreadPoolExecutor(2) as pool:
        runs = list(pool.map(lambda _: repository.start_session(app["id"], options), range(2)))
    assert runs[0]["id"] == runs[1]["id"]
    run = runs[0]
    assert run["context"] == resolved and "plans" not in run["context"]
    assert run["context"]["confidence"] == 0.8
    for change in [{"product_id": "other"}, {"attributes": {"product_type": "A"}}]:
        with pytest.raises(BusinessError, match="同一次启动"):
            repository.start_session(app["id"], options.model_copy(update=change))
    with repository.db.connect() as connection:
        row = repository.require_session(connection, run["id"])
    runtime.prepare(row)
    assert publish(live, row)
    assert runtime.evaluate(row)
    assert runtime.latest(run["id"])["plan_id"] == "precision"
    repository.finish(run["id"], "stopped")
    invalid = configured[1].model_copy(update={"model_id": uuid4()})
    with pytest.raises(BusinessError):
        repository.save(
            values.model_copy(
                update={"request_id": uuid4(), "revision": 1, "plans": [configured[0], invalid]}
            ),
            app["id"],
        )
    assert repository.get(app["id"])["revision"] == 1
    repository.save(
        values.model_copy(update={"request_id": uuid4(), "revision": 1, "plans": [configured[0]]}),
        app["id"],
    )
    assert repository.start_session(app["id"], options)["id"] == run["id"]
    assert repository.get_session(run["id"])["context"]["plan_id"] == "precision"


def test_field_routes_and_retries_include_all_selection_metadata(live, field):
    repository, _, _, _, values = live
    gateway, _, _, app = field
    repository.save(
        values.model_copy(
            update={
                "revision": 1,
                "request_id": uuid4(),
                "external_code": "VALVE_A",
                "plans": plans(values),
            }
        ),
        app["id"],
    )
    with pytest.raises(BusinessError):
        gateway.command(command(live, uuid4()))
    identifier = uuid4()
    request = command(
        live, identifier, inspection_item="appearance", attributes={"product_type": "B"}
    )
    started = gateway.command(request)
    assert started["plan_id"] == "precision" and started["attributes"] == {"product_type": "B"}
    assert gateway.command(request)["session_id"] == started["session_id"]
    with pytest.raises(BusinessError, match="匹配条件"):
        gateway.command(
            command(
                live, identifier, inspection_item="appearance", attributes={"product_type": "A"}
            )
        )
    with pytest.raises(BusinessError):
        gateway.command(command(live, uuid4(), inspection_item="unknown"))
    assert gateway.command(command(live, identifier, "status"))["state"] == "loading"
    assert gateway.command(command(live, identifier, "stop"))["state"] == "stopped"
    assert gateway.command(command(live, identifier, "status"))["plan_id"] == "precision"


def test_transport_rejects_selection_on_query_and_invalid_attribute_types():
    for values in [{"inspection_item": "a"}, {"attributes": {"family": "A"}}]:
        with pytest.raises(ValidationError):
            FieldCommand(version=1, type="status", request_id=uuid4(), **values)
    with pytest.raises(ValidationError):
        FieldCommand(
            version=1,
            type="start",
            request_id=uuid4(),
            code="check",
            product_id="1",
            attributes={"family": 1},
        )


def test_single_plan_migration_preserves_history_and_is_repeatable(live):
    repository, _, _, _, values = live
    app = repository.save(values)
    original = app["config"]
    flat = {key: value for key, value in original.items() if key != "plans"}
    flat.update(
        {
            key: value
            for key, value in original["plans"][0].items()
            if key not in {"id", "name", "inspection_item", "match"}
        }
    )
    with repository.db.connect(write=True) as connection:
        connection.execute(
            "UPDATE detection_apps SET config_json=? WHERE id=?", (json.dumps(flat), app["id"])
        )
        history = connection.execute(
            "SELECT config_json FROM detection_app_versions WHERE app_id=?", (app["id"],)
        ).fetchone()[0]
        connection.execute("DELETE FROM schema_migrations WHERE version=14")
    repository.db.migrate()
    migrated = repository.get(app["id"])
    assert migrated["config"]["plans"][0]["model_id"] == values.plans[0].model_id.hex
    assert "model_id" not in migrated["config"]
    repository.db.migrate()
    assert repository.get(app["id"]) == migrated
    with repository.db.connect() as connection:
        assert (
            connection.execute(
                "SELECT config_json FROM detection_app_versions WHERE app_id=?", (app["id"],)
            ).fetchone()[0]
            == history
        )
