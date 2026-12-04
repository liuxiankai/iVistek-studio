from typing import Literal
from uuid import UUID

from pydantic import Field, model_validator

from ..annotations.service import Box
from ..projects.models import Input

Split = Literal["train", "val", "test"]


class DatasetOptions(Input):
    base_version_id: UUID | None = None
    exclude_trashed: bool = False
    batch_ids: list[UUID] = Field(default_factory=list, max_length=100)
    train_percent: int = Field(default=80, ge=1, le=99)
    val_percent: int = Field(default=20, ge=1, le=99)
    test_percent: int = Field(default=0, ge=0, le=98)
    seed: int = Field(default=42, ge=0, le=2147483647)

    @model_validator(mode="after")
    def ratios(self) -> "DatasetOptions":
        if self.train_percent + self.val_percent + self.test_percent != 100:
            raise ValueError("数据划分比例之和必须为 100")
        if len(set(self.batch_ids)) != len(self.batch_ids):
            raise ValueError("导入批次不能重复")
        return self


class DatasetCreate(DatasetOptions):
    source_validation_id: UUID | None = None
    name: str = Field(min_length=1, max_length=80)
    description: str = Field(default="", max_length=1000)
    fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    request_id: UUID


class DatasetDelete(Input):
    fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")


class SnapshotImage(Input):
    id: str
    filename: str
    sha256: str
    size_bytes: int
    width: int
    height: int
    media_type: str
    batch_id: str
    source_video: str | None
    timestamp_seconds: float | None
    state: Literal["completed", "empty"]
    revision: int
    objects: list[Box]


class SnapshotCategory(Input):
    id: str
    name: str
    description: str
    color: str
    class_index: int
