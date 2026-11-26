"""SDK 3 committed end decisions, normal/abnormal endings and real field delivery."""

import json
import sqlite3
import time
from uuid import uuid4

import pytest
from ivistek_platform.modules.detection.models import StartInput
from ivistek_platform.modules.detection.plugins import Plugins
from ivistek_platform.modules.detection.records import RecordQuery
from ivistek_plugin_sdk import EndVerdict, SceneResult
from test_detection import dataset as dataset
from test_detection import evaluation as evaluation
from test_detection import inference as inference
from test_detection import live as live_fixture
from test_detection import publish
from test_detection import services as services
from test_detection import trainer as trainer
from test_detection import training as training
from test_field_communication import TOKEN, command, controller, encode
from test_field_communication import bridge as bridge_fixture
from test_field_communication import field as field_fixture
from test_field_communication import gateway_node as gateway_node
from websockets.sync.client import connect as websocket_connect

live, field, bridge = live_fixture, field_fixture, bridge_fixture


def configure(live, field=None, quantity=1, plugin="presence_check", config=None):
    repository, _, _, _, values = live
    app = field[3] if field else repository.save(values)
    category = app["config"]["plans"][0]["categories"][0]["id"]
    plan = values.plans[0].model_copy(
        update={
            "plugin_id": plugin,
            "plugin_config": config
            if config is not None
            else {"required": [{"category_id": category, "quantity": quantity}]},
        }
    )
    return repository.save(
        values.model_copy(
            update={
                "revision": 1,
                "request_id": uuid4(),
                "plans": [plan],
                "external_code": "VALVE_A" if field else "",
            }
        ),
        app["id"],
    )


def evaluate(live, identifier, sequence=1):
    repository, runtime, *_ = live
    with repository.db.connect() as connection:
        row = repository.require_session(connection, identifier)
    if sequence == 1:
        runtime.prepare(row)
    assert publish(live, row, sequence) and runtime.evaluate(row)
    return row


@pytest.mark.parametrize("ending", ["stop", "replace", "eof", "failed"])
@pytest.mark.parametrize("detected", [False, True])
def test_generic_detection_settles_all_model_categories(field, live, ending, detected, monkeypatch):
    from ivistek_plugin_sdk import Observation

    configure(live, field, plugin="object_detection", config={})
    request_id = uuid4()
    identifier = field[0].command(command(live, request_id))["session_id"]
    repository, runtime, *_ = live
    with repository.db.connect() as connection:
        row = repository.require_session(connection, identifier)
    runtime.prepare(row)
    if not detected:
        scene = runtime.scenes[identifier]
        original = scene.evaluate

        def empty(observation: Observation):
            return original(observation.model_copy(update={"detections": ()}))

        monkeypatch.setattr(scene, "evaluate", empty)
    assert publish(live, row) and runtime.evaluate(row)
    current = field[0].command(command(live, request_id, "status"))
    expected = "pass" if detected else "fail"
    assert current["judgment"] == {"version": 1, "scope": "current", "outcome": expected}
    if ending == "stop":
        field[0].command(command(live, request_id, "stop"))
    elif ending == "replace":
        field[0].command(command(live, uuid4()))
    elif ending == "eof":
        with repository.db.connect(write=True) as connection:
            connection.execute(
                "UPDATE stations SET detection_status_json=?",
                (json.dumps([{"session_id": identifier, "state": "ended", "error": ""}]),),
            )
        runtime.monitor_once()
    else:
        repository.finish(identifier, "failed", "camera disconnected", reason="failed")
    reply = field[0].command(command(live, request_id, "status"))
    if ending == "failed":
        assert reply["judgment"]["scope"] == "none" and not reply["valid"]
    else:
        assert reply["state"] == "completed"
        assert reply["judgment"] == {"version": 1, "scope": "final", "outcome": expected}
        assert bool(reply["result"]["scene"]["details"]["missing"]) is not detected
        assert repository.get_session(identifier)["judgment"] == reply["judgment"]


@pytest.mark.parametrize("quantity,outcome", [(1, "pass"), (3, "fail")])
@pytest.mark.parametrize("ending", ["stop", "replace", "eof"])
def test_normal_end_commits_final_and_preserves_actual_frame_evidence(
    field, live, quantity, outcome, ending
):
    repository, runtime, *_ = live
    configure(live, field, quantity)
    request = uuid4()
    initial = field[0].command(command(live, request))
    row = evaluate(live, initial["session_id"])
    running = repository.get_session(row["id"])
    assert not running["last_result"]["scene"]["terminal"]
    assert "on_end" not in running["last_result"]["scene"]
    if ending == "replace":
        successor = field[0].command(command(live, uuid4()))
        assert successor["replaces_session_id"] == row["id"]
    elif ending == "eof":
        with repository.db.connect(write=True) as connection:
            connection.execute(
                "UPDATE stations SET detection_status_json=?",
                (json.dumps([{"session_id": row["id"], "state": "ended", "error": ""}]),),
            )
        runtime.monitor_once()
    else:
        field[0].command(command(live, request, "stop"))
    result = field[0].command(command(live, request, "status", include_image=True))
    assert result["state"] == "completed" and result["terminal"] and result["valid"]
    assert result["judgment"] == {"version": 1, "scope": "final", "outcome": outcome}
    packet = result["result"]
    assert packet["result_basis"] == "session_end" and packet["finalized_at"]
    assert not packet["detections"] and "jpeg_base64" not in packet
    assert not result["image_valid"]
    assert (
        packet["sequence"] == 1 and packet["evaluated_at"] == running["last_result"]["evaluated_at"]
    )
    final = repository.get_session(row["id"])
    field[0].command(command(live, request, "stop"))
    assert repository.get_session(row["id"])["last_result"] == final["last_result"]
    events = repository.records.events(row["id"], 1)
    assert events["total"] == 1
    evidence = repository.records.event(row["id"], events["items"][0]["id"])["result"]
    assert not evidence["scene"]["terminal"] and evidence["jpeg_base64"]
    assert repository.records.search(RecordQuery(verdict=outcome))["total"] == 1
    runtime.finalize_inactive()
    runtime.recover()
    assert repository.get_session(row["id"])["last_result"] == final["last_result"]


@pytest.mark.parametrize(
    "fault", ["failed", "shutdown", "restart", "timeout", "offline", "source_error", "revision"]
)
def test_abnormal_end_never_converts_positive_history_to_final(field, live, fault):
    configure(live, field)
    request = uuid4()
    identifier = field[0].command(command(live, request))["session_id"]
    evaluate(live, identifier)
    repository, runtime, *_ = live
    if fault == "restart":
        runtime.recover()
    elif fault in {"failed", "shutdown"}:
        repository.finish(identifier, "failed" if fault == "failed" else "stopped", reason=fault)
    else:
        with repository.db.connect(write=True) as connection:
            if fault == "timeout":
                connection.execute(
                    "UPDATE detection_sessions SET expires_at=0 WHERE id=?", (identifier,)
                )
            elif fault == "offline":
                connection.execute("UPDATE stations SET last_seen=0")
            elif fault == "revision":
                connection.execute("UPDATE stations SET revision=revision+1")
            else:
                connection.execute(
                    "UPDATE stations SET detection_status_json=?",
                    (json.dumps([{"session_id": identifier, "state": "error", "error": "test"}]),),
                )
        # Exercise the race: manual stop arrives before watchdog observes the fault.
        repository.finish(identifier, "stopped")
    ended = repository.get_session(identifier)
    assert ended["state"] != "completed" and ended["judgment"]["scope"] != "final"
    with repository.db.connect() as connection:
        assert repository.require_session(connection, identifier)["end_candidate_json"] == "{}"


def test_no_frames_no_verdict_and_failed_replacement_rolls_back_candidate(field, live):
    configure(live, field)
    request = uuid4()
    first = field[0].command(command(live, request))
    assert field[0].command(command(live, request, "stop"))["judgment"]["scope"] == "none"
    request = uuid4()
    identifier = field[0].command(command(live, request))["session_id"]
    evaluate(live, identifier)
    repository = live[0]
    with repository.db.connect(write=True) as connection:
        connection.execute(
            "CREATE TRIGGER reject_new_session BEFORE INSERT ON detection_sessions BEGIN SELECT RAISE(ABORT, 'test rollback'); END"
        )
    with pytest.raises(sqlite3.IntegrityError):
        field[0].command(command(live, uuid4()))
    assert repository.get_session(identifier)["state"] == "running"
    with repository.db.connect() as connection:
        assert repository.require_session(connection, identifier)["end_candidate_json"] != "{}"
    assert field[0].command(command(live, request, "stop"))["judgment"]["outcome"] == "pass"
    assert repository.get_session(first["session_id"])["state"] == "stopped"


@pytest.fixture
def end_extension(tmp_path, monkeypatch):
    (tmp_path / "generic_end_scene.py").write_text(
        """
from ivistek_plugin_sdk import Capabilities, EndVerdict, SceneResult
class Scene:
    def evaluate(self, observation):
        return SceneResult(outcome="observed", message="generic", counts={},
            on_end=EndVerdict(outcome="pass", message="generic end", details={"sequence": observation.sequence}))
    def finish(self, context): raise RuntimeError("cleanup fails independently")
    def close(self): pass
class Plugin:
    id="generic_end_scene"
    name="Generic end"
    description="Independent SDK 3 contract test"
    version="1.0.0"
    api_version=3
    config_version=1
    result_version=1
    tasks=("detect",)
    capabilities=Capabilities(stateful=True, can_complete=True)
    def validate(self, config, categories): return config
    def create(self, config, categories): return Scene()
""",
        encoding="utf-8",
    )
    package = tmp_path / "generic_end_scene-1.0.0.dist-info"
    package.mkdir()
    (package / "METADATA").write_text(
        "Metadata-Version: 2.1\nName: generic-end-scene\nVersion: 1.0.0\n"
    )
    (package / "entry_points.txt").write_text(
        "[ivistek.scenes]\ngeneric_end_scene = generic_end_scene:Plugin\n"
    )
    monkeypatch.syspath_prepend(str(tmp_path))
    return "generic_end_scene"


def test_independent_sdk3_plugin_uses_committed_candidate_not_late_worker_or_cleanup(
    live, end_extension, monkeypatch
):
    repository, runtime, *_ = live
    repository.plugins = Plugins()
    app = configure(live, plugin=end_extension, config={})
    started = repository.start_session(app["id"], StartInput(request_id=uuid4(), revision=2))
    row = evaluate(live, started["id"])
    process = runtime.scenes[row["id"]]
    original = process.evaluate

    def late(observation):
        reply = original(observation)
        repository.finish(row["id"], "stopped")
        return reply

    monkeypatch.setattr(process, "evaluate", late)
    evaluate(live, row["id"], 2)
    final = repository.get_session(row["id"])
    assert final["last_result"]["scene"]["details"]["sequence"] == 1
    assert final["processed"] == 1 and final["judgment"]["scope"] == "final"
    runtime.finalize_inactive()
    assert repository.get_session(row["id"])["plugin_end"]["status"] == "failed"
    assert repository.get_session(row["id"])["last_result"] == final["last_result"]


@pytest.mark.parametrize("invalid", ["api2", "capability", "oversize"])
def test_end_contract_and_size_rejected_before_commit(live, monkeypatch, invalid):
    repository, runtime, *_ = live
    app = configure(live)
    started = repository.start_session(app["id"], StartInput(request_id=uuid4(), revision=2))
    row = evaluate(live, started["id"])
    if invalid == "oversize":
        monkeypatch.setattr(
            runtime.scenes[row["id"]],
            "evaluate",
            lambda _: SceneResult(
                outcome="observed",
                message="test",
                counts={},
                on_end=EndVerdict(outcome="pass", message="end", details={"large": "x" * 140000}),
            ),
        )
    else:
        with repository.db.connect(write=True) as connection:
            config = json.loads(row["context_json"])
            if invalid == "api2":
                config["plugin_contract"]["api_version"] = 2
            else:
                config["plugin_contract"]["capabilities"]["can_complete"] = False
            connection.execute(
                "UPDATE detection_sessions SET context_json=? WHERE id=?",
                (json.dumps(config), row["id"]),
            )
    with pytest.raises(ValueError):
        evaluate(live, row["id"], 2)
    assert repository.get_session(row["id"])["processed"] == 1


def test_latest_accepted_observation_can_withdraw_candidate(live, monkeypatch):
    repository, runtime, *_ = live
    app = configure(live)
    started = repository.start_session(app["id"], StartInput(request_id=uuid4(), revision=2))
    row = evaluate(live, started["id"])
    monkeypatch.setattr(
        runtime.scenes[row["id"]],
        "evaluate",
        lambda _: SceneResult(
            outcome="incomplete",
            message="No sufficient evidence",
            counts={},
            on_end=None,
        ),
    )
    evaluate(live, row["id"], 2)
    repository.finish(row["id"], "stopped")
    final = repository.get_session(row["id"])
    assert final["processed"] == 2 and final["state"] == "stopped"
    assert final["judgment"]["scope"] != "final"


def test_migration20_preserves_old_history_and_never_invents_candidate(live):
    repository, *_ = live
    app = repository.save(live[4])
    started = repository.start_session(app["id"], StartInput(request_id=uuid4(), revision=1))
    evaluate(live, started["id"])
    repository.finish(started["id"], "stopped")
    before = repository.get_session(started["id"])
    with repository.db.connect(write=True) as connection:
        connection.execute("ALTER TABLE detection_sessions DROP COLUMN end_candidate_json")
        connection.execute("DELETE FROM schema_migrations WHERE version=20")
    repository.db.migrate()
    repository.db.migrate()
    assert repository.get_session(started["id"]) == before
    with repository.db.connect() as connection:
        assert repository.require_session(connection, started["id"])["end_candidate_json"] == "{}"


def test_tcp_replacement_delivers_prior_final_before_new_start_and_twin_receives_same(
    field, live, bridge
):
    configure(live, field, quantity=3)
    request, next_request = uuid4(), uuid4()
    with controller(field[2].tcp_port) as (client, stream, _):
        client.sendall(
            encode(
                {
                    "version": 1,
                    "type": "start",
                    "request_id": request.hex,
                    "code": "VALVE_A",
                    "product_id": "SN001",
                }
            )
        )
        initial = json.loads(stream.readline())
        evaluate(live, initial["session_id"])
        with websocket_connect(f"ws://127.0.0.1:{field[2].twin_port}", proxy=None) as twin:
            twin.send(json.dumps({"version": 1, "type": "auth", "token": TOKEN}))
            assert json.loads(twin.recv(timeout=5))["type"] == "ready"
            twin.send(json.dumps({"version": 1, "type": "subscribe", "request_id": request.hex}))
            assert json.loads(twin.recv(timeout=5))["state"] == "running"
            time.sleep(0.06)
            next_command = {
                "version": 1,
                "type": "start",
                "request_id": next_request.hex,
                "code": "VALVE_A",
                "product_id": "SN002",
            }
            client.sendall(encode(next_command))
            received = []
            for _ in range(8):
                value = json.loads(stream.readline())
                received.append(value)
                if value.get("request_id") == next_request.hex:
                    break
            assert received[-2]["judgment"] == {"version": 1, "scope": "final", "outcome": "fail"}
            assert received[-2]["request_id"] == request.hex
            assert received[-1]["state"] == "loading"
            twin_final = json.loads(twin.recv(timeout=5))
            assert twin_final["judgment"] == received[-2]["judgment"]
            assert twin_final["session_id"] == initial["session_id"]
            time.sleep(0.06)
            client.sendall(encode(next_command))
            replay = json.loads(stream.readline())
            assert replay["session_id"] == received[-1]["session_id"]
            assert live[0].sessions(field[3]["id"], 1)["total"] == 2
