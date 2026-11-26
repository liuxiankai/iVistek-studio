"""SDK 4 image inspection presentation contract; all coordinates are image-normalized."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class Point(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)
    x: float = Field(ge=0, le=1)
    y: float = Field(ge=0, le=1)


class Overlay(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    label: str = Field(max_length=100)
    role: Literal["reference", "target", "issue"]
    points: tuple[Point, ...] = Field(min_length=3, max_length=64)


class Check(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    name: str = Field(max_length=100)
    status: Literal["pass", "fail", "unknown"]
    message: str = Field(max_length=300)


class ImageInspectionDetails(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    checks: tuple[Check, ...] = Field(max_length=32)
    overlays: tuple[Overlay, ...] = Field(default=(), max_length=32)
    note: str = Field(default="", max_length=500)
