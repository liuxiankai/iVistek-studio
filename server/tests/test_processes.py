import os
import subprocess
import sys
import time
from importlib.metadata import distributions

import httpx
import psutil
from conftest import free_port, sign_in_owner


def wait_for(predicate):
    deadline = time.monotonic() + 25
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.05)
    raise AssertionError("Timed out waiting for process")


def test_server_processes_share_one_launcher_lifecycle(root, tmp_path, monkeypatch):
    monkeypatch.setenv("IVISTEK_RPC_TOKEN", "isolated-process-test-token-1234567890")
    ports = {str(port): str(free_port()) for port in (8100, 45101, 45102, 45103)}
    processes = []
    descendants = []
    logs = []
    launcher = root / "shared/tools/dev.py"
    installed = {
        dist.metadata["Name"]
        for dist in distributions()
        if dist.metadata["Name"].startswith("ivistek-")
    }
    assert installed == {
        "ivistek-runtime",
        "ivistek-contracts",
        "ivistek-platform",
        "ivistek-trainer",
        "ivistek-inference",
        "ivistek-inspection-rules",
    }

    def stop(config, process):
        subprocess.run(
            [sys.executable, str(launcher), "--config", str(config), "--stop"],
            check=True,
            timeout=10,
        )
        process.wait(timeout=15)

    try:
        config = tmp_path / "server.toml"
        content = (root / "deploy/server.toml").read_text(encoding="utf-8")
        for before, after in ports.items():
            content = content.replace(before, after)
        content = content.replace("../server/var/", f"{tmp_path.as_posix()}/server/")
        config.write_text(content, encoding="utf-8")
        output = tmp_path / "server.log"
        log = output.open("wb")
        logs.append(log)
        process = subprocess.Popen(
            [sys.executable, str(launcher), "--config", str(config)],
            stdout=log,
            stderr=log,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        processes.append((config, process))
        wait_for(
            lambda output=output, process=process: b"READY " in output.read_bytes()
            or process.poll() is not None
        )
        assert process.poll() is None, output.read_text(encoding="utf-8", errors="replace")
        descendants.extend(psutil.Process(process.pid).children(recursive=True))
        with httpx.Client(base_url=f"http://127.0.0.1:{ports['8100']}", trust_env=False) as client:
            sign_in_owner(client)
            status = client.get(f"http://127.0.0.1:{ports['8100']}/api/system", timeout=5).json()
        assert "mode" not in status
        assert {s["role"] for s in status["services"]} == {"platform", "trainer", "inference"}
        assert all(s["state"] == "online" for s in status["services"])
        duplicate = subprocess.run(
            [sys.executable, str(launcher), "--config", str(config)],
            capture_output=True,
            timeout=10,
        )
        assert duplicate.returncode == 1
        inference = next(
            p
            for p in descendants
            if p.is_running() and "ivistek_inference" in p.cmdline() and not p.children()
        )
        inference.terminate()
        processes[0][1].wait(timeout=15)
        assert processes[0][1].returncode == 1
    finally:
        for config, process in reversed(processes):
            if process.poll() is None:
                stop(config, process)
        for log in logs:
            log.close()
    wait_for(lambda: all(not p.is_running() for p in descendants))
    assert not (root / "var").exists()
