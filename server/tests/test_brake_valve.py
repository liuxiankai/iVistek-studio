"""Assembly evidence cannot infer unseen parts or accept incomplete/stale observations."""

from copy import deepcopy

import pytest
from ivistek_platform.modules.detection.scene_process import SceneProcess
from ivistek_plugin_sdk import Category, ObjectDetection, Observation
from ivistek_scene_brake_valve import BrakeValvePlugin

CATEGORIES = tuple(
    Category(id=name, name=name, description=name, color="#2563eb", class_index=index)
    for index, name in enumerate(("a", "b", "c", "wrong", "empty_a", "empty_b"))
)
BOXES = {"a": (0.3, 0.3, 0.2, 0.2), "b": (0.25, 0.25, 0.4, 0.4), "c": (0.1, 0.1, 0.8, 0.8)}


def configuration(count=2):
    names = ["a", "b", "c"][:count]
    return {
        "parts": [
            {
                "id": name,
                "name": f"Part {name}",
                "category_id": name,
                "box": BOXES[name],
                "empty_category_id": f"empty_{name}" if name != "c" else None,
            }
            for name in names
        ],
        "steps": [
            {
                "id": f"step-{name}",
                "name": f"Install {name}",
                "required": [name],
                "forbidden": ["wrong"],
                "timeout_seconds": 30,
            }
            for name in names
        ],
        "covers": [
            {"covering": names[index], "covered": names[index - 1]} for index in range(1, count)
        ],
    }


def observation(seq, *names, elapsed=None, truncated=False, confidence=0.9, boxes=None):
    detected = []
    for name in names:
        coordinates = (boxes or {}).get(name, BOXES.get(name.removeprefix("empty_"), BOXES["a"]))
        detected.append(
            ObjectDetection(
                category_id=name,
                confidence=confidence,
                x=coordinates[0],
                y=coordinates[1],
                width=coordinates[2],
                height=coordinates[3],
            )
        )
    return Observation(
        task="detect",
        sequence=seq,
        elapsed_seconds=elapsed if elapsed is not None else seq * 0.2,
        detections=tuple(detected),
        truncated=truncated,
    )


def scene(count=2, **changes):
    return BrakeValvePlugin().create(configuration(count) | changes, CATEGORIES)


def feed(target, start, *names):
    results = [target.evaluate(observation(seq, *names)) for seq in range(start, start + 3)]
    return results[-1]


def test_ordered_steps_require_direct_confirmation_then_allow_geometric_cover():
    target = scene()
    result = feed(target, 1, "a")
    assert result.outcome == "incomplete" and not result.terminal
    assert len(result.details["completed"]) == 1
    result = feed(target, 4, "b")
    assert result.terminal and result.outcome == "pass"
    assert result.details["parts"][0]["state"] == "covered"
    assert result.details["parts"][0]["covering"] == "b"
    assert len(result.details["completed"]) == 2


def test_cover_never_creates_evidence_for_unseen_inner_part():
    target = scene()
    for seq in range(1, 10):
        result = target.evaluate(observation(seq, "b"))
        assert not result.terminal and not result.details["completed"]
    result = target.evaluate(observation(10, "b", elapsed=31))
    assert result.terminal and result.outcome == "fail"
    assert "时限" in result.message


def test_old_part_disappearance_without_coverage_blocks_later_step():
    target = scene(covers=[])
    feed(target, 1, "a")
    result = feed(target, 4, "b")
    assert not result.terminal
    assert result.details["parts"][0]["state"] == "unconfirmed"
    assert feed(target, 7, "a", "b").outcome == "pass"


def test_transitive_coverage_requires_current_supported_top_part():
    target = scene(3)
    feed(target, 1, "a")
    feed(target, 4, "b")
    result = target.evaluate(observation(7))
    assert result.details["parts"][0]["state"] == "unconfirmed"
    assert result.details["confirm_hits"] == 0
    result = feed(target, 8, "c")
    assert result.outcome == "pass"
    assert [item["state"] for item in result.details["parts"]] == ["covered", "covered", "visible"]


def test_positive_empty_coverer_revokes_descendant_history():
    target = scene(3)
    feed(target, 1, "a")
    feed(target, 4, "b")
    feed(target, 7, "empty_b")
    assert "a" not in target.confirmed and "b" not in target.confirmed
    result = feed(target, 10, "c")
    assert not result.terminal
    assert result.details["parts"][0]["state"] == "unconfirmed"


def test_observation_gap_invalidates_hidden_installation_history():
    target = scene()
    feed(target, 1, "a")
    result = target.evaluate(observation(4, "b", elapsed=5))
    assert result.details["confirm_hits"] == 0
    assert not target.confirmed
    assert result.details["parts"][0]["state"] == "unconfirmed"


def test_configured_cover_still_requires_actual_geometric_overlap():
    config = configuration()
    config["parts"][1]["box"] = [0.65, 0.65, 0.2, 0.2]
    target = BrakeValvePlugin().create(config, CATEGORIES)
    feed(target, 1, "a")
    for seq in range(4, 7):
        result = target.evaluate(observation(seq, "b", boxes={"b": (0.65, 0.65, 0.2, 0.2)}))
        assert not result.terminal
        assert result.details["parts"][0]["state"] == "unconfirmed"


def test_position_confidence_incomplete_and_gap_cannot_accumulate_pass():
    target = scene(1)
    for seq in range(1, 4):
        result = target.evaluate(observation(seq, "a", boxes={"a": (0.01, 0.01, 0.2, 0.2)}))
        assert result.details["confirm_hits"] == 0
    assert target.evaluate(observation(4, "a", confidence=0.2)).details["confirm_hits"] == 0
    target.evaluate(observation(5, "a"))
    assert target.evaluate(observation(6, "a", truncated=True)).details["confirm_hits"] == 0
    target.evaluate(observation(7, "a"))
    target.evaluate(observation(8, "a"))
    assert target.evaluate(observation(9, "a", elapsed=5)).details["confirm_hits"] == 1
    with pytest.raises(ValueError):
        target.evaluate(observation(9, "a", elapsed=6))
    with pytest.raises(ValueError):
        target.evaluate(observation(10, "a", elapsed=4))
    assert not target.evaluate(observation(10, "a", elapsed=5.2)).terminal
    assert target.evaluate(observation(11, "a", elapsed=5.4)).outcome == "pass"


def test_forbidden_class_requires_stability_and_empty_conflict_blocks_success():
    target = scene(1)
    result = feed(target, 1, "a", "empty_a")
    assert result.details["confirm_hits"] == 0 and not result.terminal
    target.evaluate(observation(4, "a", "wrong"))
    target.evaluate(observation(5, "a"))
    result = feed(target, 6, "a", "wrong")
    assert result.terminal and result.outcome == "fail"
    assert result.details["forbidden"] == ["wrong"]


@pytest.mark.parametrize(
    "mutation",
    [
        lambda c: c["parts"][0].update(category_id="unknown"),
        lambda c: c["parts"][0].update(box=[0.8, 0.1, 0.4, 0.4]),
        lambda c: c["parts"][0].update(empty_category_id="b"),
        lambda c: c["steps"][1].update(required=["a"]),
        lambda c: c["steps"][1].update(forbidden=["a"]),
        lambda c: c["covers"].append({"covering": "a", "covered": "b"}),
        lambda c: c["covers"].append({"covering": "b", "covered": "a"}),
        lambda c: c.update(confirm_frames=1),
        lambda c: c.update(mode="guess"),
        lambda c: c.update(unrecognized_option=True),
        lambda c: c["parts"][1].update(category_id="a", box=BOXES["a"]),
    ],
)
def test_invalid_configuration_is_rejected(mutation):
    value = deepcopy(configuration())
    mutation(value)
    with pytest.raises(ValueError):
        BrakeValvePlugin().validate(value, CATEGORIES)


def test_one_detection_cannot_confirm_multiple_positions_of_same_category():
    config = configuration(2)
    config["parts"][1].update(category_id="a", box=(0.6, 0.6, 0.2, 0.2), empty_category_id=None)
    config["steps"] = [{"id": "both", "name": "two bolts", "required": ["a", "b"]}]
    config["covers"] = []
    target = BrakeValvePlugin().create(config, CATEGORIES)
    assert not feed(target, 1, "a").terminal
    result = None
    for seq in range(4, 7):
        frame = observation(seq, "a")
        second = ObjectDetection(
            category_id="a", confidence=0.9, x=0.6, y=0.6, width=0.2, height=0.2
        )
        result = target.evaluate(
            frame.model_copy(update={"detections": (*frame.detections, second)})
        )
    assert result.outcome == "pass"


def test_installed_plugin_runs_in_isolated_process_and_new_session_has_no_history():
    first = SceneProcess("brake_valve", "1.2.0", configuration(), CATEGORIES, lambda: False)
    second = SceneProcess("brake_valve", "1.2.0", configuration(), CATEGORIES, lambda: False)
    try:
        feed(first, 1, "a")
        assert feed(first, 4, "b").outcome == "pass"
        assert not feed(second, 1, "b").terminal
    finally:
        first.close()
        second.close()


def test_continuous_pass_is_revoked_and_reconfirmed_without_duplicate_steps():
    target = scene(mode="continuous")
    feed(target, 1, "a")
    result = feed(target, 4, "b")
    assert result.outcome == "pass" and not result.terminal
    assert result.details["mode"] == "continuous"
    assert target.evaluate(observation(7)).outcome == "incomplete"
    assert target.evaluate(observation(8, "b")).outcome == "incomplete"
    result = feed(target, 9, "b")
    assert result.outcome == "pass" and not result.terminal
    assert len(result.details["completed"]) == 2
    assert result.details["parts"][0]["confirmed_sequence"] == 3
    assert result.details["parts"][1]["confirmed_sequence"] == 11


def test_empty_evidence_revokes_cover_chain_and_direct_reinspection_can_rebuild_it():
    target = scene(3, mode="continuous")
    feed(target, 1, "a")
    feed(target, 4, "b")
    assert feed(target, 7, "c").outcome == "pass"
    result = feed(target, 10, "empty_b", "c")
    assert not result.terminal and result.outcome == "incomplete"
    assert not {"a", "b"} & target.confirmed.keys()
    assert result.details["parts"][0]["revoked_reason"] == "empty"
    assert feed(target, 13, "c").outcome == "incomplete"
    # Rebuild one layer at a time; all parts need not be simultaneously visible.
    assert feed(target, 16, "a").outcome == "incomplete"
    assert target.confirmed.keys() >= {"a"}
    assert feed(target, 19, "b").outcome == "incomplete"
    result = feed(target, 22, "c")
    assert result.outcome == "pass" and not result.terminal
    assert len(result.details["completed"]) == 3
    assert all(not part["revoked_reason"] for part in result.details["parts"])


@pytest.mark.parametrize("truncated", [False, True])
def test_continuous_gap_or_truncation_invalidates_hidden_evidence(truncated):
    target = scene(mode="continuous")
    feed(target, 1, "a")
    feed(target, 4, "b")
    elapsed = 1.4 if truncated else 5
    result = target.evaluate(observation(7, "b", elapsed=elapsed, truncated=truncated))
    assert result.outcome == "incomplete" and not result.terminal
    inner = result.details["parts"][0]
    assert not inner["confirmed"] and inner["confirmed_sequence"] is None
    assert inner["revoked_reason"] == ("truncated" if truncated else "gap")
    for sequence in range(8, 12):
        result = target.evaluate(observation(sequence, "b", elapsed=elapsed + (sequence - 7) * 0.2))
        assert result.outcome == "incomplete"


def test_continuous_timeout_is_recoverable_and_loss_after_pass_starts_a_new_deadline():
    target = scene(1, mode="continuous", max_gap_seconds=10)
    target.config.steps[0].timeout_seconds = 5
    target.evaluate(observation(1, elapsed=0))
    result = target.evaluate(observation(2, elapsed=6))
    assert result.outcome == "fail" and not result.terminal
    for seq in range(3, 6):
        result = target.evaluate(observation(seq, "a", elapsed=6 + seq * 0.2))
    assert result.outcome == "pass" and not result.terminal
    assert target.evaluate(observation(6, elapsed=8)).outcome == "incomplete"
    assert target.evaluate(observation(7, elapsed=12)).outcome == "incomplete"
    assert target.evaluate(observation(8, elapsed=13)).outcome == "fail"
    for seq in range(9, 12):
        result = target.evaluate(observation(seq, "a", elapsed=13 + seq * 0.2))
    assert result.outcome == "pass" and len(result.details["completed"]) == 1


def test_continuous_forbidden_failure_recovers_and_tracks_each_class_independently():
    value = configuration(1) | {"mode": "continuous"}
    value["steps"][0]["forbidden"] = ["wrong", "c"]
    target = BrakeValvePlugin().create(value, CATEGORIES)
    for seq, wrong in enumerate(["wrong", "c", "wrong", "c"], 1):
        assert target.evaluate(observation(seq, "a", wrong)).outcome == "incomplete"
    result = feed(target, 5, "a", "wrong")
    assert result.outcome == "fail" and not result.terminal
    assert feed(target, 8, "a").outcome == "pass"


def test_single_glimpse_cannot_rebuild_revoked_direct_evidence_and_conflict_blocks_it():
    target = scene(mode="continuous")
    feed(target, 1, "a")
    feed(target, 4, "b")
    feed(target, 7, "empty_a", "b")
    target.evaluate(observation(10, "a", "b"))
    result = feed(target, 11, "b")
    assert result.outcome == "incomplete" and "a" not in target.confirmed
    feed(target, 14, "a", "empty_a", "b")
    assert "a" not in target.confirmed
    assert feed(target, 17, "a", "b").outcome == "pass"


def test_continuous_isolated_process_never_converts_stop_into_final_pass():
    from ivistek_plugin_sdk import EndContext

    process = SceneProcess(
        "brake_valve", "1.2.0", configuration(1) | {"mode": "continuous"}, CATEGORIES, lambda: False
    )
    try:
        result = feed(process, 1, "a")
        assert result.outcome == "pass" and not result.terminal
        report = process.close(EndContext(state="stopped", reason="replaced"))
        assert report.status == "finished" and report.details["mode"] == "continuous"
    finally:
        process.close()
