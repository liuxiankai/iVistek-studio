"""Real queue, worker spawning and artifact download against a compiled trainer."""

import hashlib
import os
import shutil
from pathlib import Path
from uuid import uuid4

import pytest
from conftest import free_port
from ivistek_contracts.v1 import training_pb2 as pb
from ivistek_platform.modules.datasets.export import DatasetExport
from ivistek_platform.modules.training.client import TrainerClient
from ivistek_runtime.config import Deployment, Endpoint, Node
from ivistek_runtime.installation.releases import write_config
from test_compiled_smoke import executable, running, wait_for
from test_datasets import create
from test_datasets import dataset as dataset_fixture
from test_datasets import services as services_fixture

dataset, services = dataset_fixture, services_fixture


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


@pytest.fixture
def compiled_trainer(tmp_path, monkeypatch):
    binary = executable("trainer")
    value = os.environ.get("IVISTEK_TEST_WEIGHTS")
    if not value:
        pytest.skip("Select real detection weights with IVISTEK_TEST_WEIGHTS")
    weights = Path(value).resolve()
    assert weights.is_file()
    node = Node(
        service_id="compiled-trainer",
        data_dir=tmp_path / "compiled-trainer-data",
        endpoint=Endpoint(address=f"127.0.0.1:{free_port()}"),
    )
    config = tmp_path / "trainer.toml"
    write_config(config, Deployment(nodes={"trainer": node}))
    token = "compiled-test-" + uuid4().hex
    monkeypatch.setenv("IVISTEK_RPC_TOKEN", token)
    with running(binary, config, tmp_path, token) as process:
        client = TrainerClient(node.endpoint)
        try:
            assert wait_for(lambda: client.info(), process)["installed"]
            client.upload(weights, digest(weights))
            yield client, weights, process
        finally:
            client.close()
    assert process.returncode == 0


def completed(client, job_id, process):
    def poll():
        job = client.get(job_id)
        assert job.state not in {"failed", "interrupted", "cancelled"}, job
        return job if job.state == "succeeded" else None

    return wait_for(poll, process, timeout=360)


def test_compiled_training_queue_and_worker(compiled_trainer, dataset, tmp_path):
    import numpy as np
    from ultralytics import YOLO

    client, weights, process = compiled_trainer
    _, project, _, _, datasets, *_ = dataset
    version, _ = create(datasets, project.id)
    package = tmp_path / "dataset.zip"
    with (
        DatasetExport(datasets).build(project.id, version["id"]) as source,
        package.open("wb") as output,
    ):
        shutil.copyfileobj(source, output)
    checksum = digest(package)
    client.upload(package, checksum)
    spec = pb.TrainingSpec(
        id=uuid4().hex,
        dataset_sha256=checksum,
        weights_sha256=digest(weights),
        epochs=1,
        image_size=64,
        batch=2,
        device="auto",
        seed=42,
        workers=2,
        amp=False,
        image_cache="off",
    )
    job = client.submit(spec)
    assert client.submit(spec).id == job.id
    result = completed(client, job.id, process)
    assert result.epoch == 1 and "metrics/mAP50(B)" in result.metrics
    best = tmp_path / "best.pt"
    client.download(result, best)
    assert best.stat().st_size == result.artifact_size and digest(best) == result.artifact_sha256
    prediction = YOLO(best).predict(
        np.zeros((64, 64, 3), dtype=np.uint8), imgsz=64, device="cpu", verbose=False
    )
    assert prediction and prediction[0].orig_shape == (64, 64)


@pytest.mark.parametrize("dynamic", [False, True])
def test_compiled_export_queue_and_worker(compiled_trainer, tmp_path, dynamic):
    import numpy as np
    import onnxruntime as ort

    client, weights, process = compiled_trainer
    before = digest(weights)
    spec = pb.OnnxExportSpec(id=uuid4().hex, weights_sha256=before, image_size=320, dynamic=dynamic)
    job = client.submit_export(spec)
    result = completed(client, job.id, process)
    destination = tmp_path / "model.onnx"
    client.download(result, destination)
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    session = ort.InferenceSession(
        str(destination), sess_options=options, providers=["CPUExecutionProvider"]
    )
    # YOLO26 end-to-end TopK needs at least 300 candidate cells; 64px is below
    # that upstream model constraint even when ONNX input dimensions are dynamic.
    for shape in [(1, 3, 320, 320)] + ([(2, 3, 160, 160)] if dynamic else []):
        output = session.run(
            None, {session.get_inputs()[0].name: np.zeros(shape, dtype=np.float32)}
        )
        assert output and output[0].shape[0] == shape[0]
        assert all(np.isfinite(item).all() for item in output)
    assert digest(weights) == before
