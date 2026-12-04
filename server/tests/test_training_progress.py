"""A transient Windows file lock must not abort a long-running GPU job."""

import json
from pathlib import Path
from uuid import uuid4

import pytest
from ivistek_trainer.service import Training
from ivistek_trainer.storage import Job, Spec, atomic_json


def sharing_error():
    error = PermissionError("file temporarily shared")
    error.winerror = 32
    return error


def test_atomic_progress_retries_sharing_violation_without_truncating_old_file(
    tmp_path, monkeypatch
):
    path = tmp_path / "progress.json"
    atomic_json(path, {"epoch": 1})
    replace = Path.replace
    attempts = []

    def locked_once(source, destination):
        attempts.append(source)
        if len(attempts) == 1:
            assert json.loads(path.read_text()) == {"epoch": 1}
            raise sharing_error()
        return replace(source, destination)

    monkeypatch.setattr(Path, "replace", locked_once)
    monkeypatch.setattr("ivistek_trainer.storage_io.time.sleep", lambda _: None)
    atomic_json(path, {"epoch": 2})
    assert len(attempts) == 2
    assert json.loads(path.read_text()) == {"epoch": 2}
    assert list(tmp_path.iterdir()) == [path]


def test_persistent_lock_is_bounded_and_preserves_old_document(tmp_path, monkeypatch):
    path = tmp_path / "job.json"
    atomic_json(path, {"state": "running"})
    attempts = []

    def locked(source, destination):
        attempts.append(source)
        raise sharing_error()

    monkeypatch.setattr(Path, "replace", locked)
    monkeypatch.setattr("ivistek_trainer.storage_io.time.sleep", lambda _: None)
    with pytest.raises(PermissionError):
        atomic_json(path, {"state": "succeeded"})
    assert len(attempts) == 11
    assert json.loads(path.read_text()) == {"state": "running"}
    assert list(tmp_path.iterdir()) == [path]


def test_progress_read_lock_retains_last_state_and_recovers_on_next_poll(node, monkeypatch):
    training = Training(node)
    training.store.prepare()
    job = Job(
        spec=Spec(
            id=uuid4().hex,
            dataset_sha256="a" * 64,
            epochs=100,
            image_size=640,
            batch=8,
            device="cpu",
            seed=42,
        ),
        state="running",
        epoch=3,
    )
    training.store.save(job)
    path = training.store.directory(job.spec.id) / "progress.json"
    atomic_json(path, {"epoch": 4, "metrics": {"metrics/recall(B)": 0.9}})
    read = Path.read_text
    attempts = 0

    def locked_once(source, *args, **kwargs):
        nonlocal attempts
        if source == path:
            attempts += 1
            if attempts == 1:
                raise sharing_error()
        return read(source, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", locked_once)
    training.update_progress(job.spec.id)
    assert training.store.get(job.spec.id).epoch == 3
    assert training.store.get(job.spec.id).state == "running"
    training.update_progress(job.spec.id)
    assert training.store.get(job.spec.id).epoch == 4
    assert training.store.get(job.spec.id).metrics == {"metrics/recall(B)": 0.9}

    def unchanged_should_not_write(_):
        raise AssertionError("Polling unchanged progress must not rewrite durable job state")

    monkeypatch.setattr(training.store, "save", unchanged_should_not_write)
    training.update_progress(job.spec.id)
