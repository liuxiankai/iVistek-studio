"""History must survive lost polls, final validation, restarts and RPC retries."""

import json
from uuid import uuid4

import pytest
from ivistek_contracts.v1 import training_pb2 as pb
from ivistek_platform.modules.projects.models import BusinessError
from ivistek_platform.modules.training.history import evidence
from ivistek_trainer.history import Epoch, Progress, Recorder
from ivistek_trainer.storage import Store
from pydantic import ValidationError
from test_training import dataset as dataset_fixture
from test_training import options
from test_training import services as services_fixture
from test_training import trainer as trainer_fixture
from test_training import training as training_fixture

dataset, services, trainer, training = (
    dataset_fixture,
    services_fixture,
    trainer_fixture,
    training_fixture,
)


def test_final_validation_never_replaces_last_epoch_and_lost_polls_recover(training):
    platform, remote, project, version = training
    task = platform.create(project.id, options(version).model_copy(update={"epochs": 3}))
    platform.reconcile(task["id"])
    recorder = Recorder(remote.store.directory(task["id"]) / "progress.json")
    recorder.runtime({"device": "cpu", "ultralytics": "test"})
    for epoch, score in [(1, 0.5), (2, 0.8), (3, 0.6)]:
        recorder.epoch(
            Epoch(epoch=epoch, metrics={"metrics/mAP50(B)": score}, elapsed_seconds=epoch * 2),
            best=epoch < 3,
        )
    recorder.epoch(Epoch(epoch=3, metrics={"metrics/mAP50(B)": 0.8}, elapsed_seconds=7), best=True)
    recorder.finish({"metrics/mAP50(B)": 0.81})
    remote.update_progress(task["id"])
    platform.reconcile(task["id"])
    result = platform.get(project.id, task["id"])
    assert result["evidence"]["history"][-1]["metrics"]["metrics/mAP50(B)"] == 0.6
    assert result["metrics"]["metrics/mAP50(B)"] == 0.81
    assert result["evidence"]["best_epoch"] == 2
    assert result["evidence"]["final_evaluated"]
    platform.reconcile(task["id"])
    assert platform.get(project.id, task["id"])["evidence"] == result["evidence"]
    assert "evidence" not in platform.list(project.id, 1)["items"][0]
    with pytest.raises(BusinessError):
        platform.get(uuid4().hex, task["id"])


def test_restart_recovers_epoch_written_after_last_parent_poll(training):
    platform, remote, project, version = training
    task = platform.create(project.id, options(version))
    platform.reconcile(task["id"])
    job = remote.store.get(task["id"])
    job.state = "running"
    remote.store.save(job)
    Recorder(remote.store.directory(task["id"]) / "progress.json").epoch(
        Epoch(epoch=1, metrics={"train/box_loss": 2}, elapsed_seconds=3), best=True
    )
    restarted = Store(remote.store.root)
    restarted.prepare()
    restored = restarted.get(task["id"])
    assert restored.state == "interrupted"
    assert restored.progress.best_epoch == 1
    assert restored.epoch == 1


def test_history_rejects_duplicate_nonfinite_and_oversized_values():
    epoch = {"epoch": 1, "metrics": {}, "elapsed_seconds": 1}
    with pytest.raises(ValidationError):
        Progress(epoch=1, history=[epoch, epoch])
    with pytest.raises(ValidationError):
        Epoch(epoch=1, metrics={"loss": float("nan")}, elapsed_seconds=1)
    with pytest.raises(ValueError):
        evidence(pb.TrainingJob(epoch=1, history=[pb.TrainingEpoch(epoch=2)]))
    with pytest.raises(ValueError):
        evidence(
            pb.TrainingJob(
                epoch=1, history=[pb.TrainingEpoch(epoch=1, metrics={"loss": float("inf")})]
            )
        )
    # Maximum contract payload remains below the transport's 2 MiB bound.
    payload = pb.TrainingJob(
        epoch=1000,
        log_tail="a" * 32000,
        history=[
            pb.TrainingEpoch(epoch=e, metrics={f"{k:064d}": 1 for k in range(24)})
            for e in range(1, 1001)
        ],
        runtime={f"{k:064d}": "x" * 300 for k in range(32)},
    )
    assert payload.ByteSize() < 2 * 1024**2
    assert len(evidence(payload)["history"]) == 1000


def test_failed_atomic_write_retains_durable_history(tmp_path, monkeypatch):
    path = tmp_path / "progress.json"
    recorder = Recorder(path)
    recorder.epoch(Epoch(epoch=1, metrics={}, elapsed_seconds=1), best=True)
    before = json.loads(path.read_text())

    def broken(*args):
        raise OSError("disk full")

    monkeypatch.setattr("ivistek_trainer.history.atomic_json", broken)
    with pytest.raises(OSError):
        recorder.epoch(Epoch(epoch=2, metrics={}, elapsed_seconds=2), best=True)
    assert json.loads(path.read_text()) == before
