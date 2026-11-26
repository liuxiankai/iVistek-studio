"""Exercise the real Windows host, including isolation and argument/exit forwarding."""

import importlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(os.name != "nt", reason="Windows executable host")


@pytest.fixture(scope="module")
def native_host(tmp_path_factory):
    tools = Path(__file__).resolve().parents[2] / "shared/tools"
    sys.path.insert(0, str(tools))
    try:
        builder = importlib.import_module("build_launchers")
        yield builder.compile_launcher(tmp_path_factory.mktemp("native-host-build"))
    finally:
        sys.path.remove(str(tools))


@pytest.fixture
def host_bundle(native_host, tmp_path):
    directory = tmp_path / "发布目录 with spaces"
    runtime = directory / "runtime"
    runtime.mkdir(parents=True)
    base = Path(sys.base_prefix)
    for name in ("python.exe", "python313.dll"):
        shutil.copy2(base / name, runtime / name)
    for path in base.glob("vcruntime*.dll"):
        shutil.copy2(path, runtime / path.name)
    (runtime / "python313._pth").write_text(f"{base / 'Lib'}\n{base / 'DLLs'}\n", encoding="utf-8")
    shutil.copy2(native_host, directory / "platform.exe")
    (directory / "launch.py").write_text(
        "import sys, json\n"
        "print(json.dumps({'argv': sys.argv, 'executable': sys.executable, "
        "'path': sys.path, 'isolated': sys.flags.isolated, 'no_bytecode': sys.dont_write_bytecode}))\n"
        "raise SystemExit(23)\n",
        encoding="utf-8",
    )
    return directory


def invoke(directory, *arguments, env=None):
    return subprocess.run(
        [str(directory / "platform.exe"), *arguments],
        cwd=directory.parent,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=30,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )


def test_host_preserves_arguments_exit_code_and_python_isolation(host_bundle, tmp_path):
    injected = str(tmp_path / "must-not-be-imported")
    args = ["--config", '配置 with spaces & $ quote" tail\\', ""]
    result = invoke(host_bundle, *args, env=os.environ | {"PYTHONPATH": injected})
    assert result.returncode == 23, result.stderr
    data = json.loads(result.stdout)
    assert data["argv"][1:] == ["platform", *args]
    assert Path(data["executable"]) == host_bundle / "runtime/python.exe"
    assert data["isolated"] == 1 and data["no_bytecode"]
    assert injected not in data["path"]


def test_host_uses_config_beside_exe_not_working_directory(host_bundle):
    result = invoke(host_bundle)
    assert result.returncode == 2 and "--config" in result.stderr
    (host_bundle / "config.toml").write_text("# explicitly configured")
    result = invoke(host_bundle)
    assert result.returncode == 23, result.stderr
    assert json.loads(result.stdout)["argv"][1:] == [
        "platform",
        "--config",
        str(host_bundle / "config.toml"),
    ]


def test_host_rejects_missing_runtime(host_bundle):
    (host_bundle / "runtime/python313.dll").unlink()
    result = invoke(host_bundle, "--help")
    assert result.returncode != 0
    assert "Cannot load the bundled runtime" in result.stderr


def test_product_entry_defers_first_run_configuration_to_product(host_bundle):
    binary = host_bundle / "iVistek-server.exe"
    (host_bundle / "platform.exe").rename(binary)
    result = subprocess.run(
        [str(binary)],
        cwd=host_bundle.parent,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=30,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    assert result.returncode == 23, result.stderr
    assert json.loads(result.stdout)["argv"][1:] == ["iVistek-server"]
