"""Failures must identify the blocked listener before spawning services or exposing credentials."""

import importlib.util
import socket
from pathlib import Path

import pytest
from ivistek_runtime.config import load


@pytest.fixture
def launcher(root):
    spec = importlib.util.spec_from_file_location(
        "startup_diagnostics_dev", root / "shared/tools/dev.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize(
    "code, explanation",
    [(10013, "系统禁止绑定"), (10048, "端口已被占用"), (10049, "监听地址不可用")],
)
def test_main_reports_blocked_rpc_without_spawning_or_leaking(
    root, tmp_path, monkeypatch, capsys, launcher, code, explanation
):
    config = load(root / "deploy/server.toml")
    for role, node in config.nodes.items():
        node.data_dir = tmp_path / role
    monkeypatch.setattr(launcher, "load", lambda _: config)
    monkeypatch.setattr(launcher.sys, "argv", ["dev.py", "--server"])
    token = "private-service-token-that-must-never-appear"
    monkeypatch.setenv("IVISTEK_RPC_TOKEN", token)

    class BlockedSocket(socket.socket):
        def bind(self, address):
            raise OSError(code, token)

    def must_not_spawn(*args, **kwargs):
        pytest.fail("A blocked listener must be detected before starting processes")

    monkeypatch.setattr(launcher.socket, "socket", BlockedSocket)
    monkeypatch.setattr(launcher.subprocess, "Popen", must_not_spawn)
    assert launcher.main() == 1
    output = capsys.readouterr().err
    assert "platform" in output
    assert config.nodes["platform"].endpoint.address in output
    assert explanation in output
    assert token not in output


def test_invalid_config_does_not_print_raw_values(tmp_path, monkeypatch, capsys, launcher):
    secret = "private-value-never-print-in-validation-errors"
    path: Path = tmp_path / "invalid.toml"
    path.write_text(f'mode = "{secret}"\nnodes = {{}}\n', encoding="utf-8")
    monkeypatch.setattr(launcher.sys, "argv", ["dev.py", "--config", str(path)])
    assert launcher.main() == 1
    output = capsys.readouterr().err
    assert "配置格式或字段" in output
    assert secret not in output
