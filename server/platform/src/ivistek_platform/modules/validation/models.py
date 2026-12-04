from typing import Literal
from uuid import UUID

from pydantic import Field, model_validator

from ..projects.models import Input

TERMINAL = {"succeeded", "failed", "cancelled"}
ResultFilter = Literal["all", "problems", "false_positive", "false_negative"]


class ValidationCreate(Input):
    request_id: UUID
    name: str = Field(min_length=1, max_length=80)
    model_id: UUID
    dataset_id: UUID
    comparison_base_id: UUID | None = None
    threshold_source_id: UUID | None = None
    split: Literal["val", "test"] = "val"
    confidence: float = Field(default=0.25, ge=0.001, le=1, allow_inf_nan=False)
    match_iou: float = Field(default=0.5, gt=0, le=1, allow_inf_nan=False)
    image_size: int = Field(default=640, ge=64, le=1280)
    device: str = Field(default="auto", pattern=r"^(auto|cpu|[0-9])$")

    @model_validator(mode="after")
    def size_multiple(self) -> "ValidationCreate":
        if self.threshold_source_id and self.comparison_base_id:
            raise ValueError("阈值分析与同条件模型对比不能同时指定")
        if self.image_size % 32:
            raise ValueError("输入尺寸必须是 32 的倍数")
        return self


class ResultBox(Input):
    id: str
    category_id: str
    x: float = Field(ge=0, le=1, allow_inf_nan=False)
    y: float = Field(ge=0, le=1, allow_inf_nan=False)
    width: float = Field(gt=0, le=1, allow_inf_nan=False)
    height: float = Field(gt=0, le=1, allow_inf_nan=False)
    confidence: float | None = Field(default=None, ge=0, le=1, allow_inf_nan=False)
    status: Literal["tp", "fp", "fn"] = "fn"

    @model_validator(mode="after")
    def bounds(self) -> "ResultBox":
        if self.x + self.width > 1.000000001 or self.y + self.height > 1.000000001:
            raise ValueError("推理返回的框超出图片范围")
        return self
