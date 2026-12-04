"""Validated input and typed persistence values."""

from datetime import UTC, datetime
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator


def new_id() -> str:
    return uuid4().hex


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="microseconds")


class BusinessError(Exception):
    def __init__(self, status: int, message: str) -> None:
        self.status = status
        self.message = message
        super().__init__(message)


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ProjectInput(Input):
    name: str = Field(min_length=1, max_length=80)
    description: str = Field(default="", max_length=1000)
    task: Literal["detect"] = "detect"


class CategoryInput(Input):
    name: str = Field(min_length=1, max_length=60, pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]*$")
    description: str = Field(default="", max_length=200)
    color: str = Field(pattern=r"^#[0-9a-fA-F]{6}$")

    @field_validator("color")
    @classmethod
    def normalize_color(cls, value: str) -> str:
        return value.lower()


class Project(BaseModel):
    access_role: Literal["lead", "engineer", "annotator", "viewer"] | None = None
    id: str
    name: str
    description: str
    task: Literal["detect"]
    archived: bool
    created_at: str
    updated_at: str
    cover_image_id: str | None = None
    image_count: int = 0
    category_count: int = 0


class Category(BaseModel):
    id: str
    project_id: str
    name: str
    description: str
    color: str
    created_at: str
