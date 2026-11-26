"""Deletion must preserve other projects and remain safe across failures and retries."""

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from ivistek_platform.modules.datasets.export import DatasetExport
from ivistek_platform.modules.projects.deletion import ProjectDeletion, deletion_routes
from ivistek_platform.modules.projects.models import BusinessError, ProjectInput, now
from test_datasets import create
from test_datasets import dataset as dataset_fixture
from test_datasets import services as services_fixture
from test_projects_data import add_file, png

services = services_fixture
dataset = dataset_fixture


def history(data, project, version):
    job = uuid4().hex
    with data.db.connect(write=True) as connection:
        connection.execute(
            "INSERT INTO training_tasks(id,project_id,dataset_id,name,request_id,request_hash,options_json,state,created_at,updated_at) VALUES (?,?,?,?,?,?,'{}','succeeded',?,?)",
            (job, project.id, version["id"], "model", job, "hash", now(), now()),
        )
        connection.execute(
            "INSERT INTO model_versions VALUES (?,?,?,?,?,?,?,?)",
            (job, project.id, version["id"], "model", "a" * 64, 3, "{}", now()),
        )
    return job


def test_full_project_deletion_is_atomic_and_cleans_owned_files(dataset):
    projects, project, data, _, datasets, _, ids, batch = dataset
    version, _ = create(datasets, project.id)
    job = history(data, project, version)
    second = history(data, project, version)
    root = data.files.root.parent
    model = root / "training" / "models" / f"{job}.pt"
    model.parent.mkdir(parents=True)
    model.write_bytes(b"abc")
    other = projects.create(ProjectInput(name="保留项目"))
    untouched = root / "training" / "models" / f"{uuid4().hex}.pt"
    untouched.write_bytes(b"keep")
    run, export, transfer = (uuid4().hex for _ in range(3))
    with data.db.connect(write=True) as connection:
        connection.execute("UPDATE training_tasks SET base_model_id=? WHERE id=?", (job, second))
        connection.execute(
            "INSERT INTO validation_runs(id,project_id,model_id,dataset_id,name,request_id,request_hash,options_json,context_json,state,total,created_at,updated_at) VALUES (?,?,?,?,?,?,'hash','{}','{}','succeeded',10,?,?)",
            (run, project.id, job, version["id"], "validation", run, now(), now()),
        )
        connection.execute("INSERT INTO validation_results VALUES (?,?,1,0,0,'{}')", (run, ids[0]))
        connection.execute(
            "INSERT INTO validation_reviews(run_id,image_id,status,created_at,updated_at) VALUES (?,?,'confirmed',?,?)",
            (run, ids[0], now(), now()),
        )
        connection.execute(
            "INSERT INTO model_exports(id,project_id,model_id,request_id,options_json,state,created_at,updated_at) VALUES (?,?,?,?,'{}','succeeded',?,?)",
            (export, project.id, job, export, now(), now()),
        )
        connection.execute(
            "INSERT INTO project_transfers(id,input_json,direction,project_id,name,state,created_at,updated_at) VALUES (?,'{}','export',?,?,'succeeded',?,?)",
            (transfer, project.id, project.name, now(), now()),
        )
    package = root / "project-transfers" / transfer / "project.zip"
    package.parent.mkdir(parents=True)
    package.write_bytes(b"export")
    deletion = ProjectDeletion(data.db, root)
    with pytest.raises(BusinessError, match="名称不匹配"):
        deletion.delete(project.id, "wrong")
    assert projects.get(project.id).image_count == 10
    assert deletion.delete(project.id, project.name) == {"state": "pending"}
    with pytest.raises(BusinessError, match="不存在"):
        projects.get(project.id)
    assert projects.get(other.id).name == "保留项目"
    # Logical removal commits first. A restarted process finishes physical cleanup.
    assert model.exists() and data.files.original(ids[0]).exists()
    ProjectDeletion(data.db, root).cleanup()
    assert not model.exists() and not package.exists()
    assert all(
        not data.files.original(i).exists() and not data.files.thumbnail(i).exists() for i in ids
    )
    assert untouched.read_bytes() == b"keep"
    assert deletion.delete(project.id, project.name) == {"state": "completed"}
    with data.db.connect() as connection:
        assert not connection.execute("PRAGMA foreign_key_check").fetchall()
        assert (
            connection.execute(
                "SELECT state FROM project_transfers WHERE id=?", (transfer,)
            ).fetchone()[0]
            == "expired"
        )
    assert projects.create(ProjectInput(name=project.name)).id != project.id


@pytest.mark.parametrize("kind", ["import", "training", "transfer", "application", "lease"])
def test_busy_project_cannot_be_partially_deleted(dataset, kind):
    projects, project, data, _, datasets, _, ids, _ = dataset
    version, _ = create(datasets, project.id)
    if kind == "import":
        data.create_batch(project.id, "upload in progress")
    with data.db.connect(write=True) as connection:
        if kind == "training":
            connection.execute(
                "INSERT INTO training_tasks(id,project_id,dataset_id,name,request_id,request_hash,options_json,state,created_at,updated_at) VALUES (?,?,?,'running','req','hash','{}','running',?,?)",
                (uuid4().hex, project.id, version["id"], now(), now()),
            )
        elif kind == "transfer":
            connection.execute(
                "INSERT INTO project_transfers(id,input_json,direction,project_id,name,state,created_at,updated_at) VALUES (?,'{}','export',?,'export','running',?,?)",
                (uuid4().hex, project.id, now(), now()),
            )
        elif kind == "application":
            connection.execute(
                "INSERT INTO detection_apps(id,name,revision,config_json,created_at,updated_at) VALUES (?,'现场应用',1,?,?,?)",
                (uuid4().hex, json.dumps({"plans": [{"project_id": project.id}]}), now(), now()),
            )
        elif kind == "lease":
            connection.execute(
                "INSERT INTO image_references VALUES (?,'assistance','busy')", (ids[0],)
            )
    with pytest.raises(BusinessError):
        ProjectDeletion(data.db, data.files.root.parent).delete(project.id, project.name)
    assert projects.get(project.id).image_count == 10
    with data.db.connect() as connection:
        assert not connection.execute("SELECT * FROM project_deletions").fetchall()


def test_file_lock_retry_and_parallel_repeated_delete(dataset, monkeypatch):
    _, project, data, *_ = dataset
    deletion = ProjectDeletion(data.db, data.files.root.parent)
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert (
            list(pool.map(lambda _: deletion.delete(project.id, project.name), range(2)))
            == [{"state": "pending"}] * 2
        )
    unlink = Path.unlink

    def locked(path, *args, **kwargs):
        if path.parent == data.files.originals:
            raise PermissionError("locked by viewer")
        return unlink(path, *args, **kwargs)

    with monkeypatch.context() as context:
        context.setattr(Path, "unlink", locked)
        deletion.cleanup()
    with data.db.connect() as connection:
        assert (
            connection.execute("SELECT state,error FROM project_deletions").fetchone()["state"]
            == "pending"
        )
    deletion.cleanup()
    assert deletion.delete(project.id, project.name) == {"state": "completed"}


def test_dataset_export_holds_project_until_package_is_built(dataset):
    _, project, data, _, datasets, *_ = dataset
    version, _ = create(datasets, project.id)
    deletion = ProjectDeletion(data.db, data.files.root.parent)

    def progress(done, total):
        with pytest.raises(BusinessError, match="占用"):
            deletion.delete(project.id, project.name)

    with DatasetExport(datasets).build(project.id, version["id"], progress=progress):
        pass
    deletion.delete(project.id, project.name)


def test_http_confirmation_and_archived_project_deletion(services):
    projects, project, data = services
    projects.archive(project.id, True)
    app = FastAPI()
    app.include_router(deletion_routes(ProjectDeletion(data.db, data.files.root.parent)))

    @app.exception_handler(BusinessError)
    async def error(request, cause):
        return JSONResponse({"message": cause.message}, status_code=cause.status)

    with TestClient(app) as client:
        assert client.request("DELETE", f"/api/projects/{project.id}", json={}).status_code == 422
        assert (
            client.request(
                "DELETE", f"/api/projects/{project.id}", json={"name": "wrong"}
            ).status_code
            == 409
        )
        assert (
            client.request(
                "DELETE", f"/api/projects/{project.id}", json={"name": project.name}
            ).status_code
            == 202
        )


def test_cancelled_decode_cannot_leave_files_after_project_removal(services, monkeypatch):
    _, project, data = services
    batch = data.create_batch(project.id, "cancel during decode")
    identifier = add_file(data, project.id, batch["id"], png())
    data.submit(project.id, batch["id"])
    decode = data.files.decode
    deletion = ProjectDeletion(data.db, data.files.root.parent)

    def cancel_and_delete(*args):
        result = decode(*args)
        data.cancel(project.id, batch["id"])
        deletion.delete(project.id, project.name)
        deletion.cleanup()
        return result

    monkeypatch.setattr(data.files, "decode", cancel_and_delete)
    with pytest.raises(BusinessError):
        data.process_one()
    assert not data.files.original(identifier).exists()
    assert not data.files.thumbnail(identifier).exists()
    assert not data.files.staged(identifier).exists()
