"""Required-list semantics, independent of routing, product types and device protocols."""

import pytest
from ivistek_plugin_sdk import Category, ObjectDetection, Observation
from ivistek_scene_presence import PresencePlugin

CATEGORIES = (
    Category(id="a", name="A01", description="Part A", color="#123456", class_index=0),
    Category(id="b", name="B01", color="#654321", class_index=1),
)


def observation(sequence, *ids, truncated=False):
    return Observation(
        task="detect",
        sequence=sequence,
        truncated=truncated,
        detections=tuple(
            ObjectDetection(category_id=id, confidence=0.9, x=0.1, y=0.1, width=0.2, height=0.2)
            for id in ids
        ),
    )


def scene(quantity=1):
    return PresencePlugin().create(
        {"required": [{"category_id": "a", "quantity": quantity}]}, CATEGORIES
    )


def test_seen_retained_counts_peak_not_sum_and_sessions_are_isolated():
    first, fresh = scene(2), scene(2)
    assert first.evaluate(observation(1, "a")).on_end.outcome == "fail"
    repeated = first.evaluate(observation(2, "a"))
    assert repeated.counts["a"] == 1 and repeated.outcome == "incomplete"
    assert first.evaluate(observation(3, "a", "a")).on_end.outcome == "pass"
    removed = first.evaluate(observation(4))
    assert removed.counts["a"] == 2 and removed.on_end.outcome == "pass"
    assert not removed.terminal
    assert fresh.evaluate(observation(1)).on_end.outcome == "fail"


def test_partial_negative_is_not_evidence_of_absence_but_positive_is_retained():
    partial = scene()
    assert partial.evaluate(observation(1, truncated=True)).on_end is None
    assert partial.evaluate(observation(2, "a", truncated=True)).on_end.outcome == "pass"
    missing = scene()
    assert missing.evaluate(observation(1)).on_end.outcome == "fail"


def test_bad_observation_does_not_mutate_seen_history():
    current = scene(2)
    current.evaluate(observation(1, "a"))
    with pytest.raises(ValueError):
        current.evaluate(observation(2, "a", "a", "unknown"))
    with pytest.raises(ValueError):
        current.evaluate(observation(1, "a", "a"))
    assert current.evaluate(observation(2)).counts["a"] == 1
    current.close()
    assert current.evaluate(observation(1)).counts["a"] == 0


@pytest.mark.parametrize(
    "config",
    [
        {},
        {"required": []},
        {"required": [{"category_id": "unknown"}]},
        {"required": [{"category_id": "a"}, {"category_id": "a"}]},
        {"required": [{"category_id": "a", "quantity": value} for value in [0]]},
        {"required": [{"category_id": "a", "quantity": True}]},
        {"required": [{"category_id": "a", "quantity": 1001}]},
        {"required": [{"category_id": "a", "extra": 1}]},
        {"required": [{"category_id": "a"}], "extra": 1},
    ],
)
def test_invalid_requirements_rejected(config):
    with pytest.raises(ValueError):
        PresencePlugin().validate(config, CATEGORIES)
