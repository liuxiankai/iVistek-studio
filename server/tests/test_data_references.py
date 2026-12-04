"""Explain dependencies, preview deletion races and retain original bytes until explicit purge."""

from concurrent.futures import ThreadPoolExecutor
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from ivistek_platform.modules.data.recycle import RecycleBin, recycle_routes
from ivistek_platform.modules.data.references import image_reference_routes
from ivistek_platform.modules.datasets.models import DatasetOptions
from ivistek_platform.modules.datasets.routes import dataset_routes
from ivistek_platform.modules.projects.models import BusinessError, ProjectInput
from test_datasets import create
from test_validation import dataset as dataset_fixture
from test_validation import evaluation as evaluation_fixture
from test_validation import inference as inference_fixture
from test_validation import services as services_fixture
from test_validation import trainer as trainer_fixture
from test_validation import training as training_fixture

services = services_fixture
dataset = dataset_fixture
trainer = trainer_fixture
training = training_fixture
inference = inference_fixture
evaluation = evaluation_fixture


def client_for(data, datasets):
    app = FastAPI()
    app.include_router(image_reference_routes(data.db))
    app.include_router(dataset_routes(datasets))
    app.include_router(recycle_routes(RecycleBin(data)))

    @app.exception_handler(BusinessError)
    async def business_error(request, error):
        return JSONResponse({"message": error.message}, status_code=error.status)

    return TestClient(app)


def test_preview_delete_replay_then_explicit_reclamation(dataset):
    _, project, data, annotations, datasets, _, ids, _ = dataset
    version, _ = create(datasets, project.id)
    data.delete_image(project.id, ids[0])
    recycle = RecycleBin(data)
    assert recycle.listing(project.id, 1, 48, True)["total"] == 0
    preview = datasets.deletion_preview(project.id, version["id"])
    assert preview["can_delete"] and preview["reclaimable_images"] == 1
    size = sum(
        path.stat().st_size for path in [data.files.original(ids[0]), data.files.thumbnail(ids[0])]
    )
    assert preview["reclaimable_bytes"] == size and preview["released_bytes"] == 0
    result = datasets.delete(project.id, version["id"], preview["fingerprint"])
    assert result["released_bytes"] == 0 and result["reclaimable_images"] == 1
    assert datasets.delete(project.id, version["id"], preview["fingerprint"]) == result
    with pytest.raises(BusinessError, match="其他删除请求"):
        datasets.delete(project.id, version["id"], "f" * 64)
    assert data.files.original(ids[0]).is_file()
    assert annotations.get(project.id, ids[1])["state"] == "completed"
    assert recycle.listing(project.id, 1, 48, True)["total"] == 1
    assert recycle.purge(project.id, [ids[0]])["results"][0]["released_bytes"] == size
    assert not data.files.original(ids[0]).exists()
    assert data.files.original(ids[1]).is_file()


def test_shared_and_derived_versions_explain_why_images_remain(dataset):
    _, project, data, _, datasets, _, ids, _ = dataset
    base, _ = create(datasets, project.id)
    child, _ = create(datasets, project.id, "V2", DatasetOptions(base_version_id=UUID(base["id"])))
    data.delete_image(project.id, ids[0])
    blocked = datasets.deletion_preview(project.id, base["id"])
    reference = blocked["references"]["items"][0]
    assert reference["kind"] == "derived_version" and reference["href"].endswith(
        f"?version={child['id']}"
    )
    assert not blocked["can_delete"]
    preview = datasets.deletion_preview(project.id, child["id"])
    assert preview["reclaimable_images"] == 0 and preview["retained_trashed_count"] == 1
    datasets.delete(project.id, child["id"], preview["fingerprint"])
    assert datasets.deletion_preview(project.id, base["id"])["reclaimable_images"] == 1


def test_stale_preview_and_concurrent_restore_never_authorize_stale_delete(dataset):
    _, project, data, _, datasets, _, ids, _ = dataset
    version, _ = create(datasets, project.id)
    preview = datasets.deletion_preview(project.id, version["id"])
    data.delete_image(project.id, ids[0])
    with pytest.raises(BusinessError, match="已变化"):
        datasets.delete(project.id, version["id"], preview["fingerprint"])
    current = datasets.deletion_preview(project.id, version["id"])
    recycle = RecycleBin(data)
    with ThreadPoolExecutor(2) as pool:
        restore = pool.submit(recycle.restore, project.id, [ids[0]])
        delete = pool.submit(datasets.delete, project.id, version["id"], current["fingerprint"])
        assert restore.result()["restored_ids"] == [ids[0]]
        try:
            result = delete.result()
            assert result["released_bytes"] == 0
        except BusinessError as error:
            assert "已变化" in error.message
    assert data.files.original(ids[0]).exists()
    assert recycle.listing(project.id, 1, 48)["total"] == 0


def test_image_references_include_indirect_training_models_validation_and_ai(evaluation, dataset):
    service, project, values, _ = evaluation
    _, _, data, _, datasets, _, ids, _ = dataset
    run = service.create(project.id, values)
    ai_id = uuid4().hex
    with data.db.connect(write=True) as connection:
        connection.execute(
            "INSERT INTO ai_jobs VALUES (?,?,?,?,?,?,?)",
            (ai_id, project.id, uuid4().hex, "hash", "{}", "succeeded", "2026-12-01"),
        )
        connection.execute(
            "INSERT INTO ai_items(id,job_id,image_id,revision,state) VALUES (?,?,?,?,?)",
            (uuid4().hex, ai_id, ids[0], 1, "accepted"),
        )
    with client_for(data, datasets) as client:
        result = client.get(f"/api/projects/{project.id}/images/{ids[0]}/references").json()
        kinds = {item["kind"] for item in result["items"]}
        assert kinds == {"dataset_version", "training", "model", "validation", "ai"}
        validation = next(item for item in result["items"] if item["kind"] == "validation")
        assert validation["via_id"] == values.dataset_id.hex
        assert validation["href"].endswith(f"?task={run['id']}")
        preview = datasets.deletion_preview(project.id, values.dataset_id.hex)
        assert not preview["can_delete"] and preview["references"]["total"] == 3
        with pytest.raises(BusinessError, match="验证记录引用"):
            datasets.delete(project.id, values.dataset_id.hex, preview["fingerprint"])


def test_busy_exports_scope_archive_and_http_confirmation(dataset):
    projects, project, data, _, datasets, _, ids, _ = dataset
    version, _ = create(datasets, project.id)
    other = projects.create(ProjectInput(name="另一个项目"))
    with data.db.connect(write=True) as connection:
        connection.execute(
            "INSERT INTO image_references VALUES (?,'dataset-export',?)", (ids[0], uuid4().hex)
        )
    assert not datasets.deletion_preview(project.id, version["id"])["can_delete"]
    with client_for(data, datasets) as client:
        base = f"/api/projects/{project.id}/datasets/{version['id']}"
        assert client.get(f"/api/projects/{other.id}/images/{ids[0]}/references").status_code == 404
        assert (
            client.get(
                f"/api/projects/{other.id}/datasets/{version['id']}/deletion-preview"
            ).status_code
            == 404
        )
        assert client.get(f"{base}/references?page=0").status_code == 422
        assert (
            client.post(f"{base}/delete", json={"fingerprint": "a" * 64, "force": True}).status_code
            == 422
        )
        assert client.delete(base).status_code == 409
        with data.db.connect(write=True) as connection:
            connection.execute("DELETE FROM image_references WHERE owner_type='dataset-export'")
            connection.execute("UPDATE projects SET archived=1 WHERE id=?", (project.id,))
        assert not client.get(f"{base}/deletion-preview").json()["can_delete"]
        with data.db.connect(write=True) as connection:
            connection.execute("UPDATE projects SET archived=0 WHERE id=?", (project.id,))
        preview = client.get(f"{base}/deletion-preview").json()
        result = client.post(f"{base}/delete", json={"fingerprint": preview["fingerprint"]})
        assert result.status_code == 200 and result.json()["released_bytes"] == 0


def test_pagination_missing_reference_index_and_import_protection(dataset):
    _, project, data, _, datasets, _, ids, _ = dataset
    version, _ = create(datasets, project.id)
    data.delete_image(project.id, ids[0])
    with data.db.connect(write=True) as connection:
        connection.execute("DELETE FROM image_references WHERE owner_type='dataset_version'")
        connection.executemany(
            "INSERT INTO image_references VALUES (?,'external-test',?)",
            [(ids[1], uuid4().hex) for _ in range(55)],
        )
    recycle = RecycleBin(data)
    assert recycle.purge(project.id, [ids[0]])["skipped"]
    assert recycle.listing(project.id, 1, 48, True)["total"] == 0
    with client_for(data, datasets) as client:
        base = f"/api/projects/{project.id}/images/{ids[1]}/references"
        assert len(client.get(base).json()["items"]) == 50
        assert client.get(base + "?page=2").json()["total"] == 56
        assert len(client.get(base + "?page=2").json()["items"]) == 6
    data.create_batch(project.id, "仍在上传")
    preview = datasets.deletion_preview(project.id, version["id"])
    assert preview["importing"] and preview["reclaimable_images"] == 0
