"""Team HTTP boundaries with independent browser sessions and preserved project IDs."""

import secrets
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from uuid import uuid4

from fastapi.testclient import TestClient
from ivistek_platform.app import create_app
from ivistek_platform.infrastructure.database import MIGRATIONS, Database
from ivistek_platform.modules.accounts.service import Accounts, Credentials
from ivistek_platform.modules.data.service import DataService
from ivistek_platform.modules.data.storage import ImageFiles
from ivistek_runtime.config import load
from test_projects_data import add_file, drain, png


def test_first_owner_setup_is_local_atomic_and_persistent(tmp_path, monkeypatch):
    monkeypatch.setenv("IVISTEK_RPC_TOKEN", secrets.token_urlsafe(32))
    cfg = load(Path("../deploy/server.toml"))
    cfg.nodes["platform"].data_dir = tmp_path
    cfg.web.team_access = False  # A legacy configuration cannot disable account checks.
    db = Database(tmp_path / "platform.sqlite3")
    db.migrate()
    app = create_app(cfg)
    origin = "http://127.0.0.1"
    options = {"base_url": origin, "headers": {"origin": origin}, "client": ("127.0.0.1", 50000)}
    password = secrets.token_urlsafe(24)

    def claim(number):
        with closing(TestClient(app, **options)) as client:
            return client.post(
                "/api/account/setup",
                json={"email": f"owner{number}@example.test", "password": password},
            ).status_code

    with closing(TestClient(app, **options)) as client:
        assert client.get("/api/account/session").json()["can_setup"]
        assert client.get("/api/projects").status_code == 401
        assert client.get("/api/storage").status_code == 401
        form = {"email": "wrong@example.test", "password": password}
        assert (
            client.post(
                "/api/account/setup", headers={"origin": "https://external.test"}, json=form
            ).status_code
            == 403
        )
        cfg.web.public_origin = "https://studio.example.test"
        with closing(
            TestClient(
                create_app(cfg),
                base_url=cfg.web.public_origin,
                headers={"origin": cfg.web.public_origin},
            )
        ) as public:
            assert not public.get("/api/account/session").json()["can_setup"]
            assert public.post("/api/account/setup", json=form).status_code == 403
        cfg.web.public_origin = None
        with ThreadPoolExecutor(2) as pool:
            assert sorted(pool.map(claim, [1, 2])) == [201, 409]
        assert not client.get("/api/account/session").json()["setup_required"]
        assert client.get("/api/system").status_code == 401
        with db.connect() as conn:
            (email,) = conn.execute("SELECT email FROM users").fetchone()
        assert (
            client.post(
                "/api/account/login", json={"email": email, "password": password}
            ).status_code
            == 200
        )
        assert client.get("/api/account/session").json()["manages_platform"]
        assert client.get("/api/projects").status_code == 200
        assert client.post("/api/account/logout").status_code == 200
        assert client.get("/api/projects").status_code == 401


def test_legacy_projects_keep_all_references_after_workspace_migration(tmp_path):
    db = Database(tmp_path / "platform.sqlite3")
    # Reproduce the previous schema, with a real foreign key to the project.
    with closing(sqlite3.connect(db.path)) as conn, conn:
        conn.execute("CREATE TABLE schema_migrations(version INTEGER PRIMARY KEY)")
        for version, statements in MIGRATIONS:
            if version == 32:
                break
            for statement in statements:
                conn.execute(statement)
            conn.execute("INSERT INTO schema_migrations VALUES(?)", (version,))
        conn.execute(
            "INSERT INTO projects VALUES('old','Legacy','legacy','','detect',0,'then','then')"
        )
        conn.execute("INSERT INTO imports VALUES('b','old','Batch','completed','then','then')")
        conn.executescript(
            "CREATE TABLE stations(id TEXT PRIMARY KEY);"
            "CREATE TABLE workflows(id TEXT PRIMARY KEY);"
            "CREATE TABLE device_workflow_tasks(id TEXT PRIMARY KEY, "
            "device_id TEXT REFERENCES stations(id), workflow_id TEXT REFERENCES workflows(id));"
            "INSERT INTO stations VALUES('d');"
            "INSERT INTO workflows VALUES('w');"
            "INSERT INTO device_workflow_tasks VALUES('t','d','w');"
        )
    db.migrate()
    db.migrate()
    with db.connect() as conn:
        assert tuple(
            conn.execute(
                "SELECT p.id,p.workspace_id,i.project_id FROM projects p JOIN imports i ON i.project_id=p.id"
            ).fetchone()
        ) == ("old", "default", "old")
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        assert not conn.execute(
            "SELECT name FROM sqlite_master WHERE name IN ('stations','workflows','device_workflow_tasks')"
        ).fetchall()


def test_team_access_membership_revocation_and_direct_links(tmp_path, monkeypatch):
    monkeypatch.setenv("IVISTEK_RPC_TOKEN", secrets.token_urlsafe(32))
    cfg = load(Path("../deploy/server.toml"))
    cfg.nodes["platform"].data_dir = tmp_path
    origin = "https://studio.example.test"
    cfg.web.public_origin = origin
    db = Database(tmp_path / "platform.sqlite3")
    db.migrate()
    admin = {"email": "owner@example.test", "password": secrets.token_urlsafe(20)}
    guest = {"email": "guest@example.test", "password": secrets.token_urlsafe(20)}
    Accounts(db).claim(Credentials.model_validate(admin))
    app = create_app(cfg)
    with (
        closing(TestClient(app, base_url=origin, headers={"origin": origin})) as owner,
        closing(TestClient(app, base_url=origin, headers={"origin": origin})) as member,
    ):
        assert member.get("/api/projects").status_code == 401
        denied = owner.post(
            "/api/account/login", json=admin, headers={"origin": "https://other.example"}
        )
        assert denied.status_code == 403
        login = owner.post("/api/account/login", json=admin)
        assert (
            login.status_code == 200
            and "HttpOnly" in login.headers["set-cookie"]
            and "Secure" in login.headers["set-cookie"]
        )
        owner.headers["x-workspace"] = "default"
        assert owner.get("/api/assistant/threads").status_code == 200
        project = owner.post("/api/projects", json={"name": "样本"}).json()["id"]
        hidden = owner.post("/api/projects", json={"name": "内部项目"}).json()["id"]
        base = "/api/account/spaces/default"
        files = ImageFiles(tmp_path / "images")
        files.prepare()
        data = DataService(db, files)
        batch = data.create_batch(project, "样张")
        content = png()
        image = add_file(data, project, batch["id"], content)
        data.submit(project, batch["id"])
        drain(data)
        image_url = f"/api/projects/{project}/images/{image}"
        transfer = str(uuid4())
        assert (
            owner.post(
                "/api/project-transfers",
                json={"direction": "export", "project_id": project, "request_id": transfer},
            ).status_code
            == 201
        )
        assert owner.get("/api/project-transfers/" + transfer).status_code == 200
        spec = {"email": guest["email"], "project_id": project, "project_role": "annotator"}
        invitation = owner.post(base + "/invites", json=spec).json()["token"]
        assert (
            member.post("/api/account/accept", json=guest | {"token": invitation}).status_code
            == 200
        )
        assert (
            member.post("/api/account/accept", json=guest | {"token": invitation}).status_code
            == 409
        )
        who = member.get("/api/account/session").json()["user_id"]
        assert [p["id"] for p in member.get("/api/projects").json()["items"]] == [project]
        assert member.get("/api/projects/" + project).json()["access_role"] == "annotator"
        assert member.get(image_url + "/original").content == content
        assert member.get(image_url + "/original").headers["cache-control"] == "no-store"
        annotation = {"revision": 0, "mutation_id": uuid4().hex, "state": "empty", "objects": []}
        assert member.put(image_url + "/annotation", json=annotation).json()["revision"] == 1
        assert member.get("/api/project-transfers").json() == []
        assert member.get("/api/project-transfers/" + transfer + "/download").status_code == 403
        assert member.get(base + "/usage").status_code == 403
        assert member.get(f"/api/projects/{hidden}/images/i/original").status_code == 404
        assert member.get(f"/api/projects/{project}/models/m/download").status_code == 403
        assert member.post(f"/api/projects/{project}/training", json={}).status_code == 403
        assert member.get("/api/storage").status_code == 403
        assert not member.get("/api/account/session").json()["can_use_inspection"]
        assert member.get("/api/inspection").status_code == 403
        assert member.post("/api/inspection/devices", json={"name": "测试"}).status_code == 403
        assert member.get("/api/assistant/threads").status_code == 403
        assert (
            owner.put(
                base + f"/projects/{project}/members/{who}", json={"role": "viewer"}
            ).status_code
            == 200
        )
        assert member.put(image_url + "/annotation", json=annotation).status_code == 403
        other = owner.post("/api/account/spaces", json={"name": "第二空间"}).json()["id"]
        owner.headers["x-workspace"] = other
        assert owner.get("/api/projects").json()["total"] == 0
        assert owner.get("/api/inspection").json() == {"models": [], "devices": [], "templates": []}
        device = owner.post("/api/inspection/devices", json={"name": "空空间设备"}).json()["id"]
        assert owner.get("/api/projects/" + project).status_code == 404
        assert owner.get("/api/project-transfers/" + transfer + "/download").status_code == 404
        assert owner.post("/api/projects", json={"name": "样本"}).status_code == 201
        assert member.post("/api/account/spaces/" + other + "/select").status_code == 403
        assert owner.post(base + "/select").status_code == 200
        owner.headers["x-workspace"] = "default"
        assert owner.get("/api/inspection").json()["devices"] == []
        assert (
            owner.post(
                f"/api/inspection/devices/{device}/cameras", json={"name": "相机", "source": "0"}
            ).status_code
            == 404
        )
        assert (
            owner.post(
                "/api/inspection/devices", json={"name": "旧标签页"}, headers={"X-Workspace": other}
            ).status_code
            == 409
        )
        assert (
            owner.put(base + f"/projects/{project}/members/{who}", json={"role": None}).status_code
            == 200
        )
        assert member.get(image_url + "/original").status_code == 404
        assert member.get("/api/projects").json()["total"] == 0
        assert owner.put(base + "/members/" + who, json={"role": "admin"}).status_code == 200
        assert member.get(base + "/usage").json()["projects"]
        assert member.get(image_url + "/original").status_code == 200
        assert (
            member.delete(
                base + "/members/" + owner.get("/api/account/session").json()["user_id"]
            ).status_code
            == 403
        )
        assert owner.delete(base + "/members/" + who).status_code == 200
        assert member.get("/api/projects/" + project).status_code == 403
        assert member.get(image_url + "/original").status_code == 403
        assert owner.get("/api/projects/" + project).status_code == 200
        # Joining another space must authenticate the existing account; no password reset by invite.
        space2 = "/api/account/spaces/" + other
        assert owner.post(space2 + "/select").status_code == 200
        owner.headers["x-workspace"] = other
        grant = owner.post(space2 + "/invites", json={"email": guest["email"]}).json()["token"]
        form = guest | {"token": grant}
        assert (
            member.post(
                "/api/account/accept", json=form | {"password": secrets.token_urlsafe(20)}
            ).status_code
            == 401
        )
        assert member.post("/api/account/accept", json=form).status_code == 200
        assert member.get("/api/account/session").json()["user_id"] == who
        assert member.get("/api/projects").json()["items"] == []
        assert member.get(image_url + "/original").status_code == 404
        assert owner.put(space2 + "/members/" + who, json={"role": "owner"}).status_code == 200
        assert owner.put(space2 + "/members/" + who, json={"role": "member"}).status_code == 403
        assert owner.delete(space2 + "/members/" + who).status_code == 403
        assert member.get("/api/projects").json()["items"][0]["name"] == "样本"
