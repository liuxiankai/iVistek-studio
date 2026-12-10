"""Exercise persisted project/data workflows, failed imports and restart recovery."""

import hashlib
import io
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from conftest import free_port, owner_client
from ivistek_platform.app import create_app
from ivistek_platform.infrastructure.database import Database
from ivistek_platform.modules.data.service import DataService
from ivistek_platform.modules.data.storage import ImageFiles
from ivistek_platform.modules.projects.models import BusinessError, CategoryInput, ProjectInput
from ivistek_platform.modules.projects.repository import Projects
from ivistek_runtime.config import Deployment, Endpoint, Node
from PIL import Image


def png(color=(20, 100, 170), size=(80, 60)):
    output = io.BytesIO()
    with Image.new("RGB", size, color) as image:
        image.save(output, format="PNG")
    return output.getvalue()


@pytest.fixture
def services(tmp_path):
    database = Database(tmp_path / "platform.sqlite3")
    database.migrate()
    files = ImageFiles(tmp_path / "images")
    files.prepare()
    projects = Projects(database)
    project = projects.create(ProjectInput(name="制动阀", description="现场图片"))
    data = DataService(database, files)
    return projects, project, data


def add_file(data, project_id, batch_id, content, filename="现场.png", identifier=None):
    identifier = identifier or uuid4().hex
    path = data.files.staging / f"{uuid4().hex}.part"
    path.write_bytes(content)
    try:
        data.accept(
            project_id,
            batch_id,
            identifier,
            filename,
            hashlib.sha256(content).hexdigest(),
            len(content),
            path,
        )
    finally:
        path.unlink(missing_ok=True)
    return identifier


def drain(data):
    for _ in range(100):
        if not data.process_one():
            return
    pytest.fail("Import did not finish")


def test_project_categories_conflicts_and_archive_survive_restart(services):
    projects, project, data = services
    category = projects.save_category(
        project.id, CategoryInput(name="seal_ring", description="密封圈", color="#FFAA00")
    )
    renamed = projects.save_category(
        project.id, CategoryInput(name="seal", description="密封环", color="#334455"), category.id
    )
    assert renamed.id == category.id
    with pytest.raises(BusinessError):
        projects.create(ProjectInput(name=" 制动阀 "))
    with pytest.raises(BusinessError):
        projects.save_category(project.id, CategoryInput(name="SEAL", color="#000000"))
    projects.archive(project.id, True)
    with pytest.raises(BusinessError):
        data.create_batch(project.id, "不允许")
    with pytest.raises(BusinessError):
        projects.update(project.id, ProjectInput(name="不可修改"))
    restarted = Projects(Database(projects.db.path))
    restarted.db.migrate()
    assert restarted.get(project.id).archived
    assert restarted.categories(project.id)[0].id == category.id
    restarted.archive(project.id, False)
    listing = restarted.list_projects("制动", False, 1, 12)
    assert (listing["total"], listing["category_count"]) == (1, 1)


def test_import_reports_duplicate_corruption_and_preserves_original(services):
    projects, project, data = services
    batch = data.create_batch(project.id, "现场第一批")
    content = png()
    first = add_file(data, project.id, batch["id"], content)
    add_file(data, project.id, batch["id"], content, "重复.png")
    add_file(data, project.id, batch["id"], b"not an image", "损坏.png")
    # Request replay is idempotent and cannot replace another file.
    add_file(data, project.id, batch["id"], content, identifier=first)
    with pytest.raises(BusinessError):
        add_file(data, project.id, batch["id"], png((1, 2, 3)), identifier=first)
    with pytest.raises(BusinessError):
        projects.archive(project.id, True)
    data.submit(project.id, batch["id"])
    drain(data)
    summary = data.batch(project.id, batch["id"])
    assert (summary["succeeded"], summary["duplicate"], summary["failed"], summary["state"]) == (
        1,
        1,
        1,
        "completed",
    )
    assert data.files.original(first).read_bytes() == content
    assert data.files.thumbnail(first).is_file()
    assert data.issues(project.id, batch["id"], 1)["total"] == 2
    assert data.images(project.id, "现场", batch["id"], 1, 48)["total"] == 1
    assert projects.get(project.id).image_count == 1


def test_image_reference_guard_and_project_isolation(services):
    projects, project, data = services
    batch = data.create_batch(project.id, "批次")
    image_id = add_file(data, project.id, batch["id"], png())
    data.submit(project.id, batch["id"])
    drain(data)
    other = projects.create(ProjectInput(name="其他项目"))
    assert projects.list_projects("", False, 1, 1)["image_count"] == 1
    assert projects.list_projects("其他", False, 1, 12)["image_count"] == 0
    assert projects.list_projects("", False, 1, 12, member="unassigned")["image_count"] == 0
    with pytest.raises(BusinessError):
        data.image(other.id, image_id)
    with pytest.raises(BusinessError):
        data.cancel(other.id, batch["id"])
    with data.db.connect(write=True) as connection:
        connection.execute(
            "INSERT INTO image_references VALUES (?,?,?)",
            (image_id, "dataset_version", "test-version"),
        )
    data.delete_image(project.id, image_id)
    assert data.files.original(image_id).exists()
    with data.db.connect(write=True) as connection:
        connection.execute("DELETE FROM image_references")
    data.delete_image(project.id, image_id)
    assert data.images(project.id, "", "", 1, 48)["total"] == 0
    assert projects.list_projects("", False, 1, 12)["image_count"] == 0
    assert data.files.original(
        image_id
    ).exists()  # Soft deletion does not break the physical archive.
    second = data.create_batch(project.id, "重新导入")
    add_file(data, project.id, second["id"], png())
    data.submit(project.id, second["id"])
    drain(data)
    assert data.batch(project.id, second["id"])["succeeded"] == 1


def test_pending_batch_and_published_file_resume_after_restart(services):
    projects, project, data = services
    batch = data.create_batch(project.id, "恢复测试")
    identifier = add_file(data, project.id, batch["id"], png())
    data.submit(project.id, batch["id"])
    with data.db.connect(write=True) as connection:
        connection.execute("UPDATE imports SET state='running'")
        connection.execute("UPDATE import_items SET state='running'")
    # Simulates a crash after filesystem publication but before DB commit.
    data.files.decode(identifier, hashlib.sha256(png()).hexdigest())
    restarted = DataService(Database(data.db.path), data.files)
    restarted.start()
    try:
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if restarted.batch(project.id, batch["id"])["state"] == "completed":
                break
            time.sleep(0.02)
        assert restarted.batch(project.id, batch["id"])["succeeded"] == 1
        assert projects.get(project.id).image_count == 1
    finally:
        restarted.close()


def test_cancel_upload_and_queued_batch_never_adds_images(services):
    _, project, data = services
    batch = data.create_batch(project.id, "取消测试")
    identifier = add_file(data, project.id, batch["id"], png())
    data.submit(project.id, batch["id"])
    data.cancel(project.id, batch["id"])
    drain(data)
    assert data.batch(project.id, batch["id"])["state"] == "cancelled"
    assert data.images(project.id, "", "", 1, 48)["total"] == 0
    with pytest.raises(BusinessError):
        add_file(data, project.id, batch["id"], png(), identifier=uuid4().hex)
    data._clean_cancelled()
    assert not data.files.staged(identifier).exists()


def test_cancel_during_decode_removes_uncommitted_files(services, monkeypatch):
    _, project, data = services
    batch = data.create_batch(project.id, "处理中取消")
    identifier = add_file(data, project.id, batch["id"], png())
    data.submit(project.id, batch["id"])
    decode = data.files.decode

    def cancel_after_publish(item_id, sha):
        result = decode(item_id, sha)
        data.cancel(project.id, batch["id"])
        return result

    monkeypatch.setattr(data.files, "decode", cancel_after_publish)
    drain(data)
    assert data.batch(project.id, batch["id"])["state"] == "cancelled"
    assert data.images(project.id, "", "", 1, 48)["total"] == 0
    assert not data.files.original(identifier).exists()
    assert not data.files.thumbnail(identifier).exists()


def test_startup_cleans_partial_upload_but_keeps_accepted_files(services):
    _, project, data = services
    batch = data.create_batch(project.id, "上传中断")
    identifier = add_file(data, project.id, batch["id"], png())
    interrupted = data.files.staging / f"{uuid4().hex}.part"
    interrupted.write_bytes(b"partial")
    data.start()
    try:
        assert not interrupted.exists()
        assert data.files.staged(identifier).exists()
        assert data.batch(project.id, batch["id"])["state"] == "uploading"
    finally:
        data.close()


def test_concurrent_same_name_creation_commits_once(services):
    projects, _, _ = services

    def create():
        try:
            projects.create(ProjectInput(name="同名项目"))
            return True
        except BusinessError:
            return False

    with ThreadPoolExecutor(max_workers=4) as pool:
        assert sum(pool.map(lambda _: create(), range(4))) == 1


def test_old_unfinished_import_remains_accessible_after_many_batches(services):
    _, project, data = services
    unfinished = data.create_batch(project.id, "尚未完成的上传")
    for index in range(52):
        batch = data.create_batch(project.id, f"后续批次 {index}")
        data.cancel(project.id, batch["id"])
    visible = data.batches(project.id)
    assert len(visible) == 50
    assert visible[0]["id"] == unfinished["id"]


def test_migration_failure_rolls_back_and_newer_schema_is_rejected(tmp_path, monkeypatch):
    from ivistek_platform.infrastructure import database as module

    db = Database(tmp_path / "db.sqlite3")
    original = module.MIGRATIONS
    monkeypatch.setattr(
        module, "MIGRATIONS", ((1, ("CREATE TABLE partial (id TEXT)", "INVALID SQL")),)
    )
    with pytest.raises(sqlite3.Error):
        db.migrate()
    with db.connect() as connection:
        assert not connection.execute(
            "SELECT name FROM sqlite_master WHERE name='partial'"
        ).fetchall()
    monkeypatch.setattr(module, "MIGRATIONS", original)
    db.migrate()
    with db.connect(write=True) as connection:
        connection.execute("INSERT INTO schema_migrations(version) VALUES (999)")
    with pytest.raises(RuntimeError):
        db.migrate()


def test_http_upload_limits_validation_and_persistence(tmp_path, monkeypatch):
    monkeypatch.setenv("IVISTEK_RPC_TOKEN", "isolated-platform-http-token-1234567890")
    config = Deployment(
        nodes={
            role: Node(
                service_id=role,
                data_dir=tmp_path / role,
                endpoint=Endpoint(address=f"127.0.0.1:{free_port()}"),
            )
            for role in ("platform", "trainer", "inference")
        },
    )
    app = create_app(config)
    with owner_client(app) as client:
        assert client.post("/api/projects", json={"name": "   "}).status_code == 422
        assert (
            client.post("/api/projects", json={"name": "不支持", "task": "segment"}).status_code
            == 422
        )
        created = client.post("/api/projects", json={"name": "HTTP 项目"})
        assert created.status_code == 201
        identifier = created.json()["id"]
        base = f"/api/projects/{identifier}"
        batch = client.post(f"{base}/imports", json={"name": "图片批次"}).json()["id"]
        endpoint = f"{base}/imports/{batch}/files/{uuid4()}?filename=test.png"
        assert (
            client.put(endpoint, content=b"", headers={"content-length": "30000000"}).status_code
            == 413
        )
        assert client.put(endpoint, content=b"").status_code == 422
        assert client.put(endpoint, content=png()).status_code == 204
        assert client.post(f"{base}/imports/{batch}/submit").status_code == 200
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if client.get(f"{base}/imports/{batch}").json()["state"] == "completed":
                break
            time.sleep(0.02)
        images = client.get(f"{base}/images").json()
        assert images["total"] == 1
        image_id = images["items"][0]["id"]
        references = client.get(f"{base}/images/{image_id}/references")
        assert references.status_code == 200
        assert references.json()["image"]["id"] == image_id
        assert references.json()["total"] == 0
        response = client.get(f"{base}/images/{image_id}/thumbnail")
        assert response.status_code == 200 and response.headers["content-type"] == "image/jpeg"
        assert client.get(f"{base}/images/{image_id}/private").status_code == 404
        assert not list((tmp_path / "platform/images/staging").glob("*.part"))
    with owner_client(create_app(config)) as client:
        assert client.get(f"/api/projects/{identifier}").json()["image_count"] == 1
