"""Versioned portable project data, independent of database row identities."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import Field, model_validator

from ..annotations.service import AnnotationInput
from ..data.video import VideoOptions
from .models import CategoryInput, Input, ProjectInput

MAX_PACKAGE_BYTES = 8 * 1024**3
MAX_MANIFEST_BYTES = 64 * 1024**2
MAX_IMAGES = 20_000


class TransferInput(Input):
    request_id: UUID
    direction: Literal["import", "export"]
    project_id: UUID | None = None
    name: str = Field(default="", max_length=80)

    @model_validator(mode="after")
    def consistent(self) -> "TransferInput":
        if (self.direction == "export") != (self.project_id is not None):
            raise ValueError("导出需指定项目，导入仅创建新项目")
        if self.direction == "import" and not self.name:
            raise ValueError("请填写导入后的项目名称")
        return self


class PortableCategory(CategoryInput):
    id: UUID


class PortableVideo(VideoOptions):
    filename: str = Field(min_length=1, max_length=240)
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    size_bytes: int = Field(ge=0)
    duration_seconds: float | None = Field(default=None, ge=0, allow_inf_nan=False)


class PortableBatch(Input):
    id: UUID
    name: str = Field(min_length=1, max_length=100)
    created_at: datetime
    video: PortableVideo | None = None


class PortableImage(Input):
    id: UUID
    batch_id: UUID
    filename: str = Field(min_length=1, max_length=240)
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    size_bytes: int = Field(gt=0, le=25 * 1024**2)
    width: int = Field(gt=0, le=40_000_000)
    height: int = Field(gt=0, le=40_000_000)
    created_at: datetime
    timestamp_seconds: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    annotation: AnnotationInput


class ProjectPackage(Input):
    format: Literal["ivistek-project"] = "ivistek-project"
    version: Literal[1] = 1
    project: ProjectInput
    categories: list[PortableCategory] = Field(max_length=2000)
    batches: list[PortableBatch] = Field(max_length=MAX_IMAGES)
    images: list[PortableImage] = Field(max_length=MAX_IMAGES)

    @model_validator(mode="after")
    def references(self) -> "ProjectPackage":
        for entries in (self.categories, self.batches, self.images):
            if len({entry.id for entry in entries}) != len(entries):
                raise ValueError("文件包包含重复编号")
        if len({c.name.casefold() for c in self.categories}) != len(self.categories):
            raise ValueError("文件包包含重复类别标识")
        if len({i.sha256 for i in self.images}) != len(self.images):
            raise ValueError("文件包包含重复图片")
        if sum(i.size_bytes for i in self.images) > MAX_PACKAGE_BYTES:
            raise ValueError("项目原图总大小超过 8 GB")
        categories, batches = {c.id for c in self.categories}, {b.id for b in self.batches}
        for image in self.images:
            if image.batch_id not in batches:
                raise ValueError("图片引用了不存在的导入分组")
            if any(box.category_id not in categories for box in image.annotation.objects):
                raise ValueError("标注引用了不存在的类别")
        return self
