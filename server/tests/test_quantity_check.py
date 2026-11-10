"""Scene-independent continuous judgments and shared output semantics."""

import time
from uuid import uuid4

import pytest
from ivistek_platform.modules.detection.judgment import judgment
from ivistek_platform.modules.detection.scene_process import SceneProcess
from ivistek_platform.modules.detection.service import InputFrame, OutputFrame
from ivistek_plugin_sdk import Category, EndContext, ObjectDetection, Observation
from ivistek_scene_quantity import QuantityPlugin
from test_detection import publish
from test_field_communication import command
from test_field_communication import dataset as dataset
from test_field_communication import evaluation as evaluation
from test_field_communication import field as field_fixture
from test_field_communication import inference as inference
from test_field_communication import live as live_fixture
from test_field_communication import services as services
from test_field_communication import trainer as trainer
from test_field_communication import training as training

field, live = field_fixture, live_fixture

CATEGORIES = tuple(
    Category(id=x, name=x, color="#123456", class_index=i) for i, x in enumerate(("item", "other"))
)


def config(**changes):
    return {
        "rules": [{"category_id": "item", "minimum": 1, "maximum": 1}],
        "confirm_frames": 2,
    } | changes


def observation(sequence, count=1, *, elapsed=None, truncated=False, confidence=0.9, other=0):
    return Observation(
        task="detect",
        sequence=sequence,
        elapsed_seconds=elapsed if elapsed is not None else sequence * 0.1,
        truncated=truncated,
        detections=tuple(
            ObjectDetection(
                category_id=name, confidence=confidence, x=0.1, y=0.1, width=0.2, height=0.2
            )
            for name in ["item"] * count + ["other"] * other
        ),
    )


def test_continuous_pass_is_revoked_then_fail_can_recover_without_completing():
    scene = QuantityPlugin().create(config(), CATEGORIES)
    outcomes = [
        scene.evaluate(observation(i, count)) for i, count in enumerate([1, 1, 0, 0, 2, 2, 1, 1], 1)
    ]
    assert [r.outcome for r in outcomes] == [
        "incomplete",
        "pass",
        "incomplete",
        "fail",
        "fail",
        "fail",
        "incomplete",
        "pass",
    ]
    assert all(not r.terminal for r in outcomes)
    assert outcomes[-1].details["confirm_hits"] == 2
    assert scene.finish(EndContext(state="stopped", reason="replaced")) == {
        "last_sequence": 8,
        "mode": "continuous",
    }


def test_each_rule_needs_stable_evidence_and_unconfigured_categories_do_not_fail():
    scene = QuantityPlugin().create(
        config(
            rules=[
                {"category_id": "item", "minimum": 1, "maximum": 2},
                {"category_id": "other", "minimum": 0, "maximum": 0},
            ]
        ),
        CATEGORIES,
    )
    assert scene.evaluate(observation(1, 0, other=0)).outcome == "incomplete"
    assert scene.evaluate(observation(2, 1, other=1)).outcome == "incomplete"
    assert scene.evaluate(observation(3, 1, other=1)).outcome == "fail"
    assert scene.evaluate(observation(4, 2, other=0)).outcome == "incomplete"
    assert scene.evaluate(observation(5, 1, other=0)).outcome == "pass"
    generic = QuantityPlugin().create(config(), CATEGORIES)
    generic.evaluate(observation(1, other=5))
    assert generic.evaluate(observation(2, other=5)).outcome == "pass"


def test_gap_truncation_and_low_confidence_cannot_reuse_positive_evidence():
    scene = QuantityPlugin().create(config(max_gap_seconds=1), CATEGORIES)
    scene.evaluate(observation(1))
    assert scene.evaluate(observation(2)).outcome == "pass"
    assert scene.evaluate(observation(3, elapsed=2)).outcome == "incomplete"
    assert scene.evaluate(observation(4, elapsed=2.1, truncated=True)).outcome == "incomplete"
    assert scene.evaluate(observation(5, elapsed=2.2)).outcome == "incomplete"
    assert scene.evaluate(observation(6, elapsed=2.3)).outcome == "pass"
    assert scene.evaluate(observation(7, elapsed=2.4, confidence=0.2)).outcome == "incomplete"
    assert scene.evaluate(observation(8, elapsed=2.5, confidence=0.2)).outcome == "fail"
    with pytest.raises(ValueError):
        scene.evaluate(observation(8, elapsed=2.6))
    with pytest.raises(ValueError):
        scene.evaluate(observation(9, elapsed=2.4))


@pytest.mark.parametrize("count,outcome", [(0, "fail"), (1, "pass")])
def test_decision_mode_ends_on_first_confirmed_verdict_and_sessions_are_independent(count, outcome):
    first = QuantityPlugin().create(config(mode="until_decision"), CATEGORIES)
    second = QuantityPlugin().create(config(), CATEGORIES)
    first.evaluate(observation(1, count))
    terminal = first.evaluate(observation(2, count))
    assert terminal.terminal and terminal.outcome == outcome
    assert first.evaluate(observation(3, 1 - count)) == terminal
    assert second.evaluate(observation(1, count)).outcome == "incomplete"


@pytest.mark.parametrize(
    "changes",
    [
        {"rules": []},
        {"rules": [{"category_id": "missing", "minimum": 1, "maximum": 1}]},
        {"rules": [{"category_id": "item", "minimum": 2, "maximum": 1}]},
        {"rules": [{"category_id": "item", "minimum": True, "maximum": 1}]},
        {"rules": [{"category_id": "item"}, {"category_id": "item"}]},
        {"mode": "guess"},
        {"confirm_frames": 1},
        {"confidence": float("nan")},
        {"max_gap_seconds": 0},
        {"unknown": 1},
    ],
)
def test_configuration_rejects_invalid_rules(changes):
    with pytest.raises(ValueError):
        QuantityPlugin().validate(config(**changes), CATEGORIES)


def test_real_plugin_process_supports_nonterminal_pass_and_finish_receipt():
    process = SceneProcess("quantity_check", "1.0.0", config(), CATEGORIES, lambda: False)
    try:
        process.evaluate(observation(1))
        result = process.evaluate(observation(2))
        assert result.outcome == "pass" and not result.terminal
        assert process.close(EndContext(state="stopped", reason="stopped")).status == "finished"
    finally:
        process.close()


@pytest.mark.parametrize(
    "state,terminal,historical,scope",
    [
        ("running", False, False, "current"),
        ("running", False, True, "historical"),
        ("completed", True, False, "final"),
        ("completed", True, True, "final"),
        ("completed", False, False, "none"),
        ("stopped", False, False, "none"),
        ("stopped", False, True, "historical"),
        ("failed", True, True, "none"),
    ],
)
def test_common_judgment_never_turns_old_or_uncommitted_pass_into_final(
    state, terminal, historical, scope
):
    value = judgment(
        state, {"scene": {"outcome": "pass", "terminal": terminal}}, historical=historical
    )
    assert value == {
        "version": 1,
        "scope": scope,
        "outcome": "unknown" if scope == "none" else "pass",
    }
    assert judgment(state, None, historical=historical)["scope"] == "none"


@pytest.mark.parametrize("mode", ["continuous", "until_decision"])
def test_continuous_runtime_field_page_and_history_share_verdict_with_expiry(field, live, mode):
    gateway, _, _, app = field
    repository, runtime, stations, heartbeat, values = live
    category = app["config"]["plans"][0]["categories"][0]["id"]
    updated = values.model_copy(
        update={
            "request_id": uuid4(),
            "revision": 1,
            "external_code": "VALVE_A",
            "plans": [
                values.plans[0].model_copy(
                    update={
                        "plugin_id": "quantity_check",
                        "plugin_config": config(
                            mode=mode,
                            rules=[{"category_id": category, "minimum": 0, "maximum": 1000}],
                        ),
                    }
                )
            ],
        }
    )
    repository.save(updated, app["id"])
    request = uuid4()
    started = gateway.command(command(live, request))
    with repository.db.connect() as connection:
        row = repository.require_session(connection, started["session_id"])
    runtime.prepare(row)
    for sequence in (1, 2):
        assert publish(live, row, sequence)
        assert runtime.evaluate(row)
    current = runtime.latest(row["id"])
    reply = gateway.command(command(live, request, "status"))
    if mode == "until_decision":
        image_reply = gateway.command(command(live, request, "status", include_image=True))
        assert image_reply["image_requested"] and not image_reply["image_valid"]
        assert image_reply["image_remaining_ms"] == 0
        assert image_reply["valid"] and "jpeg_base64" not in image_reply["result"]
        assert current is None and reply["state"] == "completed" and reply["valid"]
        assert reply["judgment"] == {"version": 1, "scope": "final", "outcome": "pass"}
        assert repository.get_session(row["id"])["judgment"] == reply["judgment"]
        assert gateway.command(command(live, request, "stop"))["judgment"] == reply["judgment"]
        runtime.monitor_once()
        assert not runtime.scenes
        runtime.recover()
        assert repository.get_session(row["id"])["judgment"] == reply["judgment"]
        return
    assert reply["state"] == "running" and not reply["terminal"] and reply["valid"]
    assert (
        current["judgment"]
        == reply["judgment"]
        == {"version": 1, "scope": "current", "outcome": "pass"}
    )
    assert repository.get_session(row["id"])["judgment"]["scope"] == "historical"
    output = runtime.outputs[row["id"]]
    runtime.outputs[row["id"]] = OutputFrame(
        InputFrame(output.frame.jpeg, output.frame.sequence, time.monotonic() - 9), output.data
    )
    assert runtime.latest(row["id"]) is None
    stale = gateway.command(command(live, request, "status"))
    assert not stale["valid"] and stale["judgment"]["scope"] == "none"
    stopped = gateway.command(command(live, request, "stop"))
    assert stopped["judgment"]["scope"] == "none" and not stopped["valid"]
    history = repository.get_session(row["id"])
    assert history["judgment"] == {"version": 1, "scope": "historical", "outcome": "pass"}
    runtime.monitor_once()
    assert history["state"] == "stopped" and runtime.scenes == {}
