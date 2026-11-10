"""Explicit installation slots and ordered checks, scoped to one camera and model."""

from typing import Literal, Self

from ivistek_plugin_sdk import Category
from pydantic import BaseModel, ConfigDict, Field, model_validator

Box = tuple[float, float, float, float]


def intersection(a: Box, b: Box) -> float:
    return max(0, min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0])) * max(
        0, min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1])
    )


def iou(a: Box, b: Box) -> float:
    common = intersection(a, b)
    return common / (a[2] * a[3] + b[2] * b[3] - common)


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, str_strip_whitespace=True)


class Part(Strict):
    id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,60}$")
    name: str = Field(min_length=1, max_length=60)
    category_id: str = Field(min_length=1, max_length=80)
    box: Box
    empty_category_id: str | None = Field(default=None, max_length=80)

    @model_validator(mode="after")
    def valid_box(self) -> Self:
        x, y, width, height = self.box
        if not (
            0 <= x < 1
            and 0 <= y < 1
            and 0 < width <= 1
            and 0 < height <= 1
            and x + width <= 1.000000001
            and y + height <= 1.000000001
        ):
            raise ValueError("安装位置须为图像范围内的有效矩形")
        return self


class Step(Strict):
    id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,60}$")
    name: str = Field(min_length=1, max_length=60)
    required: list[str] = Field(min_length=1, max_length=32)
    forbidden: list[str] = Field(default_factory=list, max_length=64)
    timeout_seconds: int = Field(default=30, ge=5, le=600, strict=True)


class Cover(Strict):
    covering: str = Field(min_length=1, max_length=60)
    covered: str = Field(min_length=1, max_length=60)


class Configuration(Strict):
    mode: Literal["until_decision", "continuous"] = "until_decision"
    parts: list[Part] = Field(min_length=1, max_length=32)
    steps: list[Step] = Field(min_length=1, max_length=20)
    covers: list[Cover] = Field(default_factory=list, max_length=64)
    confirm_frames: int = Field(default=3, ge=2, le=30, strict=True)
    max_gap_seconds: float = Field(default=2, ge=0.2, le=10)
    confidence: float = Field(default=0.7, ge=0.1, le=1)
    position_iou: float = Field(default=0.5, ge=0.3, le=0.95)
    cover_fraction: float = Field(default=0.6, ge=0.3, le=1)

    def validate_categories(self, categories: tuple[Category, ...]) -> None:
        ids = {category.id for category in categories}
        parts = {part.id: part for part in self.parts}
        if len(parts) != len(self.parts) or len({step.id for step in self.steps}) != len(
            self.steps
        ):
            raise ValueError("零件编号和步骤编号不能重复")
        order: dict[str, int] = {}
        for index, step in enumerate(self.steps):
            if len(set(step.required)) != len(step.required) or len(set(step.forbidden)) != len(
                step.forbidden
            ):
                raise ValueError("同一步骤不能重复选择零件或禁止类别")
            for identifier in step.required:
                if identifier not in parts or identifier in order:
                    raise ValueError("每个零件位置应且只能分配到一个安装步骤")
                order[identifier] = index
            cumulative = {parts[identifier].category_id for identifier in order}
            if set(step.forbidden) - ids or set(step.forbidden) & cumulative:
                raise ValueError("禁止类别须属于模型，且不能与当前及已完成步骤的必装类别冲突")
        if set(order) != set(parts):
            raise ValueError("还有零件未分配安装步骤")
        if sum(step.timeout_seconds for step in self.steps) > 3600:
            raise ValueError("步骤时限合计不能超过 3600 秒")
        installed = {part.category_id for part in self.parts}
        for part in self.parts:
            if part.category_id not in ids or (
                part.empty_category_id and part.empty_category_id not in ids
            ):
                raise ValueError("零件与空位类别须来自所选模型的训练类别")
            if part.empty_category_id in installed:
                raise ValueError("空位类别不能同时作为必装零件类别")
        for index, part in enumerate(self.parts):
            for other in self.parts[index + 1 :]:
                if part.category_id == other.category_id and intersection(part.box, other.box) > 0:
                    raise ValueError("同类别的多个安装位置不能重叠，请分别标定")
        relationships = set()
        for relation in self.covers:
            edge = (relation.covering, relation.covered)
            if edge in relationships or any(identifier not in parts for identifier in edge):
                raise ValueError("覆盖关系重复或引用了不存在的零件")
            relationships.add(edge)
            if order[relation.covering] <= order[relation.covered]:
                raise ValueError("覆盖件必须在被覆盖零件之后的步骤安装，不能自覆盖或形成循环")
