"""Offline backup/restore invariants, SQLite WAL, failures, identity and CLI checks."""

import importlib
import json
import os
import socket
import sqlite3
import subprocess
import sys
from contextlib import closing
from types import SimpleNamespace

import pytest
from conftest import free_port
from filelock import FileLock
from ivistek_runtime.config import Deployment, Endpoint, Node, Remote
from ivistek_runtime.health import serve
from ivistek_runtime.maintenance import MaintenanceError, backup, restore, verify
from ivistek_runtime.maintenance.files import digest
from ivistek_runtime.maintenance.models import INCOMPLETE, MANIFEST
from ivistek_runtime.maintenance.preflight import check


@pytest.fixture
def data(tmp_path, monkeypatch):
    monkeypatch.setenv("IVISTEK_RPC_TOKEN", "maintenance-test-token-" + "a" * 32)
    nodes = {}
    for role in ("platform", "trainer", "inference", "station"):
        root = tmp_path / "original" / role
        root.mkdir(parents=True)
        nodes[role] = Node(
            service_id=f"{role}-test",
            data_dir=root,
            endpoint=Endpoint(address=f"127.0.0.1:{free_port()}"),
        )
    config = Deployment(nodes=nodes, web={"port": free_port()})
    platform = nodes["platform"].data_dir
    connection = sqlite3.connect(platform / "platform.sqlite3")
    connection.execute("PRAGMA journal_mode=WAL")
    connection.execute("PRAGMA foreign_keys=ON")
    connection.executescript(
        "CREATE TABLE projects(id TEXT PRIMARY KEY); CREATE TABLE images(id TEXT PRIMARY KEY,project_id TEXT REFERENCES projects(id)); INSERT INTO projects VALUES('p1'); INSERT INTO images VALUES('i1','p1');"
    )
    connection.commit()
    (platform / "images").mkdir()
    (platform / "images/样本.jpg").write_bytes(b"sample-image-bytes")
    (nodes["trainer"].data_dir / "best.pt").write_bytes(b"model-bytes" * 120000)
    (nodes["station"].data_dir / "registration.key").write_text("c" * 64)
    yield config, connection
    connection.close()


def destination_config(config, tmp_path):
    return config.model_copy(
        update={
            "nodes": {
                role: node.model_copy(update={"data_dir": tmp_path / "restored" / role})
                for role, node in config.nodes.items()
            }
        }
    )


def test_backup_wal_to_canonical_sqlite_and_restore_all_services(data, tmp_path):
    config, _ = data
    source = tmp_path / "backup"
    manifest = backup(config, source)
    assert manifest == verify(source)
    assert {item.role for item in manifest.files} == {"platform", "trainer", "station"}
    assert not any(
        item.path.endswith(("-wal", "-shm", ".instance.lock")) for item in manifest.files
    )
    assert (source / "inference").is_dir()
    target = destination_config(config, tmp_path)
    assert restore(target, source) == manifest
    for entry in manifest.files:
        assert digest(target.nodes[entry.role].data_dir / entry.path) == (entry.size, entry.sha256)
    with closing(
        sqlite3.connect(target.nodes["platform"].data_dir / "platform.sqlite3")
    ) as connection:
        assert connection.execute("SELECT * FROM images").fetchall() == [("i1", "p1")]
        assert connection.execute("PRAGMA journal_mode").fetchone() == ("delete",)
    assert (target.nodes["station"].data_dir / "registration.key").read_text() == "c" * 64
    assert all(not (node.data_dir / INCOMPLETE).exists() for node in target.nodes.values())
    with pytest.raises(MaintenanceError, match="空目录"):
        restore(target, source)


def test_running_service_and_overlapping_paths_refused(data, tmp_path):
    config, _ = data
    with FileLock(config.nodes["platform"].data_dir / ".instance.lock"):
        with pytest.raises(MaintenanceError, match="仍在运行"):
            backup(config, tmp_path / "blocked")
    assert not (tmp_path / "blocked").exists()
    for target in (
        config.nodes["trainer"].data_dir,
        config.nodes["trainer"].data_dir / "backup",
        tmp_path,
    ):
        with pytest.raises(MaintenanceError):
            backup(config, target)
    backup(config, tmp_path / "existing")
    with pytest.raises(MaintenanceError, match="目标已存在"):
        backup(config, tmp_path / "existing")


@pytest.mark.parametrize("fault", ["corrupt", "missing", "extra", "lock"])
def test_verification_refuses_corrupt_incomplete_or_unlisted_files(data, tmp_path, fault):
    config, _ = data
    root = tmp_path / "backup"
    manifest = backup(config, root)
    item = next(entry for entry in manifest.files if not entry.sqlite)
    path = root / item.role / item.path
    if fault == "corrupt":
        path.write_bytes(b"changed")
    elif fault == "missing":
        path.unlink()
    elif fault == "extra":
        (root / "unknown").write_text("unlisted")
    else:
        (root / ".instance.lock").write_text("unlisted")
    with pytest.raises(MaintenanceError):
        restore(destination_config(config, tmp_path), root)
    assert not (tmp_path / "restored").exists()


@pytest.mark.parametrize(
    "path",
    [
        "../outside",
        "/outside",
        "C:/outside",
        "dir\\outside",
        "dir/../outside",
        "CON.txt",
        "file.",
        ".instance.lock",
        ".restore-incomplete",
    ],
)
def test_manifest_path_validation_precedes_restore_writes(data, tmp_path, path):
    config, _ = data
    root = tmp_path / "backup"
    backup(config, root)
    manifest = json.loads((root / MANIFEST).read_text())
    manifest["files"][0]["path"] = path
    (root / MANIFEST).write_text(json.dumps(manifest))
    with pytest.raises(MaintenanceError):
        restore(destination_config(config, tmp_path), root)
    assert not (tmp_path / "restored").exists()


def test_case_collisions_wrong_identity_and_foreign_keys_are_rejected(data, tmp_path):
    config, connection = data
    root = tmp_path / "backup"
    backup(config, root)
    target = destination_config(config, tmp_path)
    target.nodes["station"].service_id = "different-station"
    with pytest.raises(MaintenanceError, match="service_id"):
        restore(target, root)
    assert not (tmp_path / "restored").exists()
    manifest = json.loads((root / MANIFEST).read_text())
    duplicate = dict(manifest["files"][0])
    duplicate["path"] = duplicate["path"].upper()
    manifest["files"].append(duplicate)
    (root / MANIFEST).write_text(json.dumps(manifest))
    with pytest.raises(MaintenanceError):
        verify(root)
    connection.execute("PRAGMA foreign_keys=OFF")
    connection.execute("INSERT INTO images VALUES('broken','missing')")
    connection.commit()
    with pytest.raises(MaintenanceError, match="外键"):
        backup(config, tmp_path / "invalid-db")
    assert not (tmp_path / "invalid-db").exists()


def test_failed_copy_never_publishes_backup_or_allows_partial_restore_to_start(
    data, tmp_path, monkeypatch
):
    config, _ = data
    root = tmp_path / "backup"
    backup(config, root)
    module = importlib.import_module("ivistek_runtime.maintenance.backup")

    def unavailable(*args, **kwargs):
        raise OSError("test disk failure")

    monkeypatch.setattr(module, "copy_file", unavailable)
    with pytest.raises(OSError):
        backup(config, tmp_path / "failed-backup")
    assert not (tmp_path / "failed-backup").exists()
    target = destination_config(config, tmp_path)
    with pytest.raises(OSError):
        restore(target, root)
    for role, node in target.nodes.items():
        assert (node.data_dir / INCOMPLETE).is_file()
        with pytest.raises(RuntimeError, match="恢复"):
            with serve(role, node):
                pytest.fail("partial restore started")
    assert verify(root)
    assert (config.nodes["trainer"].data_dir / "best.pt").stat().st_size > 1000000


def test_restore_rechecks_source_digest_and_existing_target_before_publication(
    data, tmp_path, monkeypatch
):
    config, _ = data
    root = tmp_path / "backup"
    backup(config, root)
    target = destination_config(config, tmp_path)
    target.nodes["trainer"].data_dir.mkdir(parents=True)
    (target.nodes["trainer"].data_dir / "keep").write_text("user data")
    with pytest.raises(MaintenanceError, match="空目录"):
        restore(target, root)
    assert not target.nodes["platform"].data_dir.exists()
    module = importlib.import_module("ivistek_runtime.maintenance.backup")
    original = module.verify

    def changed(path):
        manifest = original(path)
        (root / "trainer/best.pt").write_bytes(b"changed after verification")
        return manifest

    monkeypatch.setattr(module, "verify", changed)
    empty = destination_config(config, tmp_path / "another")
    with pytest.raises(MaintenanceError, match="校验失败"):
        restore(empty, root)
    assert (empty.nodes["platform"].data_dir / INCOMPLETE).exists()
    assert not (empty.nodes["platform"].data_dir / "platform.sqlite3").exists()


@pytest.mark.skipif(os.name == "nt", reason="POSIX server sockets use SO_REUSEADDR")
def test_preflight_accepts_http_port_after_active_close(data, tmp_path):
    config, _ = data
    with socket.socket() as listener:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind(("127.0.0.1", config.web.port))
        listener.listen()
        with socket.create_connection(listener.getsockname()) as client:
            conn, _ = listener.accept()
            conn.close()
            assert client.recv(1) == b""
    assert (
        next(item for item in check(config, tmp_path) if item.name == "平台 HTTP 监听").state
        == "pass"
    )


def test_preflight_reports_credentials_ports_locks_and_no_secret_values(data, tmp_path):
    config, _ = data
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", config.web.port))
        listener.listen()
        with FileLock(config.nodes["trainer"].data_dir / ".instance.lock"):
            results = check(config, tmp_path)
    assert any(item.state == "fail" and "HTTP" in item.name for item in results)
    assert any(item.state == "fail" and "trainer" in item.name for item in results)
    assert os.environ["IVISTEK_RPC_TOKEN"] not in json.dumps([item.json() for item in results])


def test_backup_refuses_symbolic_links(data, tmp_path):
    config, _ = data
    linked = config.nodes["trainer"].data_dir / "linked"
    try:
        linked.symlink_to(config.nodes["station"].data_dir, target_is_directory=True)
    except OSError:
        pytest.skip("Creating symlinks requires OS permissions")
    with pytest.raises(MaintenanceError, match="链接|联接"):
        backup(config, tmp_path / "linked-backup")


def test_cli_verify_plan_and_errors_are_parseable_and_do_not_expose_config(data, tmp_path, root):
    config, _ = data
    backup(config, tmp_path / "backup")
    script = root / "shared/tools/maintain.py"
    result = subprocess.run(
        [sys.executable, str(script), "verify", "--source", str(tmp_path / "backup"), "--json"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env={**os.environ, "PYTHONUTF8": "1"},
        timeout=30,
    )
    assert result.returncode == 0 and json.loads(result.stdout)["ok"]
    broken = tmp_path / "bad.toml"
    broken.write_text('secret="DO-NOT-PRINT-THIS"\n', encoding="utf-8")
    result = subprocess.run(
        [sys.executable, str(script), "check", "--config", str(broken), "--json"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env={**os.environ, "PYTHONUTF8": "1"},
        timeout=30,
    )
    assert result.returncode == 1 and not json.loads(result.stdout)["ok"]
    assert "DO-NOT-PRINT-THIS" not in result.stdout + result.stderr


def test_wrapper_plan_and_restore_in_paths_with_spaces(data, tmp_path, root):
    config, _ = data
    source = tmp_path / "backup with spaces"
    backup(config, source)
    target = destination_config(config, tmp_path / "new location")
    config_path = tmp_path / "restore config.toml"
    config_path.write_text(
        "\n".join(
            f'[nodes.{role}]\nservice_id = "{node.service_id}"\n'
            f"data_dir = {json.dumps(node.data_dir.as_posix())}\n"
            f'[nodes.{role}.endpoint]\naddress = "{node.endpoint.address}"\n'
            for role, node in target.nodes.items()
        ),
        encoding="utf-8",
    )
    wrapper = (
        ["cmd", "/d", "/c", str(root / "deploy/maintain.cmd")]
        if os.name == "nt"
        else ["bash", str(root / "deploy/maintain.sh")]
    )
    for action in ("plan", "restore"):
        result = subprocess.run(
            [*wrapper, action, "--config", str(config_path), "--source", source.name, "--json"],
            cwd=tmp_path,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=30,
        )
        assert result.returncode == 0, result.stdout + result.stderr
        assert json.loads(result.stdout)["ok"]
        if action == "plan":
            assert not (tmp_path / "new location").exists()
    assert (target.nodes["station"].data_dir / "registration.key").read_text() == "c" * 64
    assert (
        target.nodes["platform"].data_dir / "images/样本.jpg"
    ).read_bytes() == b"sample-image-bytes"


def test_low_disk_and_publication_failure_preserve_backup_and_originals(
    data, tmp_path, monkeypatch
):
    config, _ = data
    source = tmp_path / "backup"
    manifest = backup(config, source)
    module = importlib.import_module("ivistek_runtime.maintenance.backup")
    files = importlib.import_module("ivistek_runtime.maintenance.files")
    with monkeypatch.context() as patch:
        patch.setattr(files.shutil, "disk_usage", lambda _: SimpleNamespace(free=0))
        with pytest.raises(MaintenanceError, match="空间不足"):
            backup(config, tmp_path / "no-space")
        with pytest.raises(MaintenanceError, match="空间不足"):
            restore(destination_config(config, tmp_path), source)
    assert not (tmp_path / "no-space").exists()
    original_copy = module.copy_file
    published = []

    def fail_during_publication(original, destination, expected=None):
        if any(part.startswith(".restore-stage-") for part in original.parts):
            if published:
                raise OSError("publication interrupted")
            published.append(destination)
        return original_copy(original, destination, expected)

    monkeypatch.setattr(module, "copy_file", fail_during_publication)
    target = destination_config(config, tmp_path)
    with pytest.raises(OSError):
        restore(target, source)
    assert published and published[0].exists()
    assert all((node.data_dir / INCOMPLETE).exists() for node in target.nodes.values())
    assert verify(source) == manifest
    assert (
        config.nodes["platform"].data_dir / "images/样本.jpg"
    ).read_bytes() == b"sample-image-bytes"


@pytest.mark.parametrize("fault", [None, "identity", "credential"])
def test_preflight_external_connection_checks_authentication_and_identity(
    data, tmp_path, monkeypatch, fault
):
    config, _ = data
    node = config.nodes["platform"]
    remote = Remote(service_id=node.service_id, endpoint=node.endpoint.model_copy())
    if fault == "identity":
        remote.service_id = "unexpected-platform"
    elif fault == "credential":
        remote.endpoint.token_env = "MAINTENANCE_BAD_TOKEN"
        monkeypatch.setenv("MAINTENANCE_BAD_TOKEN", "wrong-" + "b" * 32)
    station = Deployment(nodes={"station": config.nodes["station"]}, remotes={"platform": remote})
    with serve("platform", node):
        results = check(station, tmp_path, connections=True)
    external = next(item for item in results if item.name == "外部 platform")
    assert external.state == ("fail" if fault else "pass")
