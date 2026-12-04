"""Guard against training scores measured on a different input/filtering path."""

from types import SimpleNamespace

import pytest

pytest.importorskip("ultralytics")
import cv2
import numpy as np
import torch
from ivistek_trainer.detection import DeploymentTrainer, DeploymentValidator
from ultralytics.cfg import get_cfg
from ultralytics.data.augment import LetterBox


def test_training_validation_uses_square_pixels_matching_prediction(tmp_path):
    images = tmp_path / "images"
    labels = tmp_path / "labels"
    images.mkdir()
    labels.mkdir()
    pixels = np.random.default_rng(42).integers(0, 256, (360, 640, 3), dtype=np.uint8)
    cv2.imwrite(str(images / "sample.png"), pixels)
    (labels / "sample.txt").write_text("0 0.5 0.5 0.1 0.1\n")
    model = torch.nn.Module()
    model.stride = torch.tensor([8, 16, 32])
    trainer = SimpleNamespace(
        args=get_cfg(overrides={"imgsz": 320, "rect": True, "task": "detect"}),
        model=model,
        data={"names": {0: "part"}, "nc": 1, "channels": 3},
    )
    dataset = DeploymentTrainer.build_dataset(trainer, str(images), "val", 2)
    actual = dataset[0]["img"].permute(1, 2, 0).numpy()[:, :, ::-1]
    expected = LetterBox((320, 320), auto=False)(image=pixels)
    assert not dataset.rect
    assert actual.shape == (320, 320, 3)
    np.testing.assert_array_equal(actual, expected)
    assert trainer.args.rect  # Per-loader override must not mutate training options.


def test_validation_does_not_invent_second_class_for_same_anchor():
    validator = SimpleNamespace(
        args=SimpleNamespace(
            conf=0.25, iou=0.7, single_cls=False, agnostic_nms=False, max_det=1000
        ),
        end2end=False,
    )
    # Both class scores pass threshold; deployment keeps the winning class only.
    predictions = torch.tensor([[[40.0], [40.0], [20.0], [20.0], [0.9], [0.8], [0.1]]])
    result = DeploymentValidator.postprocess(validator, predictions)[0]
    assert result["cls"].tolist() == [0.0]
    assert result["conf"].tolist() == pytest.approx([0.9])


def test_validation_keeps_distinct_overlapping_class_detections():
    validator = SimpleNamespace(
        args=SimpleNamespace(
            conf=0.25, iou=0.7, single_cls=False, agnostic_nms=False, max_det=1000
        ),
        end2end=False,
    )
    predictions = torch.tensor(
        [
            [
                [40.0, 40.0],
                [40.0, 40.0],
                [20.0, 20.0],
                [20.0, 20.0],
                [0.9, 0.1],
                [0.1, 0.8],
                [0.0, 0.0],
            ]
        ]
    )
    result = DeploymentValidator.postprocess(validator, predictions)[0]
    assert result["cls"].tolist() == [0.0, 1.0]
