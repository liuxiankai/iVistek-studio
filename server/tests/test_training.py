"""RPC boundaries, durable dispatch, cancellation and verified model registration."""

import hashlib
import os
import subprocess
import sys
import time
import zipfile
from pathlib import Path
from uuid import UUID, uuid4

import grpc
import psutil
import pytest
from ivistek_contracts.v1 import training_pb2 as pb
from ivistek_contracts.v1.training_pb2_grpc import TrainingStub, add_TrainingServicer_to_server
from ivistek_platform.modules.projects.models import BusinessError
from ivistek_platform.modules.training.client import TrainerClient
from ivistek_platform.modules.training.models import TrainingCreate
from ivistek_platform.modules.training.service import TrainingService
from ivistek_runtime.health import serve
from ivistek_runtime.rpc import connect, credentials
from ivistek_trainer.service import Training
from ivistek_trainer.storage import Job, Spec, Store, TrainerError, extract_dataset
from pydantic import ValidationError
from test_datasets import create
from test_datasets import dataset as dataset_fixture
from test_datasets import services as project_fixture

services = project_fixture
dataset = dataset_fixture


@pytest.fixture
def trainer(node):
    service = Training(node)
    service.store.prepare()
    with serve("trainer", node, lambda server: add_TrainingServicer_to_server(service, server)):
        yield service, TrainerClient(node.endpoint)
    service.close()


@pytest.fixture
def training(dataset, trainer, tmp_path):
    _, project, data, _, datasets, _, _, _ = dataset
    version, _ = create(datasets, project.id)
    remote, client = trainer
    platform = TrainingService(data.db, datasets, client, tmp_path / "platform-training")
    (platform.root / "packages").mkdir(parents=True)
    (platform.root / "models").mkdir()
    return platform, remote, project, version


def options(version, **kwargs):
    return TrainingCreate(
        request_id=uuid4(),
        dataset_id=version["id"],
        name="首轮训练",
        epochs=1,
        image_size=64,
        batch=2,
        device="cpu",
        **kwargs,
    )


def finish(remote, job_id, payload=b"test-model-artifact"):
    job = remote.store.get(job_id)
    path = remote.store.directory(job_id) / "output" / "weights" / "best.pt"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)
    job.state = "succeeded"
    job.epoch = 1
    job.metrics = {"metrics/mAP50(B)": 0.8}
    job.artifact_sha256 = hashlib.sha256(payload).hexdigest()
    job.artifact_size = len(payload)
    remote.store.save(job)


def test_dispatch_reconcile_restart_and_verified_model_registry(training):
    platform, remote, project, version = training
    values = options(version)
    task = platform.create(project.id, values)
    assert platform.create(project.id, values)["id"] == task["id"]
    with pytest.raises(BusinessError, match="相同请求"):
        platform.create(project.id, values.model_copy(update={"name": "changed"}))
    with pytest.raises(BusinessError, match="训练记录"):
        platform.datasets.delete(project.id, version["id"])
    platform.reconcile(task["id"])
    assert remote.store.get(task["id"]).state == "queued"
    assert platform.get(project.id, task["id"])["state"] == "queued"
    # Simulate a platform restart and a lost submit response: get reconciles by immutable ID.
    platform.update(task["id"], remote_accepted=0, state="transferring")
    replacement = TrainingService(platform.db, platform.datasets, platform.client, platform.root)
    replacement.reconcile(task["id"])
    assert len(remote.store.jobs) == 1
    finish(remote, task["id"])
    replacement.reconcile(task["id"])
    replacement.reconcile(task["id"])
    assert replacement.models(project.id, 1)["total"] == 1
    assert replacement.get(project.id, task["id"])["state"] == "succeeded"
    assert replacement.model_file(project.id, task["id"]).read_bytes() == b"test-model-artifact"
    with pytest.raises(BusinessError):
        replacement.model_file(uuid4().hex, task["id"])
    model = replacement.model_file(project.id, task["id"])
    model.write_bytes(b"corrupt")
    with pytest.raises(BusinessError, match="校验失败"):
        replacement.model_file(project.id, task["id"])


def test_cancel_before_submission_and_queued_and_after_success(training):
    platform, remote, project, version = training
    task = platform.create(project.id, options(version))
    platform.cancel(project.id, task["id"])
    platform.reconcile(task["id"])
    assert platform.get(project.id, task["id"])["state"] == "cancelled"
    assert not remote.store.jobs
    task = platform.create(project.id, options(version))
    platform.reconcile(task["id"])
    platform.cancel(project.id, task["id"])
    platform.reconcile(task["id"])
    assert remote.store.get(task["id"]).state == "cancelled"
    task = platform.create(project.id, options(version))
    platform.reconcile(task["id"])
    finish(remote, task["id"])
    platform.cancel(project.id, task["id"])
    platform.reconcile(task["id"])
    assert platform.get(project.id, task["id"])["state"] == "succeeded"


def test_missing_acknowledged_remote_record_never_restarts_work(training):
    platform, remote, project, version = training
    task = platform.create(project.id, options(version))
    platform.reconcile(task["id"])
    remote.store.jobs.clear()
    with pytest.raises(BusinessError, match="未自动重新执行"):
        platform.reconcile(task["id"])
    assert not remote.store.jobs


def test_dataset_package_reused_and_corruption_rebuilt(training, monkeypatch):
    platform, remote, project, version = training
    task = platform.create(project.id, options(version, workers=3, amp=True, image_cache="off"))
    platform.reconcile(task["id"])
    first = remote.store.get(task["id"])
    assert (first.spec.workers, first.spec.amp, first.spec.image_cache) == (3, True, "off")
    cached = platform.root / "packages" / f"v2-{version['id']}.zip"
    content = cached.read_bytes()
    build = platform.exporter.build

    def forbidden(*args, **kwargs):
        raise AssertionError("A verified version must not be repackaged")

    monkeypatch.setattr(platform.exporter, "build", forbidden)
    second = platform.create(project.id, options(version))
    platform.reconcile(second["id"])
    assert remote.store.get(second["id"]).spec.dataset_sha256 == first.spec.dataset_sha256
    assert cached.read_bytes() == content
    monkeypatch.setattr(platform.exporter, "build", build)
    cached.write_bytes(b"corrupt")
    cached.with_suffix(".sha256").write_bytes(b"\xff")
    third = platform.create(project.id, options(version))
    platform.reconcile(third["id"])
    assert zipfile.is_zipfile(cached)
    assert (
        hashlib.sha256(cached.read_bytes()).hexdigest()
        == remote.store.get(third["id"]).spec.dataset_sha256
    )


def test_cancel_during_package_build_never_submits_partial_data(training, monkeypatch):
    platform, remote, project, version = training
    task = platform.create(project.id, options(version))
    build = platform.exporter.build

    def cancel_on_start(*args, **kwargs):
        update = kwargs["progress"]

        def progress(done, total):
            update(done, total)
            platform.cancel(project.id, task["id"])

        return build(*args, **(kwargs | {"progress": progress}))

    monkeypatch.setattr(platform.exporter, "build", cancel_on_start)
    platform.reconcile(task["id"])
    assert not remote.store.jobs
    assert not list((platform.root / "packages").glob("*.part"))
    platform.reconcile(task["id"])
    assert platform.get(project.id, task["id"])["state"] == "cancelled"


def test_cache_budget_accounts_for_loader_copies(tmp_path):
    from ivistek_trainer.worker import cache_policy

    (tmp_path / "images").mkdir()
    for index in range(10):
        (tmp_path / "images" / f"{index}.jpg").touch()
    assert cache_policy(tmp_path, 640, 0, 256 * 1024**2)
    assert not cache_policy(tmp_path, 640, 8, 256 * 1024**2)
    assert not cache_policy(tmp_path, 640, 0, 0)


@pytest.mark.parametrize("close_pipe", [False, True])
def test_training_shutdown_reaps_loader_descendants(close_pipe):
    from ivistek_trainer.processes import stop_process_tree

    code = (
        "import subprocess,sys,threading,time; "
        "from ivistek_trainer.worker import parent_guard; "
        "threading.Thread(target=parent_guard,daemon=True).start(); "
        "p=subprocess.Popen([sys.executable,'-c','import time; time.sleep(60)']); "
        "print(p.pid,flush=True); time.sleep(60)"
    )
    process = subprocess.Popen(
        [sys.executable, "-u", "-c", code], stdin=subprocess.PIPE, stdout=subprocess.PIPE
    )
    try:
        child = psutil.Process(int(process.stdout.readline()))
        if close_pipe:
            process.stdin.close()
        else:
            stop_process_tree(process.pid)
        process.wait(timeout=8)
        child.wait(timeout=5)
        assert not child.is_running()
    finally:
        if process.poll() is None:
            stop_process_tree(process.pid)
            process.wait(timeout=8)
        process.stdin.close()
        process.stdout.close()


def test_extract_rejects_two_formats_for_one_image(tmp_path):
    source = tmp_path / "duplicate.zip"
    with zipfile.ZipFile(source, "w") as archive:
        archive.writestr(f"images/train/{'a' * 32}.jpg", b"jpeg")
        archive.writestr(f"images/train/{'a' * 32}.png", b"png")
    with pytest.raises(TrainerError, match="重复图片"):
        extract_dataset(source, tmp_path / "output")


def test_model_initialization_and_class_mapping_guard(training):
    platform, remote, project, version = training
    task = platform.create(project.id, options(version))
    platform.reconcile(task["id"])
    finish(remote, task["id"])
    platform.reconcile(task["id"])
    values = options(version, preset="", base_model_id=task["id"])
    next_task = platform.create(project.id, values)
    platform.reconcile(next_task["id"])
    assert (
        remote.store.get(next_task["id"]).spec.weights_sha256
        == hashlib.sha256(b"test-model-artifact").hexdigest()
    )
    with pytest.raises(BusinessError, match="不属于当前项目"):
        platform.create(
            project.id, values.model_copy(update={"request_id": uuid4(), "base_model_id": uuid4()})
        )
    with platform.db.connect(write=True) as connection:
        connection.execute("UPDATE projects SET archived=1 WHERE id=?", (project.id,))
    with pytest.raises(BusinessError, match="归档"):
        platform.create(project.id, options(version))
    platform.cancel(project.id, next_task["id"])
    platform.reconcile(next_task["id"])
    assert platform.get(project.id, next_task["id"])["state"] == "cancelled"


def test_rpc_auth_digest_incomplete_transfer_and_idempotency(trainer, node, tmp_path):
    remote, client = trainer
    data = b"arbitrary-resource"
    sha = hashlib.sha256(data).hexdigest()
    path = tmp_path / "resource"
    path.write_bytes(data)
    with connect(node.endpoint) as channel:
        stub = TrainingStub(channel)
        with pytest.raises(grpc.RpcError) as error:
            stub.Info(pb.TrainingEmpty(), timeout=2)
        assert error.value.code() == grpc.StatusCode.UNAUTHENTICATED
        for chunks in [
            [pb.BlobChunk(sha256="../../bad", size=10)],
            [pb.BlobChunk(sha256=sha, size=len(data)), pb.BlobChunk(data=b"partial")],
            [pb.BlobChunk(sha256="a" * 64, size=len(data)), pb.BlobChunk(data=data)],
        ]:
            with pytest.raises(grpc.RpcError):
                stub.Upload(iter(chunks), timeout=2, metadata=credentials(node.endpoint))
        assert list((remote.store.root / "blobs").iterdir()) == []
        client.upload(path, sha)
        client.upload(path, sha)
        assert remote.store.blob(sha).read_bytes() == data
        spec = pb.TrainingSpec(
            id=uuid4().hex,
            dataset_sha256=sha,
            preset="yolo26n.pt",
            epochs=1,
            image_size=64,
            batch=1,
            device="cpu",
            seed=42,
        )
        assert client.submit(spec).id == client.submit(spec).id
        spec.epochs = 2
        with pytest.raises(grpc.RpcError):
            client.submit(spec)


def test_restart_preserves_queued_marks_running_interrupted(tmp_path):
    store = Store(tmp_path)
    store.prepare()
    for state in ["queued", "running", "cancelling", "succeeded"]:
        spec = Spec(
            id=uuid4().hex,
            dataset_sha256="a" * 64,
            epochs=1,
            image_size=64,
            batch=1,
            device="cpu",
            seed=1,
        )
        store.save(Job(spec=spec, state=state))
    replacement = Store(tmp_path)
    replacement.prepare()
    assert sorted(job.state for job in replacement.jobs.values()) == [
        "interrupted",
        "interrupted",
        "queued",
        "succeeded",
    ]


def test_parent_pipe_closure_reaps_worker_without_blocking_native_imports():
    code = "from ivistek_trainer.worker import parent_guard; import threading,time; threading.Thread(target=parent_guard,daemon=True).start(); import ssl; print('ready',flush=True); time.sleep(30)"
    process = subprocess.Popen(
        [sys.executable, "-u", "-c", code],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
    )
    try:
        assert process.stdout.readline().strip() == b"ready"
        process.stdin.close()
        process.wait(timeout=5)
        assert process.returncode == 75
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=5)
        process.stdout.close()
        process.stderr.close()
        if not process.stdin.closed:
            process.stdin.close()


@pytest.mark.parametrize(
    "filename", ["../escaped", "images/train/../../escaped", "C:/bad", "images\\train\\file.png"]
)
def test_archive_rejects_unsafe_paths(tmp_path, filename):
    source = tmp_path / "unsafe.zip"
    with zipfile.ZipFile(source, "w") as zipped:
        zipped.writestr(filename, b"bad")
    with pytest.raises(TrainerError):
        extract_dataset(source, tmp_path / "extracted")
    assert not (tmp_path / "escaped").exists()


@pytest.mark.parametrize(
    "changes",
    [
        {"image_size": 65},
        {"batch": 0},
        {"epochs": 0},
        {"device": "0,1"},
        {"preset": "../../bad.pt"},
        {"preset": ""},
        {"unknown": True},
    ],
)
def test_invalid_parameters(changes):
    values = {"request_id": uuid4(), "dataset_id": uuid4(), "name": "task"} | changes
    with pytest.raises(ValidationError):
        TrainingCreate(**values)


def test_failed_download_does_not_publish_model(training, monkeypatch):
    platform, remote, project, version = training
    task = platform.create(project.id, options(version))
    platform.reconcile(task["id"])
    finish(remote, task["id"])
    original = platform.client.download

    def broken(*args):
        raise OSError("disk full")

    monkeypatch.setattr(platform.client, "download", broken)
    with pytest.raises(OSError):
        platform.reconcile(task["id"])
    assert platform.get(project.id, task["id"])["state"] == "collecting"
    assert platform.models(project.id, 1)["total"] == 0
    monkeypatch.setattr(platform.client, "download", original)
    platform.reconcile(task["id"])
    assert platform.models(project.id, 1)["total"] == 1


@pytest.mark.skipif(
    os.environ.get("IVISTEK_REAL_TRAINING") != "1",
    reason="Opt-in real Ultralytics training requires engine and pretrained weight access",
)
def test_real_training_roundtrip(training):
    platform, remote, project, version = training
    values = options(version).model_copy(update={"device": "auto", "epochs": 2})
    if weights := os.environ.get("IVISTEK_TEST_WEIGHTS"):
        # A locally generated test checkpoint exercises the existing-model path without a download.
        seed = platform.create(project.id, options(version))
        platform.reconcile(seed["id"])
        finish(remote, seed["id"], Path(weights).read_bytes())
        platform.reconcile(seed["id"])
        values = values.model_copy(update={"preset": "", "base_model_id": UUID(seed["id"])})
    remote.start()
    try:
        task = platform.create(project.id, values)
        platform.reconcile(task["id"])
        deadline = time.monotonic() + 240
        while time.monotonic() < deadline:
            platform.reconcile(task["id"])
            result = platform.get(project.id, task["id"])
            if result["state"] in {"succeeded", "failed", "interrupted"}:
                break
            time.sleep(1)
        assert result["state"] == "succeeded", result
        assert platform.model_file(project.id, task["id"]).stat().st_size > 10000
        assert "metrics/mAP50(B)" in result["metrics"]
        assert [item["epoch"] for item in result["evidence"]["history"]] == [1, 2]
        assert result["evidence"]["best_epoch"] in {1, 2}
        assert result["evidence"]["final_evaluated"]
        assert result["evidence"]["runtime"]["device"]
        assert "train/box_loss" in result["evidence"]["history"][0]["metrics"]
    finally:
        remote.close()
