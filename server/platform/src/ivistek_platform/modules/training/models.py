from typing import Literal, Self
from uuid import UUID

from pydantic import Field, model_validator

from ..projects.models import Input

TERMINAL = {"succeeded", "failed", "cancelled", "interrupted"}


class TrainingCreate(Input):
    request_id: UUID
    dataset_id: UUID
    name: str = Field(min_length=1, max_length=80)
    base_model_id: UUID | None = None
    # Retain recorded YOLO11 tasks so restart/retry never changes their architecture.
    preset: Literal[
        "", "yolo26n.pt", "yolo26s.pt", "yolo26m.pt", "yolo11n.pt", "yolo11s.pt", "yolo11m.pt"
    ] = "yolo26n.pt"
    epochs: int = Field(default=100, ge=1, le=1000)
    image_size: int = Field(default=640, ge=64, le=1280, multiple_of=32)
    batch: int = Field(default=8, ge=1, le=64)
    device: str = Field(default="auto", pattern=r"^(auto|cpu|[0-9])$")
    seed: int = Field(default=42, ge=0, le=2147483647)
    workers: int = Field(default=2, ge=0, le=8)
    amp: bool = True
    image_cache: Literal["auto", "off"] = "auto"

    @model_validator(mode="after")
    def initialization(self) -> Self:
        if bool(self.base_model_id) == bool(self.preset):
            raise ValueError("选择一个模型初始化来源")
        return self
