"""All RPC consumers must use the same fixed-square deployment contract."""

import sys
from types import ModuleType, SimpleNamespace

import pytest
from ivistek_contracts.v1 import inference_pb2 as pb
from ivistek_inference import engine, images


@pytest.mark.parametrize("size", [640, 960])
def test_worker_enforces_square_and_returns_camera_coordinates(monkeypatch, size):
    pixels = SimpleNamespace(shape=(1440, 2560, 3))
    requests = []
    boxes = SimpleNamespace(
        xyxyn=SimpleNamespace(tolist=lambda: [[0.1, 0.2, 0.4, 0.6]]),
        conf=SimpleNamespace(tolist=lambda: [0.9]),
        cls=SimpleNamespace(tolist=lambda: [0]),
    )

    class Boxes:
        def cpu(self):
            return self

        def __len__(self):
            return 1

        def __getattr__(self, name):
            return getattr(boxes, name)

    class Model:
        task = "detect"
        predictor = SimpleNamespace(
            device=SimpleNamespace(type="cpu"), model=SimpleNamespace(fp16=False)
        )

        def __init__(self, *args, **kwargs):
            pass

        def predict(self, source, **kwargs):
            assert source is pixels
            requests.append(kwargs)
            return [SimpleNamespace(names={0: "part"}, boxes=Boxes(), speed={"inference": 1.0})]

    spec = pb.PredictSpec(image_size=size, confidence=0.25, device="cpu")

    class Pipe:
        def __init__(self):
            self.done = False
            self.outputs = []

        def poll(self, timeout):
            return not self.done

        def recv(self):
            self.done = True
            return "model.pt", b"pixels", spec.SerializeToString()

        def send(self, value):
            self.outputs.append(value)

        def close(self):
            pass

    fake = ModuleType("ultralytics")
    fake.__version__ = "test-ultralytics"
    fake.YOLO = Model
    results = ModuleType("ultralytics.engine.results")
    results.Results = object
    monkeypatch.setitem(sys.modules, "ultralytics", fake)
    monkeypatch.setitem(sys.modules, "ultralytics.engine.results", results)
    monkeypatch.setitem(
        sys.modules,
        "torch",
        SimpleNamespace(
            __version__="test-torch",
            version=SimpleNamespace(cuda=None),
            cuda=SimpleNamespace(is_available=lambda: False),
        ),
    )
    monkeypatch.setattr(images, "decode_image", lambda _: pixels)
    monkeypatch.setattr(engine.mp, "parent_process", lambda: None)
    pipe = Pipe()
    engine.worker(pipe)
    ok, content = pipe.outputs[0]
    assert ok, content
    assert requests[0]["rect"] is False
    assert requests[0]["imgsz"] == size
    assert requests[0]["half"] is False
    prediction = pb.Prediction.FromString(content)
    assert prediction.runtime["ultralytics"] == "test-ultralytics"
    assert prediction.runtime["precision"] == "fp32"
    assert (prediction.width, prediction.height) == (2560, 1440)
    assert prediction.detections[0].x == pytest.approx(0.1)
    assert prediction.detections[0].height == pytest.approx(0.4)
