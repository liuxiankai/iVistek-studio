"""Strict conversation and tool contracts, independent of provider wire formats."""

from typing import Literal
from uuid import UUID

from pydantic import Field, model_validator

from ..projects.models import Input


class ThreadInput(Input):
    request_id: UUID
    title: str = Field(default="新对话", min_length=1, max_length=80)


class TurnInput(Input):
    request_id: UUID
    message: str = Field(min_length=1, max_length=4000)
    context_project_id: UUID | None = None
    selected_images: list[UUID] = Field(default_factory=list, max_length=50)
    allow_project_context: Literal[True]

    @model_validator(mode="after")
    def selected_scope(self) -> "TurnInput":
        if self.selected_images and not self.context_project_id:
            raise ValueError("附带图片时必须明确所属项目")
        if len(set(self.selected_images)) != len(self.selected_images):
            raise ValueError("选中图片不能重复")
        return self


class Decision(Input):
    decision: Literal["confirm", "reject"]


class ToolCall(Input):
    name: str = Field(max_length=80)
    project_id: UUID | None = None
    arguments: dict = Field(default_factory=dict)


class Reply(Input):
    message: str = Field(default="", max_length=8000)
    tool: ToolCall | None = None
