from typing import Self
from uuid import UUID

from ivistek_runtime.routing import Attributes, RouteCode
from ivistek_runtime.video import MAX_CAPTURE_FPS, MAX_FRAME_DIMENSION, MIN_FRAME_WIDTH
from pydantic import Field, JsonValue, field_validator, model_validator

from ..projects.models import Input

ACTIVE = ("loading", "waiting", "running")


class PlanRoute(Input):
    id: RouteCode
    name: str = Field(min_length=1, max_length=80)
    inspection_item: RouteCode
    match: Attributes = Field(default_factory=dict)


class PlanInput(PlanRoute):
    project_id: UUID | None = None
    source_id: UUID
    model_id: UUID | None = None
    plugin_id: str = Field(default="object_detection", pattern=r"^[a-z][a-z0-9_]{0,59}$")
    plugin_config: dict[str, JsonValue] = Field(default_factory=dict)
    confidence: float = Field(default=0.25, ge=0.001, le=1, allow_inf_nan=False)
    image_size: int = Field(default=640, ge=64, le=1280, multiple_of=32)
    device: str = Field(default="auto", pattern=r"^(auto|cpu|[0-9])$")

    @field_validator("project_id", "model_id", mode="before")
    @classmethod
    def optional_resource(cls, value: object) -> object:
        return None if value == "" else value


class ApplicationInput(Input):
    request_id: UUID
    revision: int = Field(default=0, ge=0)
    name: str = Field(min_length=1, max_length=80)
    station_id: str = Field(pattern=r"^[a-zA-Z0-9_.-]{1,80}$")
    external_code: str = Field(default="", pattern=r"^[A-Za-z0-9_.-]{0,60}$")
    plans: list[PlanInput] = Field(min_length=1, max_length=32)
    capture_fps: int = Field(default=5, ge=1, le=MAX_CAPTURE_FPS)
    capture_width: int = Field(default=1280, ge=MIN_FRAME_WIDTH, le=MAX_FRAME_DIMENSION)
    duration_seconds: int = Field(default=300, ge=10, le=3600)

    @model_validator(mode="after")
    def unique_routes(self) -> Self:
        if len({plan.id for plan in self.plans}) != len(self.plans):
            raise ValueError("方案编号不能重复")
        for index, plan in enumerate(self.plans):
            for other in self.plans[:index]:
                if plan.inspection_item == other.inspection_item and not any(
                    key in other.match and other.match[key] != value
                    for key, value in plan.match.items()
                ):
                    raise ValueError(f"方案「{plan.name}」与「{other.name}」匹配条件重叠")
        return self


class SelectionInput(Input):
    revision: int = Field(ge=1)
    plan_id: str = Field(default="", pattern=r"^[A-Za-z0-9_.-]{0,60}$")
    inspection_item: str = Field(default="", pattern=r"^[A-Za-z0-9_.-]{0,60}$")
    attributes: Attributes = Field(default_factory=dict)
    product_id: str = Field(default="", max_length=100, pattern=r"^[^\x00-\x1f\x7f]*$")

    @model_validator(mode="after")
    def selection_mode(self) -> Self:
        if self.plan_id and (self.inspection_item or self.attributes):
            raise ValueError("手动指定方案与条件匹配不能同时使用")
        return self


class StartInput(SelectionInput):
    request_id: UUID


class DeleteInput(Input):
    revision: int = Field(ge=1)
