"""Data lifecycle, immutable history, failure recovery and authenticated disk inventory."""

import os
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import UUID

import grpc
import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from ivistek_contracts.v1 import storage_pb2, storage_pb2_grpc
from ivistek_platform.modules.api import routes
from ivistek_platform.modules.data.recycle import RecycleBin, recycle_routes
from ivistek_platform.modules.data.usage import StorageOverview, node_usage
from ivistek_platform.modules.datasets.export import DatasetExport
from ivistek_platform.modules.datasets.models import DatasetOptions
from ivistek_platform.modules.projects.models import BusinessError, ProjectInput
from ivistek_runtime.health import serve
from ivistek_runtime.rpc import connect, credentials
from ivistek_runtime.storage import inventory
from test_datasets import create
from test_datasets import dataset as dataset_fixture
from test_project_transfers import exported
from test_project_transfers import portable as portable_fixture
from test_projects_data import add_file, drain, png
from test_projects_data import services as services_fixture

services = services_fixture
dataset = dataset_fixture
portable = portable_fixture


def test_retention_filters_separate_history_and_temporary_occupancy(dataset):
    projects, project, data, _, datasets, _, ids, _ = dataset
    version, _ = create(datasets, project.id)
    recycle = RecycleBin(data)
    for identifier in ids[:3]:
        data.delete_image(project.id, identifier)
    with data.db.connect(write=True) as connection:
        for identifier in ids[:2]:
            connection.execute("DELETE FROM dataset_images WHERE image_id=?", (identifier,))
            connection.execute(
                "DELETE FROM image_references WHERE image_id=? AND owner_type='dataset_version'",
                (identifier,),
            )
        connection.execute(
            "INSERT INTO image_references VALUES (?,'project-transfer','temporary')", (ids[1],)
        )
    listing = recycle.listing(project.id, 1, 48)
    assert {key: listing["summary"][key] for key in ("reclaimable", "retained", "blocked")} == {
        "reclaimable": 1,
        "retained": 1,
        "blocked": 1,
    }
    for status, identifier in zip(("reclaimable", "blocked", "retained"), ids[:3], strict=True):
        result = recycle.listing(project.id, 1, 1, status=status)
        assert result["total"] == 1 and result["items"][0]["id"] == identifier
        assert result["items"][0]["retention"] == status
        assert recycle.listing(project.id, 2, 1, status=status)["items"] == []
        assert recycle.listing(project.id, 1, 48, status=status, search="no-match")["total"] == 0
    retained = recycle.listing(project.id, 1, 48, status="retained")["items"][0]
    assert version["name"] in retained["reason"]
    assert (
        retained["references"][0]["href"]
        == f"/projects/{project.id}/datasets?version={version['id']}"
    )
    projects.archive(project.id, True)
    assert recycle.listing(project.id, 1, 48, status="blocked")["total"] == 2
    assert recycle.listing(project.id, 1, 48, status="reclaimable")["total"] == 0


def test_purge_preview_is_read_only_scoped_and_rechecks_new_references(dataset, monkeypatch):
    _, project, data, _, datasets, _, ids, _ = dataset
    version, _ = create(datasets, project.id)
    recycle = RecycleBin(data)
    for identifier in ids[:2]:
        data.delete_image(project.id, identifier)
    with data.db.connect(write=True) as connection:
        connection.execute("DELETE FROM dataset_images WHERE image_id=?", (ids[0],))
        connection.execute(
            "DELETE FROM image_references WHERE image_id=? AND owner_type='dataset_version'",
            (ids[0],),
        )
    preview = recycle.preview(project.id, [ids[0], ids[1], ids[2], "f" * 32, ids[0]])
    assert preview["selected_count"] == 4
    assert preview["eligible_ids"] == [ids[0]]
    assert preview["retained_count"] == 1 and preview["blocked_count"] == 2
    assert preview["estimated_bytes"] == sum(
        p.stat().st_size for p in (data.files.original(ids[0]), data.files.thumbnail(ids[0]))
    )
    assert preview["estimate_complete"]
    assert recycle.listing(project.id, 1, 48)["total"] == 2
    assert data.files.original(ids[0]).exists()
    with data.db.connect() as connection:
        assert connection.execute("SELECT count(*) FROM image_purges").fetchone()[0] == 0

    def fail(path):
        raise PermissionError("unreadable")

    monkeypatch.setattr("ivistek_platform.modules.data.recycle.plain_path", fail)
    assert not recycle.preview(project.id, [ids[0]])["estimate_complete"]
    with data.db.connect(write=True) as connection:
        connection.execute(
            "INSERT INTO image_references VALUES (?,'dataset_version',?)", (ids[0], version["id"])
        )
    assert recycle.purge(project.id, preview["eligible_ids"])["skipped"]
    assert data.files.original(ids[0]).exists()


def test_recycle_search_summary_and_action_availability(dataset):
    projects, project, data, _, _, _, ids, _ = dataset
    recycle = RecycleBin(data)
    for identifier in ids[:3]:
        data.delete_image(project.id, identifier)
    with data.db.connect(write=True) as connection:
        for identifier, filename in zip(
            ids[:3], ["Valve-A.PNG", "Valve-B.png", "其他.png"], strict=True
        ):
            connection.execute("UPDATE images SET filename=? WHERE id=?", (filename, identifier))
    result = recycle.listing(project.id, 1, 1, search="valve")
    assert result["total"] == 2
    assert result["summary"]["images"] == 3
    assert result["summary"]["reclaimable"] == 3
    assert result["summary"]["bytes"] > 0
    assert result["items"][0]["can_purge"]
    assert (
        result["items"][0]["id"]
        != recycle.listing(project.id, 2, 1, search="VALVE")["items"][0]["id"]
    )
    assert recycle.listing(project.id, 1, 48, search="%_")["total"] == 0
    other = projects.create(ProjectInput(name="隔离项目"))
    assert recycle.listing(other.id, 1, 48, search="Valve")["total"] == 0
    batch = data.create_batch(project.id, "正在导入")
    result = recycle.listing(project.id, 1, 48)
    assert result["importing"] and result["summary"]["reclaimable"] == 0
    assert not any(item["can_purge"] for item in result["items"])
    assert recycle.listing(project.id, 1, 48, reclaimable=True)["total"] == 0
    data.cancel(project.id, batch["id"])
    projects.archive(project.id, True)
    result = recycle.listing(project.id, 1, 48)
    assert result["summary"]["reclaimable"] == 0
    assert not any(item["can_purge"] for item in result["items"])
    assert recycle.listing(project.id, 1, 48, reclaimable=True)["total"] == 0


def test_trash_preserves_snapshot_export_and_reimport_identity(dataset):
    projects, project, data, annotations, datasets, _, ids, _ = dataset
    version, _ = create(datasets, project.id)
    original = annotations.get(project.id, ids[0])
    recycle = RecycleBin(data)
    data.delete_image(project.id, ids[0])
    entry = recycle.listing(project.id, 1, 48)["items"][0]
    assert entry["references"][0]["name"] == version["name"]
    assert recycle.purge(project.id, [ids[0]])["skipped"]
    with DatasetExport(datasets).build(project.id, version["id"]) as archive:
        assert archive.read(2) == b"PK"
    options = DatasetOptions(base_version_id=UUID(version["id"]))
    assert any(
        "回收站" in error for error in datasets.preview(project.id, options)["report"]["errors"]
    )
    result = datasets.preview(project.id, options.model_copy(update={"exclude_trashed": True}))
    assert result["report"]["total"] == 9
    assert any("回收站" in warning for warning in result["report"]["warnings"])
    batch = data.create_batch(project.id, "再次导入")
    add_file(data, project.id, batch["id"], data.files.original(ids[0]).read_bytes())
    data.submit(project.id, batch["id"])
    drain(data)
    assert annotations.get(project.id, ids[0]) == original
    assert projects.get(project.id).image_count == 10


def test_purge_failure_is_journalled_retried_and_not_double_counted(services, monkeypatch):
    _, project, data = services
    batch = data.create_batch(project.id, "清理")
    identifier = add_file(data, project.id, batch["id"], png())
    data.submit(project.id, batch["id"])
    drain(data)
    recycle = RecycleBin(data)
    data.delete_image(project.id, identifier)
    size = (
        data.files.original(identifier).stat().st_size
        + data.files.thumbnail(identifier).stat().st_size
    )
    original_unlink = Path.unlink

    def fail(path, *args, **kwargs):
        if path == data.files.thumbnail(identifier):
            raise PermissionError("locked file")
        return original_unlink(path, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", fail)
    result = recycle.purge(project.id, [identifier])["results"][0]
    assert result["state"] == "failed" and 0 < result["released_bytes"] < size
    assert recycle.restore(project.id, [identifier])["skipped"]
    monkeypatch.setattr(Path, "unlink", original_unlink)
    recycle = RecycleBin(data)
    recycle.recover()
    result = recycle.purge(project.id, [identifier])["results"][0]
    assert result["state"] == "completed" and result["released_bytes"] == size
    assert recycle.purge(project.id, [identifier])["results"][0] == result


def test_restore_purge_race_and_project_guards(services):
    projects, project, data = services
    batch = data.create_batch(project.id, "race")
    identifier = add_file(data, project.id, batch["id"], png())
    data.submit(project.id, batch["id"])
    drain(data)
    recycle = RecycleBin(data)
    data.delete_image(project.id, identifier)
    other = projects.create(ProjectInput(name="其他项目"))
    assert recycle.purge(other.id, [identifier])["skipped"]
    assert recycle.restore(other.id, [identifier])["skipped"]
    projects.archive(project.id, True)
    assert recycle.preview(project.id, [identifier])["eligible_ids"] == []
    with pytest.raises(BusinessError):
        recycle.purge(project.id, [identifier])
    projects.archive(project.id, False)
    active = data.create_batch(project.id, "running")
    assert recycle.preview(project.id, [identifier])["eligible_ids"] == []
    with pytest.raises(BusinessError, match="导入任务"):
        recycle.purge(project.id, [identifier])
    data.cancel(project.id, active["id"])
    with ThreadPoolExecutor(2) as pool:
        futures = [
            pool.submit(recycle.restore, project.id, [identifier]),
            pool.submit(recycle.purge, project.id, [identifier]),
        ]
        [future.result() for future in futures]
    with data.db.connect() as connection:
        row = connection.execute(
            "SELECT deleted_at FROM images WHERE id=?", (identifier,)
        ).fetchone()
    assert (row is not None and row[0] is None) == data.files.original(identifier).exists()


def test_history_file_http_remains_accessible_but_edits_are_rejected(dataset):
    projects, project, data, _, datasets, _, ids, _ = dataset
    create(datasets, project.id)
    app = FastAPI()
    app.include_router(routes(projects, data))
    app.include_router(recycle_routes(RecycleBin(data)))
    app.add_exception_handler(
        BusinessError,
        lambda request, error: JSONResponse({"message": error.message}, status_code=error.status),
    )
    with TestClient(app) as client:
        base = f"/api/projects/{project.id}"
        assert client.delete(f"{base}/images/{ids[0]}").status_code == 204
        assert client.get(f"{base}/images/{ids[0]}/original").status_code == 200
        assert client.get(f"{base}/images").json()["total"] == 9
        for body in (
            {"image_ids": []},
            {"image_ids": [ids[0]], "all": True},
            {"image_ids": ["../bad"]},
        ):
            assert client.post(f"{base}/recycle-bin/purge", json=body).status_code == 422
            assert client.post(f"{base}/recycle-bin/purge-preview", json=body).status_code == 422
        preview = client.post(
            f"{base}/recycle-bin/purge-preview", json={"image_ids": [ids[0]]}
        ).json()
        assert preview["retained_count"] == 1 and preview["eligible_ids"] == []
        assert client.get(f"{base}/recycle-bin?status=retained").json()["total"] == 1
        assert client.get(f"{base}/recycle-bin?status=invalid").status_code == 422
        assert client.post(f"{base}/recycle-bin/restore", json={"image_ids": [ids[0]]}).json()[
            "restored_ids"
        ] == [ids[0]]


def test_inventory_bounded_and_rpc_authentication(node):
    node.data_dir.mkdir(parents=True)
    (node.data_dir / "images").mkdir()
    (node.data_dir / "images" / "one").write_bytes(b"123")
    (node.data_dir / "images" / "two").write_bytes(b"4567")
    assert inventory(node.data_dir).total_bytes == 7
    assert not inventory(node.data_dir, limit=1).complete
    with serve("platform", node), connect(node.endpoint) as channel:
        stub = storage_pb2_grpc.StorageStub(channel)
        with pytest.raises(grpc.RpcError) as error:
            stub.Inspect(storage_pb2.StorageRequest(), timeout=2)
        assert error.value.code() == grpc.StatusCode.UNAUTHENTICATED
        reply = stub.Inspect(
            storage_pb2.StorageRequest(), timeout=7, metadata=credentials(node.endpoint)
        )
        assert reply.role == "platform" and reply.complete
        assert node_usage("trainer", node)["state"] == "incompatible"
    assert node_usage("platform", node)["state"] == "unknown"


def test_export_cleanup_rechecks_download_retention_and_counts(portable):
    _, project, data, transfers, _ = portable
    path = exported(portable)
    identifier = path.parent.name
    service = StorageOverview(RecycleBin(data), transfers)
    size = path.stat().st_size
    assert service.records()["projects"][0]["images"] == 3
    past = time.time() - 90000
    os.utime(path, (past, past))
    assert service.records()["transfers"][0]["expired"]
    transfers.download(identifier)
    assert service.clean_exports([identifier])["results"][0]["released_bytes"] == 0
    os.utime(path, (past, past))
    assert service.clean_exports([identifier])["results"][0]["released_bytes"] == size
    assert service.clean_exports([identifier])["results"][0]["released_bytes"] == 0
    assert data.files.original(portable[-1][0]).exists()
