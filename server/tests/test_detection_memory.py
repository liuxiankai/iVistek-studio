"""Observed objects are retained per session, never summed across video frames."""

import pytest
from ivistek_platform.modules.detection.scene_process import SceneProcess
from ivistek_plugin_sdk import Category, EndContext, ObjectDetection, Observation
from ivistek_scene_detection import DetectionPlugin

CATEGORIES = tuple(
    Category(id=name, name=name, color="#3366ff", class_index=index)
    for index, name in enumerate(("ring", "spring"))
)


def observation(sequence, *names, truncated=False):
    return Observation(
        task="detect",
        sequence=sequence,
        elapsed_seconds=sequence,
        truncated=truncated,
        detections=tuple(
            ObjectDetection(category_id=name, confidence=0.9, x=0.1, y=0.1, width=0.2, height=0.2)
            for name in names
        ),
    )


def test_disappearance_and_lower_counts_never_revoke_or_double_count():
    scene = DetectionPlugin().create({}, CATEGORIES)
    original = scene.evaluate(observation(1, "ring"))
    assert original.counts == {"ring": 1, "spring": 0}
    assert scene.evaluate(observation(2, "ring")).counts == original.counts
    assert scene.evaluate(observation(3, "spring", "spring")).counts == {"ring": 1, "spring": 2}
    assert scene.evaluate(observation(4, "spring")).counts == {"ring": 1, "spring": 2}
    # Gaps and zero detections do not undo previously observed objects.
    result = scene.evaluate(observation(999))
    assert result.counts == {"ring": 1, "spring": 2}
    assert result.outcome == "pass" and not result.terminal
    assert original.counts == {"ring": 1, "spring": 0}
    assert scene.finish(EndContext(state="stopped", reason="replaced"))["counts"] == result.counts
    assert DetectionPlugin().create({}, CATEGORIES).evaluate(observation(1)).counts == {
        "ring": 0,
        "spring": 0,
    }


def test_invalid_frame_is_atomic_and_partial_frame_preserves_known_observations():
    scene = DetectionPlugin().create({}, CATEGORIES)
    scene.evaluate(observation(1, "ring"))
    with pytest.raises(ValueError, match="未配置类别"):
        scene.evaluate(observation(2, "spring", "unknown"))
    result = scene.evaluate(observation(2))
    assert result.counts == {"ring": 1, "spring": 0}
    with pytest.raises(ValueError, match="递增"):
        scene.evaluate(observation(2, "spring", "spring"))
    result = scene.evaluate(observation(3, "spring", truncated=True))
    assert result.counts == {"ring": 1, "spring": 1}
    assert result.outcome == "pass"
    assert scene.evaluate(observation(4)).counts == result.counts


def test_isolated_plugin_process_retains_results_and_new_process_starts_empty():
    plugin = DetectionPlugin()
    assert plugin.capabilities.stateful
    for _ in range(2):
        process = SceneProcess(plugin.id, plugin.version, {}, CATEGORIES, lambda: False)
        try:
            assert process.evaluate(observation(1)).counts == {"ring": 0, "spring": 0}
            process.evaluate(observation(2, "ring"))
            assert process.evaluate(observation(3)).counts == {"ring": 1, "spring": 0}
        finally:
            process.close()


def test_final_candidate_lists_missing_and_requires_reliable_negative_evidence():
    scene = DetectionPlugin().create({}, CATEGORIES)
    partial = scene.evaluate(observation(1, "ring", truncated=True))
    assert partial.outcome == "incomplete" and partial.on_end is None
    missing = scene.evaluate(observation(2))
    assert missing.outcome == "fail" and missing.on_end.outcome == "fail"
    assert missing.details["missing"] == ["spring"]
    assert "spring" in missing.message
    complete = scene.evaluate(observation(3, "spring", truncated=True))
    assert complete.outcome == "pass" and complete.on_end.outcome == "pass"
    assert complete.details["missing"] == []
    assert len(complete.details["checks"]) == 2
    assert scene.evaluate(observation(4)).on_end.outcome == "pass"
    scene.close()
    assert scene.evaluate(observation(1)).on_end.outcome == "fail"


def test_large_missing_list_keeps_all_checks_without_exceeding_message_limit():
    categories = tuple(
        Category(
            id=f"part_{i}",
            name=f"part_{i}",
            description="长零件名称" * 15,
            color="#3366ff",
            class_index=i,
        )
        for i in range(64)
    )
    scene = DetectionPlugin().create({}, categories)
    result = scene.evaluate(observation(1))
    assert result.outcome == "fail" and result.on_end.outcome == "fail"
    assert len(result.message) <= 300
    assert len(result.details["missing"]) == len(result.details["checks"]) == 64
