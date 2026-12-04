"""Real combined launcher lifecycle, conflict safety and browser proxy wiring."""

import os
import shutil
import socket
import subprocess
import sys
import time

import httpx
import psutil
import pytest
from conftest import free_port, sign_in_owner


def wait_until(predicate, timeout=30):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.05)
    raise AssertionError("Launcher did not reach expected state")


@pytest.mark.parametrize("stop_mode", ["request", "web_exit", "split_trainer"])
def test_combined_launcher_owns_web_and_backend(root, tmp_path, stop_mode):
    if (
        not shutil.which("node")
        or not (root / "server/web/node_modules/vite/bin/vite.js").is_file()
    ):
        pytest.skip("Install web dependencies to exercise the combined launcher")
    config = tmp_path / "server.toml"
    station_config = tmp_path / "station.toml"
    ports = {port: free_port() for port in (8100, 45101, 45102, 45103, 45104)}
    for target in (config, station_config):
        content = (root / "deploy" / target.name).read_text(encoding="utf-8")
        for before, after in ports.items():
            content = content.replace(str(before), str(after))
        for side in ("server", "station"):
            content = content.replace(f"../{side}/var/", f"{tmp_path.as_posix()}/{side}/")
        target.write_text(content, encoding="utf-8")
    launcher = root / "shared/tools/dev.py"
    web_port = free_port()
    command = [
        sys.executable,
        str(launcher),
        "--config",
        str(config),
        "--config",
        str(station_config),
        "--web",
        "--web-port",
        str(web_port),
    ]
    if stop_mode == "split_trainer":
        content = config.read_text(encoding="utf-8")
        before, trainer_and_after = content.split("[nodes.trainer]", 1)
        trainer, after = trainer_and_after.split("[nodes.inference]", 1)
        trainer_config = tmp_path / "trainer.toml"
        trainer_config.write_text("[nodes.trainer]" + trainer, encoding="utf-8")
        reference = (
            "[remotes.trainer]"
            + "\n".join(
                line
                for line in trainer.replace(
                    "nodes.trainer.endpoint", "remotes.trainer.endpoint"
                ).splitlines()
                if not line.startswith("data_dir")
            )
            + "\n"
        )
        config.write_text(before + reference + "[nodes.inference]" + after, encoding="utf-8")
        command.extend(["--config", str(trainer_config)])
    environment = {**os.environ, "PYTHONUTF8": "1", "IVISTEK_API_URL": "http://127.0.0.1:1"}

    # A foreign occupied listener must remain untouched, without spawning our group.
    with socket.socket() as occupied:
        occupied.bind(("127.0.0.1", web_port))
        occupied.listen()
        conflict = subprocess.run(command, capture_output=True, env=environment, timeout=15)
        assert conflict.returncode == 1
        assert b"READY " not in conflict.stdout
        assert str(web_port).encode() in conflict.stderr
        assert occupied.getsockname()[1] == web_port

    # Also detect gateway/RPC conflicts without touching the foreign listener.
    for blocked_port in (ports[8100], ports[45102]):
        with socket.socket() as occupied:
            occupied.bind(("127.0.0.1", blocked_port))
            occupied.listen()
            conflict = subprocess.run(command, capture_output=True, env=environment, timeout=15)
            assert conflict.returncode == 1
            assert str(blocked_port).encode() in conflict.stderr
            assert b"READY " not in conflict.stdout
            assert occupied.getsockname()[1] == blocked_port

    output = tmp_path / "launcher.log"
    descendants = []
    with output.open("wb") as log:
        process = subprocess.Popen(
            command,
            stdout=log,
            stderr=log,
            env=environment,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        try:
            wait_until(lambda: b"READY " in output.read_bytes() or process.poll() is not None)
            assert process.poll() is None, output.read_text(encoding="utf-8", errors="replace")
            descendants = psutil.Process(process.pid).children(recursive=True)
            with httpx.Client(base_url=f"http://127.0.0.1:{web_port}", trust_env=False) as client:
                sign_in_owner(client)
                assert client.get(f"http://127.0.0.1:{web_port}/", timeout=5).status_code == 200
                status = client.get(f"http://127.0.0.1:{web_port}/api/system", timeout=5).json()
            assert len(status["services"]) == 3
            assert "mode" not in status
            assert all(service["state"] == "online" for service in status["services"])
            with httpx.Client(base_url=f"http://127.0.0.1:{web_port}", trust_env=False) as client:
                sign_in_owner(client)
                training_environment = client.get(
                    f"http://127.0.0.1:{web_port}/api/training/environment", timeout=10
                ).json()
            assert training_environment["reachable"]
            duplicate = subprocess.run(command, capture_output=True, env=environment, timeout=15)
            assert duplicate.returncode == 1
            assert process.poll() is None
            # Starting one side separately must not interrupt the combined launcher.
            overlap = subprocess.run(
                [sys.executable, str(launcher), "--config", str(config)],
                capture_output=True,
                env=environment,
                timeout=15,
            )
            assert overlap.returncode == 1
            assert process.poll() is None
            if stop_mode == "web_exit":
                web = next(child for child in descendants if "vite.js" in " ".join(child.cmdline()))
                web.terminate()
            else:
                subprocess.run(command + ["--stop"], check=True, env=environment, timeout=10)
            process.wait(timeout=15)
            assert process.returncode == (1 if stop_mode == "web_exit" else 0)
        finally:
            if process.poll() is None:
                subprocess.run(command + ["--stop"], check=True, env=environment, timeout=10)
                process.wait(timeout=15)
    wait_until(lambda: all(not child.is_running() for child in descendants))
