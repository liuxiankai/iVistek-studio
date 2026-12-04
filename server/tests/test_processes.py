import json
import os
import subprocess
import sys
import time

import httpx
import psutil
from conftest import free_port, sign_in_owner
from ivistek_platform.status import inspect
from ivistek_runtime.config import load


def wait_for(predicate):
    deadline = time.monotonic() + 25
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.05)
    raise AssertionError("Timed out waiting for process")


def test_server_and_station_are_independent_process_groups(root, tmp_path, monkeypatch):
    monkeypatch.setenv("IVISTEK_RPC_TOKEN", "isolated-process-test-token-1234567890")
    ports = {str(port): str(free_port()) for port in (8100, 45101, 45102, 45103, 45104)}
    processes = []
    descendants = []
    logs = []
    launcher = root / "shared/tools/dev.py"
    binaries = {
        side: root / side / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        for side in ("server", "station")
    }
    for side, binary in binaries.items():
        result = subprocess.run(
            [
                str(binary),
                "-c",
                'import importlib.metadata as m,json; print(json.dumps(sorted(d.metadata["Name"] for d in m.distributions() if d.metadata["Name"].startswith("ivistek-"))))',
            ],
            capture_output=True,
            text=True,
            check=True,
            timeout=10,
        )
        installed = set(json.loads(result.stdout))
        expected = {"ivistek-runtime", "ivistek-contracts"} | (
            {"ivistek-station"}
            if side == "station"
            else {
                "ivistek-platform",
                "ivistek-trainer",
                "ivistek-inference",
                "ivistek-plugin-sdk",
                "ivistek-scene-detection",
                "ivistek-scene-brake-valve",
                "ivistek-scene-quantity",
                "ivistek-scene-presence",
                "ivistek-scene-label",
            }
        )
        assert installed == expected

    def stop(config, process):
        subprocess.run(
            [sys.executable, str(launcher), "--config", str(config), "--stop"],
            check=True,
            timeout=10,
        )
        process.wait(timeout=15)

    try:
        for mode in ("server", "station"):
            config = tmp_path / f"{mode}.toml"
            content = (root / f"deploy/{mode}.toml").read_text(encoding="utf-8")
            for before, after in ports.items():
                content = content.replace(before, after)
            for side in ("server", "station"):
                content = content.replace(f"../{side}/var/", f"{tmp_path.as_posix()}/data/{side}/")
            config.write_text(content, encoding="utf-8")
            output = tmp_path / f"{mode}.log"
            log = output.open("wb")
            logs.append(log)
            process = subprocess.Popen(
                [str(binaries[mode]), str(launcher), "--config", str(config)],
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
        station_config, station_process = processes[1]
        duplicate = subprocess.run(
            [sys.executable, str(launcher), "--config", str(station_config)],
            capture_output=True,
            timeout=10,
        )
        assert duplicate.returncode == 1
        node = load(station_config).nodes["station"]
        assert inspect("station", node).state == "online"
        inference = next(
            p
            for p in descendants
            if p.is_running() and "ivistek_inference" in p.cmdline() and not p.children()
        )
        inference.terminate()
        processes[0][1].wait(timeout=15)
        assert processes[0][1].returncode == 1
        assert inspect("station", node).state == "online"
        stop(station_config, station_process)
        assert station_process.returncode == 0
    finally:
        for config, process in reversed(processes):
            if process.poll() is None:
                stop(config, process)
        for log in logs:
            log.close()
    wait_for(lambda: all(not p.is_running() for p in descendants))
    assert not (root / "var").exists()
