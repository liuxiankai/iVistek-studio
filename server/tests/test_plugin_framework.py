"""Scene-independent plugin discovery, lifecycle faults and bounded process cleanup."""

import json
import threading
import time
from types import SimpleNamespace

import psutil
import pytest
from ivistek_platform.modules.detection import plugins
from ivistek_platform.modules.detection.scene_process import PluginError, SceneProcess
from ivistek_platform.modules.projects.models import BusinessError
from ivistek_plugin_sdk import Category, EndContext, Observation, manifest
from ivistek_scene_detection import DetectionPlugin

CATEGORIES = (Category(id="a", name="part", color="#123456", class_index=0),)


def test_bad_and_duplicate_plugins_are_disabled_without_loading_duplicates(monkeypatch, caplog):
    def broken():
        raise RuntimeError("SECRET-MUST-NOT-LEAK")

    def duplicate():
        pytest.fail("Duplicate entries must not execute any code")

    monkeypatch.setattr(
        plugins,
        "entry_points",
        lambda **_: [
            SimpleNamespace(name="object_detection", load=lambda: DetectionPlugin),
            SimpleNamespace(name="broken", load=broken),
            SimpleNamespace(name="duplicate", load=duplicate),
            SimpleNamespace(name="duplicate", load=duplicate),
            SimpleNamespace(name="wrong_name", load=lambda: DetectionPlugin),
        ],
    )
    registry = plugins.Plugins()
    assert [item["id"] for item in registry.list()] == ["object_detection"]
    assert set(registry.unavailable) == {"broken", "duplicate", "wrong_name"}
    assert "SECRET-MUST-NOT-LEAK" not in json.dumps(registry.diagnostics()) + caplog.text
    with pytest.raises(BusinessError):
        registry.get("duplicate")


@pytest.mark.parametrize(
    "field,value", [("api_version", 1), ("tasks", ("segment",)), ("config_version", 0)]
)
def test_unsupported_contract_is_not_advertised(monkeypatch, field, value):
    plugin = DetectionPlugin()
    setattr(plugin, field, value)
    monkeypatch.setattr(
        plugins,
        "entry_points",
        lambda **_: [SimpleNamespace(name=plugin.id, load=lambda: lambda: plugin)],
    )
    registry = plugins.Plugins()
    assert not registry.list() and not registry.diagnostics()[0]["available"]


@pytest.fixture
def extension(tmp_path, monkeypatch):
    # A synthetic installed package exercises the actual spawn/entry-point boundary.
    (tmp_path / "fixture_scene.py").write_text(
        """
import time
from ivistek_plugin_sdk import Capabilities, SceneResult
class FixtureScene:
    def __init__(self, config): self.config, self.calls = config, 0
    def evaluate(self, observation):
        if self.config.get("mode") == "slow_evaluate": time.sleep(20)
        if self.config.get("mode") == "bad_output": return {"bad": True}
        self.calls += 1
        return SceneResult(outcome="observed", message="fixture", counts={})
    def finish(self, context):
        if self.config.get("mode") == "slow_finish": time.sleep(20)
        if self.config.get("mode") == "fail_finish": raise RuntimeError("PRIVATE")
        if self.config.get("mode") == "large_finish": return {"data":"x"*600000}
        return {"calls":self.calls,"reason":context.reason}
    def close(self):
        if self.config.get("mode") == "slow_close": time.sleep(20)
        if self.config.get("mode") == "fail_close": raise RuntimeError("PRIVATE")
class FixturePlugin:
    id="fixture_scene"
    version="1.0.0"
    api_version=2
    config_version=1
    result_version=1
    name="Fixture"
    description="Generic contract test"
    tasks=("detect",)
    capabilities=Capabilities(stateful=True)
    def validate(self, config, categories): return config
    def create(self, config, categories): return FixtureScene(config)
""",
        encoding="utf-8",
    )
    distribution = tmp_path / "fixture_scene-1.0.0.dist-info"
    distribution.mkdir()
    (distribution / "METADATA").write_text(
        "Metadata-Version: 2.1\nName: fixture-scene\nVersion: 1.0.0\n"
    )
    (distribution / "entry_points.txt").write_text(
        "[ivistek.scenes]\nfixture_scene = fixture_scene:FixturePlugin\n"
    )
    monkeypatch.syspath_prepend(str(tmp_path))
    return "fixture_scene"


def test_isolated_session_finishes_once_and_does_not_share_history(extension):
    scenes = [SceneProcess(extension, "1.0.0", {}, CATEGORIES, lambda: False) for _ in range(2)]
    processes = [psutil.Process(scene.process.pid) for scene in scenes]
    try:
        scenes[0].evaluate(Observation(task="detect", sequence=1, detections=()))
        context = EndContext(state="stopped", reason="replaced")
        report = scenes[0].close(context)
        assert report.status == "finished" and report.details == {"calls": 1, "reason": "replaced"}
        assert scenes[0].close() == report
        assert scenes[1].close(context).details["calls"] == 0
    finally:
        for scene in scenes:
            scene.close()
    assert all(not process.is_running() for process in processes)


def test_reply_before_sender_exits_does_not_kill_healthy_plugin(extension, monkeypatch):
    scene = SceneProcess(extension, "1.0.0", {}, CATEGORIES, lambda: False)
    original = scene.pipe.send_bytes

    def delayed_sender(content):
        original(content)
        # Simulate a sender descheduled after the OS delivered its complete message.
        time.sleep(0.15)

    monkeypatch.setattr(scene.pipe, "send_bytes", delayed_sender)
    try:
        for sequence in range(1, 4):
            result = scene.evaluate(Observation(task="detect", sequence=sequence, detections=()))
            assert result.outcome == "observed"
            assert scene.process.is_alive()
        assert scene.close().details["calls"] == 3
    finally:
        scene.close()


def test_disconnected_plugin_reports_actionable_safe_error(extension):
    scene = SceneProcess(extension, "1.0.0", {}, CATEGORIES, lambda: False)
    scene.process.kill()
    scene.process.join(5)
    try:
        with pytest.raises(PluginError, match="插件.*(中断|退出)"):
            scene.evaluate(Observation(task="detect", sequence=1, detections=()))
        assert scene.broken
    finally:
        assert scene.close().status == "unavailable"


@pytest.mark.parametrize(
    "mode", ["slow_finish", "fail_finish", "large_finish", "slow_close", "fail_close"]
)
def test_finish_failure_is_bounded_sanitized_and_process_is_reaped(extension, mode):
    scene = SceneProcess(extension, "1.0.0", {"mode": mode}, CATEGORIES, lambda: False)
    process = psutil.Process(scene.process.pid)
    started = time.monotonic()
    report = scene.close(EndContext(state="failed", reason="failed"))
    assert time.monotonic() - started < 6
    assert report.status == "failed" and "PRIVATE" not in report.model_dump_json()
    assert not process.is_running()


def test_cancellation_during_evaluation_never_consumes_old_reply_as_finish(extension):
    scene = SceneProcess(extension, "1.0.0", {"mode": "slow_evaluate"}, CATEGORIES, lambda: False)
    process = psutil.Process(scene.process.pid)
    failures = []

    def evaluate():
        try:
            scene.evaluate(Observation(task="detect", sequence=1, detections=()))
        except Exception as error:
            failures.append(error)

    thread = threading.Thread(target=evaluate)
    thread.start()
    time.sleep(0.15)
    report = scene.close()
    thread.join(5)
    assert not thread.is_alive() and isinstance(failures[0], InterruptedError)
    # Windows PID enumeration can briefly outlive the joined process handle.
    # Still require bounded termination and disappearance, not a fixed sleep.
    process.wait(timeout=1)
    assert report.status == "unavailable" and not process.is_running()


def test_contract_change_between_discovery_and_worker_is_rejected(extension):
    description = plugins.Plugins().contract(extension)
    description["result_version"] = 7
    with pytest.raises(PluginError):
        SceneProcess(extension, "1.0.0", {}, CATEGORIES, lambda: False, contract=description)


def test_frozen_contract_requires_explicit_resave():
    registry = plugins.Plugins()
    plugin = registry.get("object_detection")
    config = {
        "plugin_id": plugin.id,
        "plugin_version": plugin.version,
        "plugin_contract": manifest(plugin).model_dump(mode="json"),
    }
    assert registry.require_contract(config) is plugin
    config["plugin_contract"]["config_version"] = 9
    with pytest.raises(BusinessError):
        registry.require_contract(config)
