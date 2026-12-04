"""Select checkpoints using the same square input and box filtering as deployment.

Ultralytics' training loader normally forces rectangular validation batches even
when rect=False, and its validator retains multiple classes per anchor. Neither
matches our PT prediction path. Keep augmentation on the training split only.
This module is loaded inside the optional, isolated training engine process.
"""

from copy import copy
from typing import cast

import torch
from ultralytics.data.build import build_yolo_dataset
from ultralytics.data.dataset import YOLODataset
from ultralytics.models.yolo.detect import DetectionTrainer, DetectionValidator
from ultralytics.utils import IterableSimpleNamespace, nms
from ultralytics.utils.torch_utils import unwrap_model


class DeploymentValidator(DetectionValidator):
    def postprocess(self, preds: torch.Tensor) -> list[dict[str, torch.Tensor]]:
        outputs = nms.non_max_suppression(
            preds,
            self.args.conf,
            self.args.iou,
            nc=0,
            multi_label=False,
            agnostic=self.args.single_cls or self.args.agnostic_nms,
            max_det=self.args.max_det,
            end2end=self.end2end,
        )
        return [
            {"bboxes": x[:, :4], "conf": x[:, 4], "cls": x[:, 5], "extra": x[:, 6:]}
            for x in outputs
        ]


class DeploymentTrainer(DetectionTrainer):
    def build_dataset(
        self, img_path: str, mode: str = "train", batch: int | None = None
    ) -> YOLODataset:
        args = cast(IterableSimpleNamespace, copy(self.args))
        if mode == "val":
            args.rect = False
        model = unwrap_model(cast(torch.nn.Module, self.model))
        stride = cast(torch.Tensor, model.stride)
        dataset = build_yolo_dataset(
            args,
            img_path,
            batch if batch is not None else int(args.batch),
            self.data,
            mode=mode,
            rect=False,
            stride=max(int(stride.max()), 32),
        )
        assert isinstance(dataset, YOLODataset)
        return dataset

    def get_validator(self) -> DeploymentValidator:
        return DeploymentValidator(
            self.test_loader,
            save_dir=self.save_dir,
            args=copy(self.args),
            _callbacks=self.callbacks,
        )
