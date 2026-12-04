"""Project data round trips, atomic publication, untrusted archives and recovery."""

import hashlib
import json
import os
import shutil
import zipfile
from uuid import UUID, uuid4, uuid5

import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from ivistek_platform.modules.annotations.service import AnnotationInput, Annotations, Box
from ivistek_platform.modules.projects.models import BusinessError, CategoryInput, ProjectInput
from ivistek_platform.modules.projects.transfer_models import TransferInput
from ivistek_platform.modules.projects.transfer_routes import transfer_routes
from ivistek_platform.modules.projects.transfers import ProjectTransfers
from test_projects_data import add_file, drain, png
from test_projects_data import services as project_services

services = project_services


@pytest.fixture
def portable(services, tmp_path):
    projects, project, data = services
    category = projects.save_category(
        project.id, CategoryInput(name="A01", description="零件", color="#aabbcc")
    )
    batch = data.create_batch(project.id, "视频抽帧")
    images = [
        add_file(data, project.id, batch["id"], png((n, 20, 30)), f"frame-{n}.png")
        for n in range(3)
    ]
    data.submit(project.id, batch["id"])
    drain(data)
    annotations = Annotations(data.db)
    annotations.save(
        project.id,
        images[0],
        AnnotationInput(
            revision=0,
            mutation_id=uuid4(),
            state="completed",
            objects=[Box(id=uuid4(), category_id=category.id, x=0.1, y=0.2, width=0.3, height=0.4)],
        ),
    )
    annotations.save(
        project.id,
        images[1],
        AnnotationInput(revision=0, mutation_id=uuid4(), state="empty", objects=[]),
    )
    with data.db.connect(write=True) as connection:
        connection.execute(
            "INSERT INTO video_imports(batch_id,interval_seconds,start_seconds,filename,sha256,size_bytes,status) VALUES (?,1,0,'source.mp4',?,100,'completed')",
            (batch["id"], "a" * 64),
        )
        connection.executemany(
            "INSERT INTO video_frames VALUES (?,?)",
            [(image, index * 2.0) for index, image in enumerate(images)],
        )
    transfers = ProjectTransfers(data.db, data.files, tmp_path / "transfers")
    transfers.root.mkdir()
    return projects, project, data, transfers, images


def exported(portable):
    _, project, _, transfers, _ = portable
    job = transfers.create(
        TransferInput(request_id=uuid4(), direction="export", project_id=project.id)
    )
    assert transfers.process_one()
    assert transfers.get(job["id"])["state"] == "succeeded", transfers.get(job["id"])
    return transfers.download(job["id"])


def import_package(transfers, path, name="导入副本"):
    values = TransferInput(request_id=uuid4(), direction="import", name=name)
    job = transfers.create(values)
    temporary = transfers.root / (uuid4().hex + ".part")
    shutil.copyfile(path, temporary)
    transfers.accept(job["id"], temporary, hashlib.sha256(temporary.read_bytes()).hexdigest())
    assert transfers.create(values)["id"] == job["id"]
    assert transfers.process_one()
    return transfers.get(job["id"])


def test_roundtrip_preserves_classes_images_boxes_empty_and_video_order(portable):
    projects, project, data, transfers, original_ids = portable
    path = exported(portable)
    with zipfile.ZipFile(path) as archive:
        assert len(archive.namelist()) == 4
        manifest = json.loads(archive.read("project.json"))
        assert manifest["version"] == 1
    result = import_package(transfers, path)
    assert result["state"] == "succeeded", result
    new_id = result["project_id"]
    assert new_id != project.id
    assert projects.get(new_id).image_count == 3
    category = projects.categories(new_id)[0]
    assert (category.name, category.description, category.color) == ("A01", "零件", "#aabbcc")
    annotations = Annotations(data.db)
    items = data.images(new_id, "", "", 1, 48)["items"]
    assert [i["timestamp_seconds"] for i in items] == [0, 2, 4]
    assert [i["annotation_state"] for i in items] == ["completed", "empty", "unannotated"]
    assert [i["source_video"] for i in items] == ["source.mp4"] * 3
    for item, original in zip(items, original_ids, strict=True):
        assert (
            data.files.original(item["id"]).read_bytes()
            == data.files.original(original).read_bytes()
        )
        assert data.files.thumbnail(item["id"]).exists()
    document = annotations.get(new_id, items[0]["id"])
    assert document["objects"][0]["category_id"] == category.id
    assert document["objects"][0]["width"] == 0.3
    assert not transfers.folder(result["id"]).exists()
    # Re-import under a different name is a separate, complete project.
    again = import_package(transfers, path, "另一个副本")
    assert again["state"] == "succeeded" and again["project_id"] != new_id


@pytest.mark.parametrize(
    "damage", ["path", "duplicate", "missing", "sha", "bounds", "category", "version", "size"]
)
def test_rejects_invalid_packages_without_partial_projects(portable, tmp_path, damage):
    projects, _, data, transfers, _ = portable
    path = exported(portable)
    with zipfile.ZipFile(path) as source:
        content = {name: source.read(name) for name in source.namelist()}
    manifest = json.loads(content["project.json"])
    item = manifest["images"][0]
    if damage == "path":
        content["../escape.txt"] = b"bad"
    if damage == "missing":
        content.pop("images/" + UUID(item["id"]).hex)
    if damage == "sha":
        item["sha256"] = "0" * 64
    if damage == "bounds":
        item["annotation"]["objects"][0]["x"] = 2
    if damage == "category":
        item["annotation"]["objects"][0]["category_id"] = uuid4().hex
    if damage == "version":
        manifest["version"] = 99
    if damage == "size":
        item["size_bytes"] += 1
    content["project.json"] = json.dumps(manifest).encode()
    broken = tmp_path / "broken.zip"
    with zipfile.ZipFile(broken, "w") as archive:
        for name, value in content.items():
            archive.writestr(name, value)
        if damage == "duplicate":
            with pytest.warns(UserWarning):
                archive.writestr("project.json", content["project.json"])
    before = set(data.files.originals.iterdir())
    result = import_package(transfers, broken)
    assert result["state"] == "failed"
    assert projects.list_projects("", False, 1, 60)["total"] == 1
    assert set(data.files.originals.iterdir()) == before
    assert not (tmp_path / "escape.txt").exists()
    assert not transfers.folder(result["id"]).exists()


def test_publish_failure_rolls_back_database_and_owned_files(portable, monkeypatch):
    projects, _, data, transfers, _ = portable
    path = exported(portable)
    replace = os.replace
    moves = 0

    def fail(source, target):
        nonlocal moves
        if target.parent == data.files.originals:
            moves += 1
            if moves == 2:
                raise OSError("disk failed")
        return replace(source, target)

    monkeypatch.setattr(os, "replace", fail)
    before = set(data.files.originals.iterdir())
    result = import_package(transfers, path)
    assert result["state"] == "failed"
    assert projects.list_projects("", False, 1, 60)["total"] == 1
    assert set(data.files.originals.iterdir()) == before


def test_snapshot_pins_originals_and_freezes_annotations(portable):
    _, project, data, transfers, ids = portable
    job = transfers.create(
        TransferInput(request_id=uuid4(), direction="export", project_id=project.id)
    )
    snapshot = transfers.snapshot(job["id"], project.id)
    with pytest.raises(BusinessError):
        data.delete_image(project.id, ids[2])
    Annotations(data.db).save(
        project.id,
        ids[0],
        AnnotationInput(revision=1, mutation_id=uuid4(), state="unannotated", objects=[]),
    )
    assert len(snapshot.images[0].annotation.objects) == 1
    transfers.cancel(job["id"])
    transfers.process_one()
    assert transfers.get(job["id"])["state"] == "cancelled"
    data.delete_image(project.id, ids[2])


def test_name_conflict_after_upload_and_request_id_reuse(portable):
    projects, _, _, transfers, _ = portable
    path = exported(portable)
    values = TransferInput(request_id=uuid4(), direction="import", name="collision")
    job = transfers.create(values)
    with pytest.raises(BusinessError):
        transfers.create(values.model_copy(update={"name": "different"}))
    temp = transfers.root / "input.part"
    shutil.copyfile(path, temp)
    transfers.accept(job["id"], temp, hashlib.sha256(temp.read_bytes()).hexdigest())
    projects.create(ProjectInput(name="collision"))
    transfers.process_one()
    assert transfers.get(job["id"])["state"] == "failed"
    assert projects.list_projects("", False, 1, 60)["total"] == 2


def test_restart_cleans_uncommitted_files_and_expired_exports(portable):
    _, _, data, transfers, _ = portable
    path = exported(portable)
    os.utime(path, (0, 0))
    transfers.expire()
    assert not path.exists()
    job = transfers.create(
        TransferInput(request_id=uuid4(), direction="import", name="interrupted")
    )
    folder = transfers.folder(job["id"])
    folder.mkdir()
    orphan = uuid5(UUID(job["id"]), "orphan").hex
    data.files.original(orphan).write_bytes(b"partial")
    (folder / "published.json").write_text(json.dumps([orphan]))
    with data.db.connect(write=True) as c:
        c.execute("UPDATE project_transfers SET state='running' WHERE id=?", (job["id"],))
    transfers.start()
    transfers.close()
    assert transfers.get(job["id"])["state"] == "failed"
    assert not data.files.original(orphan).exists()
    assert not folder.exists()


def test_http_upload_download_and_same_upload_retry(portable):
    _, _, _, transfers, _ = portable
    path = exported(portable)
    app = FastAPI()
    app.include_router(transfer_routes(transfers))

    @app.exception_handler(BusinessError)
    async def failure(request, error):
        return JSONResponse({"message": error.message}, status_code=error.status)

    with TestClient(app) as client:
        assert client.get("/api/project-transfers").status_code == 200
        task = client.post(
            "/api/project-transfers",
            json={"request_id": uuid4().hex, "direction": "import", "name": "HTTP"},
        ).json()
        body = path.read_bytes()
        url = f"/api/project-transfers/{task['id']}/file"
        assert client.put(url, content=body).status_code == 200
        assert client.put(url, content=body).status_code == 200
        assert client.put(url, content=b"changed").status_code == 409
        transfers.process_one()
        assert client.get(f"/api/project-transfers/{task['id']}").json()["state"] == "succeeded"
        assert client.get(f"/api/project-transfers/{task['id']}/download").status_code == 409
        export_id = path.parent.name
        assert client.get(f"/api/project-transfers/{export_id}/download").content == body


def test_actual_app_worker_import_export_survives_restart(portable, tmp_path, monkeypatch):
    import time

    from conftest import free_port, owner_client
    from ivistek_platform.app import create_app
    from ivistek_runtime.config import Deployment, Endpoint, Node

    monkeypatch.setenv("IVISTEK_RPC_TOKEN", "project-transfer-isolated-test-123456789")
    package = exported(portable).read_bytes()
    config = Deployment(
        nodes={
            role: Node(
                service_id=role,
                data_dir=tmp_path / "isolated" / role,
                endpoint=Endpoint(address=f"127.0.0.1:{free_port()}"),
            )
            for role in ("platform", "trainer", "inference")
        }
    )

    def completed(client, identifier):
        for _ in range(200):
            result = client.get(f"/api/project-transfers/{identifier}").json()
            if result["state"] not in ("queued", "running", "uploading"):
                assert result["state"] == "succeeded", result
                return result
            time.sleep(0.05)
        pytest.fail("Background project transfer did not complete")

    with owner_client(create_app(config)) as client:
        job = client.post(
            "/api/project-transfers",
            json={"request_id": uuid4().hex, "direction": "import", "name": "真实后台导入"},
        ).json()
        assert (
            client.put(f"/api/project-transfers/{job['id']}/file", content=package).status_code
            == 200
        )
        result = completed(client, job["id"])
        project_id = result["project_id"]
        assert client.get(f"/api/projects/{project_id}").json()["image_count"] == 3
        job = client.post(
            "/api/project-transfers",
            json={"request_id": uuid4().hex, "direction": "export", "project_id": project_id},
        ).json()
        completed(client, job["id"])
        archive = client.get(f"/api/project-transfers/{job['id']}/download").content
        assert archive.startswith(b"PK")
    with owner_client(create_app(config)) as client:
        assert client.get(f"/api/projects/{project_id}").json()["image_count"] == 3
        assert client.get(f"/api/project-transfers/{job['id']}/download").content == archive
