"""Atomic field handover, request identity and cancellation using generic detection."""

import json
import sqlite3
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from ivistek_platform.modules.detection.models import StartInput
from ivistek_platform.modules.projects.models import BusinessError
from ivistek_platform.modules.stations.models import SourceInput, StationConfigInput
from ivistek_plugin_sdk import EndReport
from test_detection import publish
from test_detection_plans import plans
from test_field_communication import TOKEN, command, controller, encode
from test_field_communication import bridge as bridge_fixture
from test_field_communication import dataset as dataset
from test_field_communication import evaluation as evaluation
from test_field_communication import field as field_fixture
from test_field_communication import gateway_node as gateway_node
from test_field_communication import inference as inference
from test_field_communication import live as live_fixture
from test_field_communication import services as services
from test_field_communication import trainer as trainer
from test_field_communication import training as training
from test_stations import wait_until
from websockets.sync.client import connect as websocket_connect

live, field, bridge = live_fixture, field_fixture, bridge_fixture


def test_replacement_at_capacity_keeps_other_stations_and_cannot_expand_capacity(field, live):
    gateway = field[0]
    repository, _, stations, heartbeat, values = live
    first = gateway.command(command(live, uuid4()))
    others = []
    for index in range(4):
        identity = type(heartbeat.identity)(
            station_id=f"other-{index}", registration_key="a" * 64, boot_id=uuid4().hex
        )
        beat = type(heartbeat)(identity=identity, protocol_major=1, detection_protocol=1)
        stations.heartbeat(beat)
        stations.configure(
            identity.station_id,
            StationConfigInput.model_validate(
                {
                    "request_id": uuid4(),
                    "revision": 0,
                    "name": identity.station_id,
                    "sources": [
                        SourceInput(
                            id=values.plans[0].source_id,
                            name="camera",
                            kind="file",
                            address="C:/video.mp4",
                        )
                    ],
                }
            ),
        )
        beat.applied_revision = 1
        stations.heartbeat(beat)
        app = repository.save(
            values.model_copy(update={"request_id": uuid4(), "station_id": identity.station_id})
        )
        if index < 3:
            others.append(
                repository.start_session(app["id"], StartInput(request_id=uuid4(), revision=1))[
                    "id"
                ]
            )
        else:
            with pytest.raises(BusinessError) as error:
                repository.start_session(app["id"], StartInput(request_id=uuid4(), revision=1))
            assert error.value.status == 429
    replacement = gateway.command(command(live, uuid4()))
    assert replacement["replaces_session_id"] == first["session_id"]
    assert {row["id"] for row in repository.active()} == {*others, replacement["session_id"]}


def test_late_stop_racing_new_start_cannot_end_successor(field, live):
    gateway = field[0]
    original = uuid4()
    first = gateway.command(command(live, original))
    with ThreadPoolExecutor(2) as pool:
        stopped = pool.submit(gateway.command, command(live, original, "stop"))
        started = pool.submit(gateway.command, command(live, uuid4()))
        old, new = stopped.result(5), started.result(5)
    assert old["session_id"] == first["session_id"] and old["terminal"]
    assert live[0].get_session(new["session_id"])["state"] == "loading"
    assert len(live[0].active()) == 1


def test_model_load_failure_after_acceptance_does_not_restore_old_product(field, live, monkeypatch):
    gateway = field[0]
    repository, runtime, *_ = live
    runtime.start()
    first = gateway.command(command(live, uuid4()))
    wait_until(lambda: repository.get_session(first["session_id"])["state"] == "waiting")

    def unavailable():
        raise BusinessError(503, "测试模型服务不可用")

    monkeypatch.setattr(runtime.client, "info", unavailable)
    replacement = gateway.command(command(live, uuid4()))
    wait_until(lambda: repository.get_session(replacement["session_id"])["state"] == "failed")
    assert repository.get_session(first["session_id"])["end_reason"] == "replaced"
    assert not repository.active()


def row_for(repository, identifier):
    with repository.db.connect() as connection:
        return repository.require_session(connection, identifier)


def test_replaces_running_session_discards_old_frames_and_finishes_before_new_plugin(field, live):
    gateway, _, _, app = field
    repository, runtime, stations, heartbeat, values = live
    repository.save(
        values.model_copy(
            update={
                "request_id": uuid4(),
                "revision": 1,
                "external_code": "VALVE_A",
                "plans": plans(values),
            }
        ),
        app["id"],
    )
    original = uuid4()
    first = gateway.command(
        command(live, original, inspection_item="appearance", attributes={"product_type": "A"})
    )
    row = row_for(repository, first["session_id"])
    runtime.prepare(row)
    old_scene = runtime.scenes[row["id"]]
    assert publish(live, row) and runtime.evaluate(row)
    previous = repository.get_session(row["id"])["last_result"]
    second = gateway.command(
        command(live, uuid4(), inspection_item="appearance", attributes={"product_type": "B"})
    )
    assert second["plan_id"] == "precision" and second["replaces_session_id"] == row["id"]
    assert not second["valid"] and second["result"] is None
    ended = gateway.command(command(live, original, "status"))
    assert (
        ended["end_reason"] == "replaced"
        and ended["replaced_by_session_id"] == second["session_id"]
    )
    assert ended["terminal"] and ended["valid"] and not ended["image_valid"]
    assert ended["judgment"] == {"version": 1, "scope": "final", "outcome": "pass"}
    assert ended["result"]["scene"]["counts"] == previous["scene"]["counts"]
    saved = repository.get_session(row["id"])["last_result"]
    assert saved["judgment"] == ended["judgment"]
    assert saved["scene"]["counts"] == previous["scene"]["counts"]
    assert saved["scene"]["details"] == previous["scene"]["details"]
    assert saved["result_basis"] == "session_end" and saved["detections"] == []
    assert not publish(live, row, 2) and runtime.latest(row["id"]) is None
    assert not stations.heartbeat(heartbeat).detection_captures
    current = row_for(repository, second["session_id"])
    runtime.prepare(current)
    assert old_scene.closed and row["id"] not in runtime.scenes
    assert repository.get_session(row["id"])["plugin_end"]["status"] == "finished"
    assert [item.session_id for item in stations.heartbeat(heartbeat).detection_captures] == [
        current["id"]
    ]
    assert publish(live, current) and runtime.evaluate(current)
    assert runtime.latest(current["id"])["plan_id"] == "precision"


@pytest.mark.parametrize(
    "invalid",
    [
        "route",
        "code",
        "contract",
        "file",
        "file_size",
        "model",
        "category",
        "source",
        "identity",
        "diagnostic",
    ],
)
def test_invalid_new_request_leaves_current_session_untouched(field, live, invalid):
    repository, runtime, _, _, values = live
    gateway = field[0]
    first = gateway.command(command(live, uuid4()))
    row = row_for(repository, first["session_id"])
    runtime.prepare(row)
    assert publish(live, row) and runtime.evaluate(row)
    original = repository.get_session(row["id"])
    candidate = repository.save(
        values.model_copy(update={"request_id": uuid4(), "external_code": "CANDIDATE"})
    )
    request = command(live, uuid4(), code="CANDIDATE")
    config = candidate["config"]
    if invalid == "route":
        request = command(live, uuid4(), code="CANDIDATE", inspection_item="unknown")
    elif invalid == "code":
        request = command(live, uuid4(), code="missing")
    elif invalid == "contract":
        config["plans"][0]["plugin_contract"]["config_version"] = 9
    elif invalid == "file":
        (runtime.training.root / "models" / f"{values.plans[0].model_id.hex}.pt").unlink()
    elif invalid == "file_size":
        (runtime.training.root / "models" / f"{values.plans[0].model_id.hex}.pt").write_bytes(b"")
    elif invalid == "model":
        config["plans"][0]["model_id"] = uuid4().hex
    elif invalid == "category":
        config["plans"][0]["categories"][0]["name"] = "wrong"
    elif invalid == "source":
        config["plans"][0]["source_id"] = uuid4().hex
    elif invalid == "identity":
        request.identity.boot_id = uuid4().hex
    elif invalid == "diagnostic":
        request = command(live, uuid4(), code="CANDIDATE", diagnostic_id=str(uuid4()))
    with repository.db.connect(write=True) as connection:
        connection.execute(
            "UPDATE detection_apps SET config_json=? WHERE id=?",
            (json.dumps(config), candidate["id"]),
        )
    with pytest.raises(BusinessError):
        gateway.command(request)
    assert repository.get_session(row["id"]) == original
    assert runtime.latest(row["id"]) is not None
    assert repository.sessions(candidate["id"], 1)["total"] == 0


def test_insert_failure_rolls_back_the_old_end_state(field, live):
    gateway = field[0]
    repository = live[0]
    first = gateway.command(command(live, uuid4()))
    before = repository.get_session(first["session_id"])
    with repository.db.connect(write=True) as connection:
        connection.execute(
            "CREATE TRIGGER reject_new_session BEFORE INSERT ON detection_sessions BEGIN SELECT RAISE(ABORT, 'injected failure'); END"
        )
    try:
        with pytest.raises(sqlite3.IntegrityError):
            gateway.command(command(live, uuid4()))
    finally:
        with repository.db.connect(write=True) as connection:
            connection.execute("DROP TRIGGER reject_new_session")
    assert repository.get_session(first["session_id"]) == before


def test_distinct_concurrent_starts_form_one_chain_and_retries_never_replace_again(field, live):
    repository, runtime, *_ = live
    gateway, _, _, app = field
    requests = [command(live, uuid4()) for _ in range(8)]
    with ThreadPoolExecutor(8) as pool:
        replies = list(pool.map(gateway.command, requests))
    assert len({reply["session_id"] for reply in replies}) == 8
    active = repository.active()
    assert len(active) == 1
    newest = active[0]["id"]
    seen = set()
    current = repository.get_session(newest)
    while current["replaces_session_id"]:
        predecessor = repository.get_session(current["replaces_session_id"])
        assert predecessor["replaced_by_session_id"] == current["id"]
        assert predecessor["end_reason"] == "replaced" and predecessor["state"] == "stopped"
        seen.add(predecessor["id"])
        current = predecessor
    assert len(seen) == 7
    for request, reply in zip(requests, replies, strict=True):
        assert gateway.command(request)["session_id"] == reply["session_id"]
    assert repository.sessions(app["id"], 1)["total"] == 8
    assert repository.active()[0]["id"] == newest
    runtime.monitor_once()
    assert all(
        repository.get_session(identifier)["plugin_end"]["status"] == "not_created"
        for identifier in seen
    )
    runtime.prepare(active[0])
    assert list(runtime.scenes) == [newest]


def test_field_can_replace_manual_and_other_app_but_manual_start_remains_explicit(field, live):
    repository, _, _, _, values = live
    gateway = field[0]
    manual_app = repository.save(values.model_copy(update={"request_id": uuid4()}))
    manual = repository.start_session(manual_app["id"], StartInput(request_id=uuid4(), revision=1))
    first_request = uuid4()
    first = gateway.command(command(live, first_request))
    assert first["replaces_session_id"] == manual["id"]
    other = repository.save(
        values.model_copy(update={"request_id": uuid4(), "external_code": "OTHER"})
    )
    second = gateway.command(command(live, uuid4(), code="OTHER"))
    assert second["app_id"] == other["id"] and second["replaces_session_id"] == first["session_id"]
    gateway.command(command(live, first_request, "stop"))
    repository.finish(manual["id"], "stopped")
    assert repository.get_session(second["session_id"])["state"] == "loading"
    with pytest.raises(BusinessError, match="已有检测"):
        repository.start_session(manual_app["id"], StartInput(request_id=uuid4(), revision=1))


def test_replaced_during_prediction_cannot_commit_or_publish_to_successor(field, live, monkeypatch):
    repository, runtime, *_ = live
    gateway = field[0]
    first = gateway.command(command(live, uuid4()))
    row = row_for(repository, first["session_id"])
    runtime.prepare(row)
    assert publish(live, row)
    original = runtime.client.predict_bytes
    entered, release = threading.Event(), threading.Event()

    def delayed(*args):
        result = original(*args)
        entered.set()
        assert release.wait(5)
        return result

    monkeypatch.setattr(runtime.client, "predict_bytes", delayed)
    with ThreadPoolExecutor(1) as pool:
        future = pool.submit(runtime.evaluate, row)
        try:
            assert entered.wait(5)
            second = gateway.command(command(live, uuid4()))
            assert runtime.latest(row["id"]) is None
        finally:
            release.set()
        future.result(5)
    assert repository.get_session(row["id"])["processed"] == 0
    assert repository.get_session(second["session_id"])["last_result"] == {}
    assert not publish(live, row, 2)
    runtime.monitor_once()
    assert row["id"] not in runtime.scenes and row["id"] not in runtime.inputs


def test_replacement_during_model_preparation_skips_obsolete_upload(field, live, monkeypatch):
    repository, runtime, *_ = live
    gateway = field[0]
    first = gateway.command(command(live, uuid4()))
    row = row_for(repository, first["session_id"])
    entered, release = threading.Event(), threading.Event()

    def info():
        entered.set()
        assert release.wait(5)
        return {"installed": True}

    monkeypatch.setattr(runtime.client, "info", info)
    monkeypatch.setattr(
        runtime.client, "upload", lambda *args: pytest.fail("obsolete session uploaded model")
    )
    with ThreadPoolExecutor(1) as pool:
        future = pool.submit(runtime.prepare, row)
        try:
            assert entered.wait(5)
            second = gateway.command(command(live, uuid4()))
        finally:
            release.set()
        future.result(5)
    runtime.prepare(row)  # Stale scheduler snapshot does not initialize anything.
    runtime.monitor_once()
    assert not runtime.scenes
    assert repository.get_session(row["id"])["plugin_end"]["status"] == "not_created"
    assert repository.get_session(second["session_id"])["state"] == "loading"


def test_failed_cleanup_does_not_undo_replacement_and_restart_does_not_resume_old(
    field, live, monkeypatch
):
    repository, runtime, *_ = live
    gateway = field[0]
    original = uuid4()
    first = gateway.command(command(live, original))
    row = row_for(repository, first["session_id"])
    runtime.prepare(row)
    scene = runtime.scenes[row["id"]]
    close = scene.close

    def failed_close(context=None):
        close(context)
        return EndReport(status="failed", message="cleanup failed")

    monkeypatch.setattr(scene, "close", failed_close)
    latest = uuid4()
    second = gateway.command(command(live, latest))
    runtime.prepare(row_for(repository, second["session_id"]))
    assert scene.closed
    assert repository.get_session(first["session_id"])["plugin_end"]["status"] == "failed"
    runtime.recover()
    runtime.monitor_once()
    assert gateway.command(command(live, original))["end_reason"] == "replaced"
    assert gateway.command(command(live, latest))["end_reason"] == "restart"
    assert not repository.active()


def test_real_tcp_replacement_notifies_old_twin_subscription_and_scopes_late_stop(
    field, live, bridge
):
    port, twin_port = field[2].tcp_port, field[2].twin_port
    first_id, second_id = uuid4(), uuid4()
    with controller(port) as (client, stream, _):
        client.sendall(encode(json.loads(command(live, first_id).command_json)))
        first = json.loads(stream.readline())
        with websocket_connect(f"ws://127.0.0.1:{twin_port}") as twin:
            twin.send(json.dumps({"version": 1, "type": "auth", "token": TOKEN}))
            assert json.loads(twin.recv(timeout=5))["readonly"]
            twin.send(json.dumps({"version": 1, "type": "subscribe", "request_id": str(first_id)}))
            assert json.loads(twin.recv(timeout=5))["session_id"] == first["session_id"]
            time.sleep(0.06)  # Stay below the connection's command-rate limit.
            client.sendall(encode(json.loads(command(live, second_id).command_json)))
            second = json.loads(stream.readline())
            assert (
                second["request_id"] == second_id.hex
                and second["replaces_session_id"] == first["session_id"]
            )
            ended = json.loads(twin.recv(timeout=5))
            assert ended["request_id"] == first_id.hex and ended["end_reason"] == "replaced"
            assert ended["result"] is None and not ended["valid"]
            time.sleep(0.06)
            client.sendall(encode({"version": 1, "type": "stop", "request_id": str(first_id)}))
            stopped = json.loads(stream.readline())
            assert (
                stopped["session_id"] == first["session_id"] and stopped["end_reason"] == "replaced"
            )
            assert live[0].get_session(second["session_id"])["state"] == "loading"
