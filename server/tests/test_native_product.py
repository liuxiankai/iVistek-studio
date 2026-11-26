"""Native product initialization, durable pairing, and actual executable lifecycle."""

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import httpx
import psutil
import pytest
from conftest import free_port
from ivistek_runtime.installation.releases import write_config
from ivistek_runtime.maintenance.models import MaintenanceError
from ivistek_runtime.native_credentials import (
    export_pairing,
    prepare_credentials,
    read_credentials,
)
from ivistek_runtime.native_product import configure, default_config


@pytest.fixture
def configs(tmp_path, monkeypatch):
    monkeypatch.delenv("IVISTEK_RPC_TOKEN", raising=False)
    server = default_config(tmp_path / "server", "server")
    station = default_config(tmp_path / "station", "station")
    server_root, station_root = tmp_path / "server-secrets", tmp_path / "station-secrets"
    return server, station, server_root, station_root


def test_credentials_persist_and_shell_does_not_replace_them(configs, monkeypatch):
    server, _, root, _ = configs
    values = prepare_credentials(root, server, "server")
    monkeypatch.setenv("IVISTEK_RPC_TOKEN", "b" * 64)
    assert prepare_credentials(root, server, "server") == values
    assert read_credentials(root / "credentials.json") == values
    if os.name == "nt":
        assert values["IVISTEK_RPC_TOKEN"] not in (root / "credentials.json").read_text()
    (root / "credentials.json").write_text("corrupt")
    with pytest.raises(MaintenanceError):
        prepare_credentials(root, server, "server")
    assert (root / "credentials.json").read_text() == "corrupt"


def test_pairing_is_required_validated_and_never_silently_replaced(configs, tmp_path):
    server, station, server_root, station_root = configs
    with pytest.raises(MaintenanceError, match="尚未配对"):
        prepare_credentials(station_root, station, "station")
    assert not (station_root / "credentials.json").exists()
    values = prepare_credentials(server_root, server, "server")
    pairing = tmp_path / "pairing.json"
    export_pairing(pairing, server, values)
    assert prepare_credentials(station_root, station, "station", pairing) == values
    with pytest.raises(FileExistsError):
        export_pairing(pairing, server, values)
    content = json.loads(pairing.read_text())
    content["credentials"]["IVISTEK_RPC_TOKEN"] = "c" * 64
    pairing.write_text(json.dumps(content))
    with pytest.raises(MaintenanceError, match="已经配对"):
        prepare_credentials(station_root, station, "station", pairing)
    assert read_credentials(station_root / "credentials.json") == values
    content["platform_service_id"] = "different-platform"
    pairing.write_text(json.dumps(content))
    with pytest.raises(MaintenanceError, match="不匹配"):
        prepare_credentials(station_root, station, "station", pairing)


def test_first_launch_config_is_stable_and_explicit_missing_file_is_not_created(tmp_path):
    path, original, root = configure(tmp_path, "server", None)
    assert root == original.nodes["platform"].data_dir / ".launcher"
    assert configure(tmp_path, "server", None)[1] == original
    with pytest.raises(FileNotFoundError):
        configure(tmp_path, "server", tmp_path / "missing.toml")
    with pytest.raises(MaintenanceError, match="所属端"):
        configure(tmp_path, "station", path)


def test_invalid_initial_environment_does_not_write_secrets(configs, monkeypatch):
    server, _, root, _ = configs
    monkeypatch.setenv("IVISTEK_RPC_TOKEN", "short")
    with pytest.raises(MaintenanceError, match="格式无效"):
        prepare_credentials(root, server, "server")
    assert not (root / "credentials.json").exists()


def test_default_station_launch_opens_wizard_and_retries_failed_connection(tmp_path, monkeypatch):
    from ivistek_runtime import native_product

    monkeypatch.delenv("IVISTEK_RPC_TOKEN", raising=False)
    monkeypatch.setattr(sys, "argv", ["iVistek-station.exe"])
    calls = []

    def wizard(path, root, bundle, **kwargs):
        calls.append(kwargs)
        return default_config(bundle, "station"), {"IVISTEK_RPC_TOKEN": "x" * 64}

    starts = []

    def start(*args, **kwargs):
        starts.append(True)
        if len(starts) == 1:
            raise MaintenanceError("connection unavailable")
        return 0

    monkeypatch.setattr(
        native_product.importlib, "import_module", lambda name: SimpleNamespace(run=wizard)
    )
    monkeypatch.setattr(native_product, "run_services", start)
    assert native_product.main("station", tmp_path) == 0
    assert len(calls) == 2
    assert calls[0] == {"open_browser": True, "error": ""}
    assert calls[1]["error"] == "connection unavailable"


def test_partial_spawn_failure_cleans_owned_processes(configs, tmp_path, monkeypatch):
    from ivistek_runtime import native_product

    server, _, _, _ = configs
    bundle = tmp_path / "bundle"
    (bundle / "web").mkdir(parents=True)
    (bundle / "web/index.html").write_text("<html></html>")
    root = tmp_path / "launcher"
    (root / "control").mkdir(parents=True)
    monkeypatch.setattr(native_product, "check", lambda *args, **kwargs: [])
    original = subprocess.Popen
    started = []

    def spawn(command, **kwargs):
        if started:
            raise OSError("second process cannot start")
        child = original(
            [
                sys.executable,
                "-c",
                "import os,time; from pathlib import Path; "
                "p=Path(os.environ['IVISTEK_STOP_FILE']); "
                "exec('while not p.exists(): time.sleep(0.05)')",
            ],
            **kwargs,
        )
        started.append(child)
        return child

    monkeypatch.setattr(native_product.subprocess, "Popen", spawn)
    with pytest.raises(OSError, match="second process"):
        native_product.run_services(
            bundle,
            tmp_path / "unused.toml",
            server,
            root,
            {"IVISTEK_RPC_TOKEN": "x" * 64},
            browser=False,
        )
    assert len(started) == 1 and started[0].poll() == 0


def test_stop_during_preflight_is_not_lost(configs, tmp_path, monkeypatch):
    from ivistek_runtime import native_product

    server, _, _, _ = configs
    root = tmp_path / "launcher"
    (root / "control").mkdir(parents=True)
    bundle = tmp_path / "bundle"
    (bundle / "web").mkdir(parents=True)
    (bundle / "web/index.html").write_text("<html></html>")

    def preflight(*args, **kwargs):
        (root / "control/stop").touch()
        return []

    monkeypatch.setattr(native_product, "check", preflight)
    monkeypatch.setattr(
        native_product.subprocess, "Popen", lambda *args, **kwargs: pytest.fail("Stop was lost")
    )
    assert (
        native_product.run_services(
            bundle,
            tmp_path / "unused.toml",
            server,
            root,
            {"IVISTEK_RPC_TOKEN": "x" * 64},
            browser=False,
        )
        == 0
    )


def wait_for(predicate, timeout=60):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.1)
    pytest.fail("Native product did not reach the expected state")


def test_real_native_product_pairing_restart_and_process_cleanup(tmp_path):
    selected = os.environ.get("IVISTEK_NATIVE_SERVER")
    station_selected = os.environ.get("IVISTEK_NATIVE_STATION")
    if not selected or not station_selected:
        pytest.skip("Select both native product EXEs for isolated deployment validation")
    server_exe, station_exe = Path(selected).resolve(), Path(station_selected).resolve()
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("PYTHON", "IVISTEK_RPC"))
        and k not in {"VIRTUAL_ENV", "IVISTEK_STOP_FILE", "IVISTEK_WEB_DIR"}
    }
    server = default_config(tmp_path / "server", "server")
    for node in server.nodes.values():
        node.endpoint.address = f"127.0.0.1:{free_port()}"
    server.web.port = free_port()
    station = default_config(tmp_path / "station", "station")
    station.nodes["station"].endpoint.address = f"127.0.0.1:{free_port()}"
    station.remotes["platform"].endpoint = server.nodes["platform"].endpoint.model_copy()
    server_path, station_path = tmp_path / "server.toml", tmp_path / "station.toml"
    write_config(server_path, server)
    write_config(station_path, station)
    pairing = tmp_path / "pairing.json"
    children = []
    processes = []
    streams = []

    def command(exe, config, *args):
        return [str(exe), "--config", str(config), "--no-browser", *args]

    def invoke(exe, config, *args):
        return subprocess.run(
            command(exe, config, *args),
            env=env,
            cwd=tmp_path,
            capture_output=True,
            timeout=60,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )

    def start(exe, config, label, *args):
        log = tmp_path / f"{label}.log"
        stream = log.open("wb")
        streams.append(stream)
        process = subprocess.Popen(
            command(exe, config, *args),
            env=env,
            cwd=tmp_path,
            stdout=stream,
            stderr=stream,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        processes.append(process)

        def ready():
            output = log.read_text(encoding="utf-8", errors="replace")
            assert process.poll() is None, output
            return "服务已启动" in output

        wait_for(ready)
        children.extend(psutil.Process(process.pid).children(recursive=True))
        return process

    try:
        first = start(server_exe, server_path, "server-first")
        secret_path = server.nodes["platform"].data_dir / ".launcher/credentials.json"
        secret = read_credentials(secret_path)
        assert invoke(server_exe, server_path).returncode != 0
        assert first.poll() is None
        assert invoke(station_exe, station_path).returncode != 0
        assert invoke(server_exe, server_path, "--export-pairing", str(pairing)).returncode == 0
        peer = start(station_exe, station_path, "station-first", "--pairing-file", str(pairing))
        assert invoke(station_exe, station_path, "--stop").returncode == 0
        assert peer.wait(30) == 0
        peer = start(station_exe, station_path, "station-restart")
        with httpx.Client(trust_env=False) as client:
            assert client.get(f"http://127.0.0.1:{server.web.port}/").status_code == 200
        assert invoke(station_exe, station_path, "--stop").returncode == 0
        assert peer.wait(30) == 0
        assert invoke(server_exe, server_path, "--stop").returncode == 0
        assert first.wait(30) == 0
        assert all(not p.is_running() for p in children)
        # Reuse the same credential and all ports after a normal restart.
        second = start(server_exe, server_path, "server-restart")
        assert read_credentials(secret_path) == secret
        owned = psutil.Process(second.pid).children(recursive=True)
        # Unexpected child failure shuts down the rest of its group.
        service = next(p for p in owned if "--config" in p.cmdline() and "trainer" in p.cmdline())
        service.kill()
        assert second.wait(45) != 0
        wait_for(lambda: all(not p.is_running() for p in owned))
        # A force-closed launcher also releases children through its Windows job.
        third = start(server_exe, server_path, "server-force-close")
        owned = psutil.Process(third.pid).children(recursive=True)
        third.kill()
        third.wait(10)
        wait_for(lambda: all(not p.is_running() for p in owned), timeout=15)
    finally:
        for process in processes:
            if process.poll() is None:
                process.kill()
            process.wait(10)
        for stream in streams:
            stream.close()
        for child in children:
            try:
                if child.is_running():
                    child.kill()
            except psutil.NoSuchProcess:
                pass
        psutil.wait_procs(children, timeout=10)


@pytest.mark.parametrize("method", ["local", "code"])
def test_real_native_first_run_wizard_and_saved_restart(tmp_path, method):
    selected = os.environ.get("IVISTEK_NATIVE_SERVER")
    station_selected = os.environ.get("IVISTEK_NATIVE_STATION")
    if not selected or not station_selected:
        pytest.skip("Select both native products to validate the actual first-run wizard")
    server_exe, station_exe = Path(selected), Path(station_selected)
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("PYTHON", "IVISTEK_RPC"))
        and k not in {"VIRTUAL_ENV", "IVISTEK_STOP_FILE", "IVISTEK_WEB_DIR"}
    }
    # Isolate discovery from real developer/field services on this machine.
    env["LOCALAPPDATA"] = str(tmp_path / "account")
    server = default_config(tmp_path / "server", "server")
    for node in server.nodes.values():
        node.endpoint.address = f"127.0.0.1:{free_port()}"
    server.web.port = free_port()
    station = default_config(tmp_path / "station", "station")
    station.nodes["station"].endpoint.address = f"127.0.0.1:{free_port()}"
    station.remotes["platform"].endpoint = server.nodes["platform"].endpoint.model_copy()
    server_path, station_path = tmp_path / "server.toml", tmp_path / "station.toml"
    write_config(server_path, server)
    write_config(station_path, station)
    processes, streams, children = [], [], []

    def start(exe, config, label, *args):
        log = tmp_path / f"{label}.log"
        stream = log.open("wb")
        streams.append(stream)
        process = subprocess.Popen(
            [str(exe), "--config", str(config), "--no-browser", *args],
            env=env,
            cwd=tmp_path,
            stdout=stream,
            stderr=stream,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        processes.append(process)
        return process, log

    def ready(process, log, marker):
        def check():
            text = log.read_text(encoding="utf-8", errors="replace")
            assert process.poll() is None, text
            return marker in text

        wait_for(check)

    def stop(exe, config, process):
        result = subprocess.run(
            [str(exe), "--config", str(config), "--stop"],
            env=env,
            capture_output=True,
            timeout=45,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        assert result.returncode == 0, result.stderr.decode("utf-8", errors="replace")
        assert process.wait(30) == 0

    try:
        platform_process, platform_log = start(server_exe, server_path, "platform")
        ready(platform_process, platform_log, "服务已启动")
        children.extend(psutil.Process(platform_process.pid).children(recursive=True))
        # Stop also works while waiting for the first connection.
        cancelled, cancelled_log = start(station_exe, station_path, "cancelled", "--setup")
        ready(cancelled, cancelled_log, "工位连接设置")
        stop(station_exe, station_path, cancelled)
        assert not (station.nodes["station"].data_dir / ".launcher/credentials.json").exists()
        peer, peer_log = start(station_exe, station_path, "wizard", "--setup")
        ready(peer, peer_log, "工位连接设置")
        match = re.search(
            r"(http://127\.0\.0\.1:\d+)/#([\w-]+)", peer_log.read_text(encoding="utf-8")
        )
        assert match
        with httpx.Client(
            base_url=match[1], headers={"X-Setup-Token": match[2]}, trust_env=False, timeout=15
        ) as client:
            assert "连接你的平台" in client.get("/").text
            assert client.get("/app.js").status_code == 200
            assert client.get("/style.css").status_code == 200
            assert client.get("/api/state", headers={"X-Setup-Token": "wrong"}).status_code == 403
            state = client.get("/api/state").json()
            payload = {
                "settings": state["settings"],
                "revision": state["revision"],
                "method": method,
            }
            if method == "code":
                with httpx.Client(
                    base_url=f"http://127.0.0.1:{server.web.port}", trust_env=False
                ) as platform:
                    response = platform.post("/api/stations/connection/pairing", json={})
                    assert response.status_code == 200, response.text
                    payload["code"] = response.json()["code"]
            tested = client.post("/api/test", json=payload)
            assert tested.status_code == 200, tested.text
            result = client.post("/api/start", json=payload | {"method": "saved"})
            assert result.status_code == 200, result.text
            assert result.json()["complete"]
        ready(peer, peer_log, "服务已启动")
        children.extend(psutil.Process(peer.pid).children(recursive=True))
        secret_path = station.nodes["station"].data_dir / ".launcher/credentials.json"
        before = read_credentials(secret_path)
        stop(station_exe, station_path, peer)
        peer, peer_log = start(station_exe, station_path, "restart")
        ready(peer, peer_log, "服务已启动")
        children.extend(psutil.Process(peer.pid).children(recursive=True))
        assert read_credentials(secret_path) == before
        with httpx.Client(trust_env=False) as client:
            response = client.get(
                f"http://127.0.0.1:{server.web.port}/api/stations/{station.nodes['station'].service_id}"
            )
            assert response.status_code == 200 and response.json()["online"]
        stop(station_exe, station_path, peer)
        stop(server_exe, server_path, platform_process)
        assert all(not p.is_running() for p in children)
    finally:
        for process in processes:
            if process.poll() is None:
                process.kill()
            process.wait(10)
        for stream in streams:
            stream.close()
        for child in children:
            try:
                if child.is_running():
                    child.kill()
            except psutil.NoSuchProcess:
                pass
        psutil.wait_procs(children, timeout=10)
