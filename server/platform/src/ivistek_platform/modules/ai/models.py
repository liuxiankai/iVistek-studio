"""Provider-independent contracts. Geometry is always normalized to the original image."""

from typing import Literal
from urllib.parse import urlsplit
from uuid import UUID

from pydantic import Field, field_validator, model_validator

from ..annotations.service import Box
from ..projects.models import Input


class Settings(Input):
    revision: int = Field(default=0, ge=0)
    enabled: bool = False
    base_url: str = Field(default="", max_length=500)
    model: str = Field(default="", max_length=120)
    daily_requests: int = Field(default=100, ge=1, le=1000)
    max_output_tokens: int = Field(default=4096, ge=512, le=8192)

    @field_validator("base_url")
    @classmethod
    def endpoint(cls, value: str) -> str:
        if not value:
            return value
        parts = urlsplit(value)
        if (
            parts.username
            or parts.password
            or parts.query
            or parts.fragment
            or not parts.hostname
            or (
                parts.scheme != "https"
                and not (
                    parts.scheme == "http" and parts.hostname in ("127.0.0.1", "localhost", "::1")
                )
            )
        ):
            raise ValueError("使用 HTTPS 接口地址；仅本机服务允许 HTTP，地址不能包含凭据")
        return value.rstrip("/")

    @model_validator(mode="after")
    def configured(self) -> "Settings":
        if self.enabled and (not self.base_url or not self.model):
            raise ValueError("请填写接口地址和模型")
        return self


class SettingsInput(Settings):
    api_key: str | None = Field(default=None, max_length=2048, repr=False)

    @field_validator("api_key")
    @classmethod
    def key(cls, value: str | None) -> str | None:
        if value and (not value.isascii() or any(c.isspace() for c in value)):
            raise ValueError("密钥格式无效")
        return value


class ProfileInput(Input):
    revision: int = Field(ge=0)
    instructions: str = Field(default="", max_length=2000)


class Region(Input):
    x: float = Field(ge=0, lt=1, allow_inf_nan=False)
    y: float = Field(ge=0, lt=1, allow_inf_nan=False)
    width: float = Field(gt=0, le=1, allow_inf_nan=False)
    height: float = Field(gt=0, le=1, allow_inf_nan=False)

    @model_validator(mode="after")
    def bounds(self) -> "Region":
        if self.x + self.width > 1.000000001 or self.y + self.height > 1.000000001:
            raise ValueError("区域超出图片")
        return self


class ReferenceInput(Input):
    revision: int = Field(ge=0)
    kind: Literal["example", "counterexample"] = "example"
    note: str = Field(default="", max_length=500)
    image_base64: str = Field(min_length=1, max_length=8_000_000)
    region: Region


class FromAnnotation(Input):
    image_id: UUID
    box_id: UUID
    annotation_revision: int = Field(ge=0)


class PolicyInput(Input):
    allowed: bool


class JobInput(Input):
    request_id: UUID
    image_ids: list[UUID] = Field(min_length=1, max_length=50)
    category_ids: list[UUID] = Field(min_length=1, max_length=20)
    settings_revision: int = Field(ge=0)

    @model_validator(mode="after")
    def unique(self) -> "JobInput":
        if len(set(self.image_ids)) != len(self.image_ids) or len(set(self.category_ids)) != len(
            self.category_ids
        ):
            raise ValueError("图片或类别不能重复")
        return self


class ReviewInput(Input):
    mutation_id: UUID
    revision: int = Field(ge=0)
    boxes: list[Box] = Field(max_length=200)


class Prediction(Region):
    category_id: UUID


class PredictionResult(Input):
    outcome: Literal["candidates", "no_candidates", "uncertain"]
    boxes: list[Prediction] = Field(max_length=200)
    note: str = Field(default="", max_length=1000)

    @model_validator(mode="after")
    def consistent(self) -> "PredictionResult":
        if (self.outcome == "candidates") != bool(self.boxes):
            raise ValueError("候选结果状态不一致")
        return self
