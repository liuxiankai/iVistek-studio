"""Bounded deletion protects references, isolates projects, and replays safely."""

import sqlite3
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from ivistek_platform.modules.annotations.service import AnnotationInput, Annotations
from ivistek_platform.modules.api import routes
from ivistek_platform.modules.projects.models import BusinessError, ProjectInput
from test_projects_data import add_file, drain, png
from test_projects_data import services as services_fixture

services = services_fixture


@pytest.fixture
def deletion(services):
    projects, project, data = services
    batch = data.create_batch(project.id, "removal")
    ids = [add_file(data, project.id, batch["id"], png((i, 2, 3)), f"{i}.png") for i in range(4)]
    data.submit(project.id, batch["id"])
    drain(data)
    return projects, project, data, ids


def test_bulk_delete_preserves_references_and_is_idempotent(deletion):
    projects, project, data, ids = deletion
    Annotations(data.db).save(
        project.id,
        ids[1],
        AnnotationInput(revision=0, mutation_id=uuid4(), state="empty", objects=[]),
    )
    with data.db.connect(write=True) as connection:
        connection.execute(
            "INSERT INTO image_references VALUES (?,?,?)", (ids[2], "dataset_version", "frozen")
        )
    result = data.delete_images(project.id, [*ids, ids[0]])
    assert result["deleted_ids"] == [ids[0], ids[3]]
    assert [entry["id"] for entry in result["skipped"]] == ids[1:3]
    assert "标注" in result["skipped"][0]["reason"]
    assert "引用" in result["skipped"][1]["reason"]
    assert projects.get(project.id).image_count == 2
    assert data.files.original(ids[0]).exists()
    replay = data.delete_images(project.id, ids)
    assert not replay["deleted_ids"]
    assert replay["already_deleted_ids"] == [ids[0], ids[3]]
    data.delete_image(project.id, ids[0])
    with pytest.raises(BusinessError):
        Annotations(data.db).save(
            project.id,
            ids[0],
            AnnotationInput(revision=0, mutation_id=uuid4(), state="empty", objects=[]),
        )


def test_bulk_delete_project_scope_archive_and_failure_rollback(deletion, monkeypatch):
    projects, project, data, ids = deletion
    other = projects.create(ProjectInput(name="other"))
    result = data.delete_images(other.id, [ids[0], uuid4().hex])
    assert not result["deleted_ids"] and len(result["skipped"]) == 2
    assert all(not entry["filename"] for entry in result["skipped"])
    projects.archive(project.id, True)
    with pytest.raises(BusinessError):
        data.delete_images(project.id, ids)
    projects.archive(project.id, False)
    original = data._delete_image

    def fail(connection, project_id, image_id):
        if image_id == ids[1]:
            raise sqlite3.OperationalError("simulated failure")
        original(connection, project_id, image_id)

    monkeypatch.setattr(data, "_delete_image", fail)
    with pytest.raises(sqlite3.OperationalError):
        data.delete_images(project.id, ids)
    assert projects.get(project.id).image_count == 4


def test_delete_http_limits_unknown_fields_and_single_endpoint(deletion):
    projects, project, data, ids = deletion
    app = FastAPI()
    app.include_router(routes(projects, data))
    app.add_exception_handler(
        BusinessError,
        lambda request, error: JSONResponse({"message": error.message}, status_code=error.status),
    )
    with TestClient(app) as client:
        path = f"/api/projects/{project.id}/images"
        for values in (
            {"image_ids": []},
            {"image_ids": [ids[0]] * 201},
            {"image_ids": ["invalid"]},
            {"image_ids": [ids[0]], "all": True},
        ):
            assert client.post(f"{path}/bulk-delete", json=values).status_code == 422
        result = client.post(f"{path}/bulk-delete", json={"image_ids": ids[:2]})
        assert result.status_code == 200 and result.json()["deleted_ids"] == ids[:2]
        assert client.delete(f"{path}/{ids[2]}").status_code == 204
        assert client.delete(f"{path}/{ids[2]}").status_code == 204
        assert client.get(f"{path}/{ids[2]}/original").status_code == 404
        assert projects.get(project.id).image_count == 1
