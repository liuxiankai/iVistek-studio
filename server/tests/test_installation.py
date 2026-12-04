"""Deployment lifecycle, schema rollback and real built-web process supervision."""

import os
import re
import sqlite3
import subprocess
import sys
import threading
import time
import xml.etree.ElementTree as ET
from contextlib import closing
from pathlib import Path

import httpx
import psutil
import pytest
from conftest import free_port
from fastapi import FastAPI
from fastapi.testclient import TestClient
from filelock import FileLock
from ivistek_platform.deploy_check import active_work
from ivistek_platform.web import mount_workbench
from ivistek_runtime.config import Deployment, Endpoint, Node
from ivistek_runtime.installation import autostart, manager, releases, supervisor
from ivistek_runtime.installation.state import Installation, deployment, read, save, write_json
from ivistek_runtime.maintenance import MaintenanceError, backup, verify


def page(directory):
    (directory / "assets").mkdir(parents=True)
    (directory / "index.html").write_text('<html><body><div id="app">workbench</div></body></html>')
    (directory / "assets/app.js").write_text("window.loaded = true;")


def test_prebuilt_release_requires_bundle_and_uses_packaged_assets(tmp_path, monkeypatch):
    source, root = tmp_path / "bundle", tmp_path / "installation"
    (source / "shared").mkdir(parents=True)
    lookups = []
    monkeypatch.setattr(releases.shutil, "which", lambda name: lookups.append(name) or name)
    monkeypatch.setattr(releases.subprocess, "run", lambda *args, **kwargs: None)
    with pytest.raises(MaintenanceError, match="预构建"):
        releases.prepare(source, root, "server", "missing", False, True)
    page(source / "server/web/dist")
    target = releases.prepare(source, root, "server", "ready", False, True)
    assert (target / "server/web/dist/assets/app.js").is_file()
    assert set(lookups) == {"uv"}


def test_busy_deployment_check_detects_active_jobs_and_fails_on_missing_db(tmp_path):
    from ivistek_platform.infrastructure.database import Database

    path = tmp_path / "platform.sqlite3"
    with pytest.raises(sqlite3.OperationalError):
        active_work(path)
    assert not path.exists()
    Database(path).migrate()
    assert not active_work(path)
    with closing(sqlite3.connect(path)) as db:
        db.execute("ALTER TABLE training_tasks RENAME TO old_training_tasks")
        db.execute("CREATE TABLE training_tasks(state TEXT)")
        db.executemany("INSERT INTO training_tasks VALUES(?)", [("running",), ("failed",)])
        db.commit()
    assert active_work(path) == ["模型训练"]


def test_built_web_history_assets_missing_api_and_traversal(tmp_path, root):
    page(tmp_path / "web")
    (tmp_path / "secret.txt").write_text("private")
    app = FastAPI()

    @app.get("/api/example")
    def api():
        return {"ok": True}

    mount_workbench(app, tmp_path / "web")
    with TestClient(app) as client:
        # Read the actual Vue route declarations so a new top-level page cannot
        # silently work in Vite but fail after packaging or browser refresh.
        router = (root / "server/web/src/router.ts").read_text(encoding="utf-8")
        menu_routes = re.findall(r"path:\s*'(/[^/:'?()]+)'", router)
        assert "/detection-records" in menu_routes
        for route in (
            "/",
            "/projects",
            "/projects/p1/annotate",
            "/projects/p1/ai-tasks?job=example",
            "/projects/p1/assistant?conversation=example",
            "/assistant?conversation=example",
            "/stations",
            "/detection",
            "/system",
            "/system/settings",
            *menu_routes,
            "/detection-records?outcome=fail&page=2",
        ):
            response = client.get(route)
            assert response.status_code == 200 and "workbench" in response.text, route
            assert response.headers["cache-control"] == "no-store"
        assert client.get("/api/example").json() == {"ok": True}
        for route in ("/api/missing", "/assets/missing.js", "/%2e%2e/secret.txt", "/secret.txt"):
            assert client.get(route).status_code == 404
        assert client.post("/projects").status_code == 405
        asset = client.get("/assets/app.js")
        assert asset.status_code == 200 and "immutable" in asset.headers["cache-control"]


@pytest.fixture
def installed(tmp_path, monkeypatch):
    root = tmp_path / "installed with spaces"
    (root / "control").mkdir(parents=True)
    nodes = {
        role: Node(
            service_id=f"{role}-installed",
            data_dir=root / "data" / role,
            endpoint=Endpoint(address=f"127.0.0.1:{free_port()}"),
        )
        for role in ("platform", "trainer", "inference")
    }
    config = Deployment(nodes=nodes, web={"port": free_port()})
    state = Installation(side="server", active="v1", config="config/initial.toml")
    releases.write_config(root / state.config, config)
    write_json(root / "credentials.json", {"IVISTEK_RPC_TOKEN": "installed-private-" + "a" * 40})
    save(root, state)
    for node in nodes.values():
        node.data_dir.mkdir(parents=True)
    with closing(sqlite3.connect(nodes["platform"].data_dir / "platform.sqlite3")) as connection:
        connection.execute("CREATE TABLE example(value TEXT)")
        connection.execute("INSERT INTO example VALUES('before-upgrade')")
        connection.commit()
    monkeypatch.delenv("IVISTEK_RPC_TOKEN", raising=False)
    return root, state


def values(root, state):
    with closing(
        sqlite3.connect(deployment(root, state).nodes["platform"].data_dir / "platform.sqlite3")
    ) as connection:
        return connection.execute("SELECT * FROM example").fetchall()


def test_upgrade_and_rollback_restore_old_schema_and_preserve_new_data(installed, monkeypatch):
    root, original = installed
    monkeypatch.setattr(releases, "prepare", lambda *args: None)

    def migrate(root, state, **kwargs):
        if state.active == "v2":
            with closing(
                sqlite3.connect(
                    deployment(root, state).nodes["platform"].data_dir / "platform.sqlite3"
                )
            ) as db:
                db.execute("ALTER TABLE example ADD COLUMN version TEXT DEFAULT 'v2'")
                db.commit()
        return 0

    monkeypatch.setattr(supervisor, "run", migrate)
    upgraded = manager.upgrade(root, root, "v2")
    assert read(root).active == "v2"
    assert values(root, upgraded) == [("before-upgrade", "v2")]
    with closing(
        sqlite3.connect(deployment(root, upgraded).nodes["platform"].data_dir / "platform.sqlite3")
    ) as db:
        db.execute("INSERT INTO example VALUES('after-upgrade','v2')")
        db.commit()
    restored = manager.rollback(root)
    assert restored.active == "v1" and values(root, restored) == [("before-upgrade",)]
    assert restored.config != original.config
    assert values(root, original) == [("before-upgrade", "v2"), ("after-upgrade", "v2")]
    preserved = next((root / "backups").glob("pre-rollback-*"))
    assert verify(preserved)
    assert not (root / "control/maintenance").exists()


def test_failed_migration_and_interrupted_recovery_remain_guarded(installed, monkeypatch):
    root, state = installed
    monkeypatch.setattr(releases, "prepare", lambda *args: None)

    def fail_new(root, candidate, **kwargs):
        if candidate.active == "v2":
            with closing(
                sqlite3.connect(
                    deployment(root, candidate).nodes["platform"].data_dir / "platform.sqlite3"
                )
            ) as db:
                db.execute("DROP TABLE example")
                db.commit()
            raise RuntimeError("simulated migration failure")
        return 0

    monkeypatch.setattr(supervisor, "run", fail_new)
    with pytest.raises(MaintenanceError, match="已恢复"):
        manager.upgrade(root, root, "v2")
    assert read(root).active == "v1" and values(root, read(root)) == [("before-upgrade",)]
    snapshot = "backups/crash"
    backup(deployment(root, read(root)), root / snapshot)
    write_json(
        root / "control/pending.json", {"before": read(root).model_dump(), "snapshot": snapshot}
    )
    (root / "control/maintenance").touch()
    with monkeypatch.context() as patch:
        patch.setattr(manager, "restore", lambda *args: (_ for _ in ()).throw(OSError("disk full")))
        with pytest.raises(OSError):
            manager.recover(root)
    assert (root / "control/pending.json").exists() and (root / "control/maintenance").exists()
    manager.recover(root)
    assert values(root, read(root)) == [("before-upgrade",)]
    assert not (root / "control/maintenance").exists()


def test_failed_prepare_never_stops_active_release_and_operation_lock_excludes_upgrade(
    installed, monkeypatch
):
    root, state = installed
    stopped = []
    monkeypatch.setattr(supervisor, "request_stop", lambda *_: stopped.append(True))
    monkeypatch.setattr(
        releases, "prepare", lambda *args: (_ for _ in ()).throw(OSError("dependency install"))
    )
    with pytest.raises(OSError):
        manager.upgrade(root, root, "v2")
    assert not stopped and read(root) == state
    assert not (root / "control/maintenance").exists()
    with FileLock(root / "control/operation.lock"):
        with pytest.raises(TimeoutError):
            manager.upgrade(root, root, "v2")


def test_autostart_definitions_have_stable_dispatcher_and_no_credentials(installed):
    root, _ = installed
    result = autostart.generate(root, "vision")
    namespace = {"t": "http://schemas.microsoft.com/windows/2004/02/mit/task"}
    tree = ET.parse(result["windows"])
    assert tree.find(".//t:BootTrigger", namespace) is not None
    assert "dispatch.py" in tree.find(".//t:Arguments", namespace).text
    text = (root / "control/ivistek-server.service").read_text()
    assert "User=vision" in text and "KillMode=mixed" in text
    assert "installed-private" not in text


def test_dispatcher_remains_alive_and_forwards_output_until_child_exit(installed):
    root, _ = installed
    release = root / "releases/v1"
    environment = release / "server/.venv"
    environment.parent.mkdir(parents=True)
    try:
        environment.symlink_to(Path(sys.executable).parent.parent, target_is_directory=True)
    except OSError:
        pytest.skip("Creating a fixture interpreter link requires OS permissions")
    script = release / "shared/tools/deploy.py"
    script.parent.mkdir(parents=True)
    script.write_text(
        "import sys,time\nfrom pathlib import Path\n"
        "root=Path(sys.argv[-1])\nprint('child-ready',flush=True)\n"
        "while not (root/'control/stop').exists(): time.sleep(.05)\n"
        "raise SystemExit(7)\n"
    )
    autostart.generate(root)
    log_path = root / "dispatcher.log"
    with log_path.open("wb") as log:
        process = subprocess.Popen(
            [sys.executable, str(root / "control/dispatch.py"), "run"],
            stdout=log,
            stderr=log,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        try:
            deadline = time.monotonic() + 10
            while b"child-ready" not in log_path.read_bytes() and time.monotonic() < deadline:
                assert process.poll() is None, log_path.read_bytes()
                time.sleep(0.05)
            assert b"child-ready" in log_path.read_bytes()
            assert process.poll() is None
        finally:
            (root / "control/stop").touch()
            process.wait(timeout=10)
        assert process.returncode == 7


def test_real_supervisor_serves_built_web_and_stops_every_child(installed, monkeypatch):
    root, state = installed
    # Use the already-installed test interpreter, with a fresh release/data fixture.
    release = root / "releases/v1"
    binary = release / "server/.venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    binary.parent.mkdir(parents=True)
    binary.touch()
    page(release / "server/web/dist")
    monkeypatch.setattr(supervisor, "python", lambda *_: Path(sys.executable))
    # The platform creates its real schema in an empty directory.
    (deployment(root, state).nodes["platform"].data_dir / "platform.sqlite3").unlink()
    failures = []

    def launch():
        try:
            supervisor.run(root)
        except Exception as error:
            failures.append(error)

    thread = threading.Thread(target=launch)
    prior = {p.pid for p in psutil.Process().children(recursive=True)}
    thread.start()
    descendants = []
    try:
        config = deployment(root, state)
        deadline = time.monotonic() + 30
        with httpx.Client(trust_env=False) as client:
            while time.monotonic() < deadline:
                if failures:
                    raise failures[0]
                try:
                    response = client.get(f"http://127.0.0.1:{config.web.port}/projects", timeout=1)
                    if response.status_code == 200:
                        break
                except httpx.HTTPError:
                    pass
                time.sleep(0.1)
            else:
                pytest.fail("installed web failed to start")
            assert "workbench" in response.text
        descendants = [p for p in psutil.Process().children(recursive=True) if p.pid not in prior]
        assert len(descendants) >= 3
        assert supervisor.running(root)
        with pytest.raises(TimeoutError):
            supervisor.run(root)
    finally:
        supervisor.request_stop(root)
        thread.join(40)
    assert not thread.is_alive() and not failures
    assert all(not p.is_running() for p in descendants)
    assert not supervisor.running(root)
    assert "IVISTEK_RPC_TOKEN" not in os.environ
    assert (root / "logs/platform.log").is_file()
