"""Cache reclamation protects immutable results, active work and replayed requests."""

import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4

import grpc
import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from ivistek_contracts.v1 import training_pb2 as pb
from ivistek_contracts.v1.training_pb2_grpc import TrainingStub
from ivistek_platform.modules.projects.models import BusinessError
from ivistek_platform.modules.training.cleanup import (
    CleanSelection,
    TrainingStorage,
    training_storage_routes,
)
from ivistek_runtime.file_cleanup import inspect_files, previous_result, write_record
from ivistek_runtime.rpc import connect
from ivistek_trainer.cleanup import TrainingStorage as RemoteStorage
from ivistek_trainer.storage import ExportSpec, Store
from test_training import dataset as dataset_fixture
from test_training import finish, options
from test_training import services as services_fixture
from test_training import trainer as trainer_fixture
from test_training import training as training_fixture

services = services_fixture
dataset = dataset_fixture
trainer = trainer_fixture
training = training_fixture


def completed(training):
    platform, remote, project, version = training
    task = platform.create(project.id, options(version))
    platform.reconcile(task["id"])
    folder = remote.store.directory(task["id"])
    (folder / "dataset").mkdir()
    (folder / "dataset" / "a.png").write_bytes(b"temporary-image")
    (folder / "dataset" / "b.txt").write_bytes(b"temporary-label")
    (folder / "training.log").write_text("training log", encoding="utf-8")
    finish(remote, task["id"])
    platform.reconcile(task["id"])
    return task, folder


def selection(item):
    return CleanSelection(
        request_id=uuid4(), **{key: item[key] for key in ("source", "kind", "key", "fingerprint")}
    )


def test_cleanup_preserves_models_history_and_regenerates_packages(training):
    platform, remote, project, version = training
    task, folder = completed(training)
    storage = TrainingStorage(platform)
    items = storage.overview(1)["items"]
    assert {item["kind"] for item in items} == {"dataset", "blob", "outputs", "records", "package"}
    assert all(
        not item["cleanable"] for item in items if item["kind"] in {"outputs", "records", "blob"}
    )
    for kind in ("dataset", "package"):
        item = next(item for item in items if item["kind"] == kind)
        request = selection(item)
        result = storage.clean(request)
        assert result["state"] == "completed" and result["released_bytes"] == item["bytes"]
        assert storage.clean(request) == result
    assert not list((folder / "dataset").iterdir())
    assert (folder / "training.log").read_text() == "training log"
    assert (folder / "output" / "weights" / "best.pt").is_file()
    assert platform.model_file(project.id, task["id"]).is_file()
    assert platform.get(project.id, task["id"])["state"] == "succeeded"
    next_task = platform.create(project.id, options(version))
    platform.reconcile(next_task["id"])
    assert platform.get(project.id, next_task["id"])["state"] == "queued"
    assert storage.package_paths(version["id"])[0].is_file()


def test_shared_blob_checks_all_jobs_recent_use_and_weights(training):
    platform, remote, project, version = training
    task, _ = completed(training)
    key = remote.store.get(task["id"]).spec.dataset_sha256
    blob = remote.store.blob(key)
    old = time.time() - 7200
    os.utime(blob, (old, old))
    assert remote.storage.item("blob", key).cleanable
    # HasBlob reserves reused content before the following Submit RPC.
    platform.client.upload(blob, key)
    assert not remote.storage.item("blob", key).cleanable
    os.utime(blob, (old, old))
    second = platform.create(project.id, options(version))
    platform.reconcile(second["id"])
    os.utime(blob, (old, old))
    preview = remote.storage.item("blob", key)
    assert not preview.cleanable and set(preview.job_ids) == {task["id"], second["id"]}
    request = pb.TrainingStorageClean(
        request_id=uuid4().hex, kind="blob", key=key, fingerprint=preview.fingerprint
    )
    assert remote.storage.clean(request, lambda: True).state == "blocked"
    job = remote.store.get(second["id"])
    job.state = "cancelled"
    remote.store.save(job)
    export = remote.store.submit(ExportSpec(id=uuid4().hex, weights_sha256=key, image_size=64))
    export.state = "failed"
    remote.store.save(export)
    assert "模型权重" in remote.storage.item("blob", key).reason
    assert blob.is_file()


def test_blob_cleanup_reuploads_on_next_training(training):
    platform, remote, project, version = training
    task, _ = completed(training)
    sha = remote.store.get(task["id"]).spec.dataset_sha256
    old = time.time() - 7200
    os.utime(remote.store.blob(sha), (old, old))
    storage = TrainingStorage(platform)
    item = next(item for item in storage.overview(1)["items"] if item["kind"] == "blob")
    result = storage.clean(selection(item))
    assert result["state"] == "completed" and not remote.store.blob(sha).exists()
    next_task = platform.create(project.id, options(version))
    platform.reconcile(next_task["id"])
    assert remote.store.blob(sha).is_file()
    assert remote.store.get(next_task["id"]).state == "queued"


def test_preview_changes_partial_failure_and_restart_replay(training, monkeypatch):
    _, remote, _, _ = training
    task, folder = completed(training)
    item = remote.storage.item("dataset", task["id"])
    request = pb.TrainingStorageClean(
        request_id=uuid4().hex, kind="dataset", key=task["id"], fingerprint=item.fingerprint
    )
    (folder / "dataset" / "a.png").write_bytes(b"changed")
    assert remote.storage.clean(request, lambda: True).state == "changed"
    request.fingerprint = remote.storage.item("dataset", task["id"]).fingerprint
    unlink = Path.unlink

    def fail(path, *args, **kwargs):
        if path.name == "b.txt":
            raise PermissionError("file is open")
        return unlink(path, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", fail)
    result = remote.storage.clean(request, lambda: True)
    assert result.state == "partial" and result.released_bytes == len(b"changed")
    monkeypatch.setattr(Path, "unlink", unlink)
    replacement = Store(remote.store.root)
    replacement.prepare()
    cleaner = RemoteStorage(replacement)
    assert cleaner.clean(request, lambda: True) == result
    request.request_id = uuid4().hex
    request.fingerprint = cleaner.item("dataset", task["id"]).fingerprint
    assert cleaner.clean(request, lambda: True).released_bytes == len(b"temporary-label")
    assert (folder / "job.json").exists()


def test_changed_request_and_interrupted_journal_never_redelete(training):
    _, remote, _, _ = training
    task, folder = completed(training)
    item = remote.storage.item("dataset", task["id"])
    request = pb.TrainingStorageClean(
        request_id=uuid4().hex, kind="dataset", key=task["id"], fingerprint=item.fingerprint
    )
    journal = remote.store.root / "storage-cleanups" / f"{request.request_id}.json"
    identity = f"dataset:{task['id']}:{item.fingerprint}"
    write_record(journal, {"identity": identity, "state": "running", "released_bytes": 0})
    assert remote.storage.clean(request, lambda: True).state == "interrupted"
    assert (folder / "dataset" / "a.png").exists()
    with pytest.raises(ValueError):
        previous_result(journal, "different")


def test_cleanup_serializes_with_submit_and_rechecks_active_state(training, monkeypatch):
    _, remote, _, _ = training
    task, _ = completed(training)
    job = remote.store.get(task["id"])
    old = time.time() - 7200
    os.utime(remote.store.blob(job.spec.dataset_sha256), (old, old))
    item = remote.storage.item("blob", job.spec.dataset_sha256)
    request = pb.TrainingStorageClean(
        request_id=uuid4().hex, kind="blob", key=item.key, fingerprint=item.fingerprint
    )
    entered, release = threading.Event(), threading.Event()
    unlink = Path.unlink

    def hold(path, *args, **kwargs):
        if path == remote.store.blob(item.key):
            entered.set()
            assert release.wait(5)
        return unlink(path, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", hold)
    with ThreadPoolExecutor(2) as pool:
        cleanup = pool.submit(remote.storage.clean, request, lambda: True)
        assert entered.wait(5)
        submit = pool.submit(remote.store.submit, job.spec.model_copy(update={"id": uuid4().hex}))
        assert not submit.done()
        release.set()
        assert cleanup.result().state == "completed"
        with pytest.raises(Exception, match="尚未上传"):
            submit.result()


def test_rpc_auth_input_and_upload_exclusion(training):
    platform, remote, _, _ = training
    task, _ = completed(training)
    with connect(remote.node.endpoint) as channel:
        with pytest.raises(grpc.RpcError) as caught:
            TrainingStub(channel).InspectStorage(
                pb.TrainingStorageRequest(job_ids=[task["id"]]), timeout=2
            )
        assert caught.value.code() == grpc.StatusCode.UNAUTHENTICATED
    storage = TrainingStorage(platform)
    item = next(item for item in storage.overview(1)["items"] if item["kind"] == "dataset")
    remote.upload_slot.acquire()
    try:
        with pytest.raises(BusinessError, match="暂不可确认"):
            storage.clean(selection(item))
    finally:
        remote.upload_slot.release()
    with pytest.raises(Exception, match="无效"):
        remote.storage.inspect(["../../outside"])
    with pytest.raises(Exception, match="最多"):
        remote.storage.inspect([task["id"]] * 11)


def test_platform_http_strict_selection_and_inflight_training(training):
    platform, _, project, version = training
    completed(training)
    storage = TrainingStorage(platform)
    item = next(item for item in storage.overview(1)["items"] if item["kind"] == "package")
    app = FastAPI()
    app.include_router(training_storage_routes(platform))

    @app.exception_handler(BusinessError)
    async def handler(request, error):
        return JSONResponse({"message": error.message}, status_code=error.status)

    with TestClient(app) as client:
        assert client.get("/api/storage/training?page=0").status_code == 422
        assert client.get("/api/storage/training?task=not-an-id").status_code == 422
        assert client.get(f"/api/storage/training?task={uuid4().hex}").status_code == 404
        payload = selection(item).model_dump(mode="json")
        assert (
            client.post("/api/storage/training/clean", json=payload | {"path": "C:/"}).status_code
            == 422
        )
        platform.create(project.id, options(version))
        assert client.post("/api/storage/training/clean", json=payload).status_code == 409
        assert storage.package_paths(version["id"])[0].exists()


def test_task_storage_locates_old_task_without_excluding_other_shared_users(training):
    platform, _, project, version = training
    task, _ = completed(training)
    with platform.db.connect(write=True) as connection:
        connection.execute(
            "UPDATE training_tasks SET created_at='2020-01-01' WHERE id=?", (task["id"],)
        )
    for _ in range(11):
        platform.create(project.id, options(version))
    storage = TrainingStorage(platform)
    assert task["id"] not in {item["id"] for item in storage.overview(1)["tasks"]}
    scoped = storage.overview(99, task["id"])
    assert scoped["page"] == 1 and scoped["total"] == 1
    assert [item["id"] for item in scoped["tasks"]] == [task["id"]]
    assert next(item for item in scoped["items"] if item["kind"] == "dataset")["key"] == task["id"]
    package = next(item for item in scoped["items"] if item["kind"] == "package")
    assert not package["cleanable"] and len(package["tasks"]) == 12
    assert "尚未结束" in package["reason"]


def test_task_storage_outage_keeps_platform_snapshot_and_unknown_remote(training, monkeypatch):
    platform, _, _, _ = training
    task, _ = completed(training)

    def unavailable():
        raise OSError("offline")

    monkeypatch.setattr(platform.client, "connection", unavailable)
    scoped = TrainingStorage(platform).overview(1, task["id"])
    assert scoped["trainer_state"] == "unknown"
    assert [item["id"] for item in scoped["tasks"]] == [task["id"]]
    assert {item["source"] for item in scoped["items"]} == {"platform"}


def test_bounded_scans_and_linked_paths_cannot_be_cleaned(training, monkeypatch):
    _, remote, _, _ = training
    task, folder = completed(training)
    assert not inspect_files([folder], limit=1).complete
    is_link = Path.is_symlink
    monkeypatch.setattr(
        Path, "is_symlink", lambda path: path == folder / "dataset" or is_link(path)
    )
    item = remote.storage.item("dataset", task["id"])
    assert not item.complete and not item.cleanable
    assert (folder / "dataset" / "a.png").is_file()


def test_cancelled_cleanup_and_platform_dispatch_lock(training):
    platform, remote, _, _ = training
    task, folder = completed(training)
    preview = remote.storage.item("dataset", task["id"])
    result = remote.storage.clean(
        pb.TrainingStorageClean(
            request_id=uuid4().hex, kind="dataset", key=task["id"], fingerprint=preview.fingerprint
        ),
        lambda: False,
    )
    assert result.state == "partial" and result.released_bytes == 0
    assert (folder / "dataset" / "a.png").is_file()
    storage = TrainingStorage(platform)
    package = next(item for item in storage.overview(1)["items"] if item["kind"] == "package")
    entered, release = threading.Event(), threading.Event()

    def dispatch_lock():
        with platform.storage_lock:
            entered.set()
            assert release.wait(5)

    with ThreadPoolExecutor(1) as pool:
        future = pool.submit(dispatch_lock)
        assert entered.wait(5)
        try:
            with pytest.raises(BusinessError, match="正在准备"):
                storage.clean(selection(package))
        finally:
            release.set()
        future.result()
