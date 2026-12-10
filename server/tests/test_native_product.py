"""Native product initialization, credential storage, and actual executable lifecycle."""

import os
import subprocess
import sys
import time
from pathlib import Path

import httpx
import psutil
import pytest
from conftest import free_port
from ivistek_runtime.installation.releases import write_config
from ivistek_runtime.maintenance.models import MaintenanceError
from ivistek_runtime.native_credentials import (
    prepare_credentials,
    read_credentials,
)
from ivistek_runtime.native_product import configure, default_config


@pytest.fixture
def configs(tmp_path, monkeypatch):
    monkeypatch.delenv("IVISTEK_RPC_TOKEN", raising=False)
    server = default_config(tmp_path / "server", "server")
    return server, tmp_path / "server-secrets"


def test_credentials_persist_and_shell_does_not_replace_them(configs, monkeypatch):
    server, root = configs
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


def test_first_launch_config_is_stable_and_explicit_missing_file_is_not_created(tmp_path):
    _, original, root = configure(tmp_path, "server", None)
    assert root == original.nodes["platform"].data_dir / ".launcher"
    assert configure(tmp_path, "server", None)[1] == original
    with pytest.raises(FileNotFoundError):
        configure(tmp_path, "server", tmp_path / "missing.toml")


def test_invalid_initial_environment_does_not_write_secrets(configs, monkeypatch):
    server, root = configs
    monkeypatch.setenv("IVISTEK_RPC_TOKEN", "short")
    with pytest.raises(MaintenanceError, match="格式无效"):
        prepare_credentials(root, server, "server")
    assert not (root / "credentials.json").exists()


def test_partial_spawn_failure_cleans_owned_processes(configs, tmp_path, monkeypatch):
    from ivistek_runtime import native_product

    server, _ = configs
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

    server, _ = configs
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


def test_real_native_product_restart_and_process_cleanup(tmp_path):
    selected = os.environ.get("IVISTEK_NATIVE_SERVER")
    if not selected:
        pytest.skip("Select the native server executable for isolated deployment validation")
    server_exe = Path(selected).resolve()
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
    server_path = tmp_path / "server.toml"
    write_config(server_path, server)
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
        with httpx.Client(trust_env=False) as client:
            assert client.get(f"http://127.0.0.1:{server.web.port}/").status_code == 200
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
