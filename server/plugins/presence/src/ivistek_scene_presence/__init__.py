"""Configured required objects accumulate within a session and settle on normal end."""

from ivistek_plugin_sdk import (
    Capabilities,
    Category,
    EndContext,
    EndVerdict,
    Observation,
    SceneResult,
)
from pydantic import BaseModel, ConfigDict, Field, JsonValue


class Requirement(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    category_id: str = Field(min_length=1, max_length=80)
    quantity: int = Field(default=1, ge=1, le=1000, strict=True)


class Configuration(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    required: tuple[Requirement, ...] = Field(min_length=1, max_length=64)


class PresenceScene:
    def __init__(self, config: Configuration, categories: tuple[Category, ...]) -> None:
        self.config, self.categories = config, categories
        self.names = {c.id: c.description or c.name for c in categories}
        self.counts = dict.fromkeys(self.names, 0)
        self.sequence = -1
        self.complete_observation = False

    def evaluate(self, observation: Observation) -> SceneResult:
        if observation.task != "detect" or observation.sequence <= self.sequence:
            raise ValueError("观测任务或帧序号无效")
        counts = dict.fromkeys(self.names, 0)
        for item in observation.detections:
            if item.category_id not in counts:
                raise ValueError("观测包含未配置类别")
            counts[item.category_id] += 1
        self.sequence = observation.sequence
        self.complete_observation |= not observation.truncated
        self.counts = {key: max(value, self.counts[key]) for key, value in counts.items()}
        checks: list[JsonValue] = [
            {
                "category_id": item.category_id,
                "name": self.names[item.category_id],
                "required": item.quantity,
                "detected": self.counts[item.category_id],
                "missing": max(0, item.quantity - self.counts[item.category_id]),
            }
            for item in self.config.required
        ]
        complete = all(
            self.counts[item.category_id] >= item.quantity for item in self.config.required
        )
        details: dict[str, JsonValue] = {
            "checks": checks,
            "complete_observation": self.complete_observation,
        }
        # Positive detections remain evidence even in a partial frame. Missing objects
        # are not a negative verdict if the entire session had only truncated outputs.
        candidate = (
            EndVerdict(
                outcome="pass" if complete else "fail",
                message="必装零件已全部检测到，本轮合格"
                if complete
                else "本轮存在未检测到的必装零件，请核对漏装清单",
                details=details,
            )
            if complete or self.complete_observation
            else None
        )
        return SceneResult(
            outcome="pass" if complete else "incomplete",
            message="必装零件已齐全，等待本轮结束"
            if complete
            else "尚有必装零件待安装，结束时检查漏装",
            counts=dict(self.counts),
            details=details,
            on_end=candidate,
        )

    def finish(self, context: EndContext) -> dict[str, JsonValue]:
        return {"counts": dict(self.counts), "last_sequence": self.sequence}

    def close(self) -> None:
        self.counts = dict.fromkeys(self.names, 0)
        self.sequence = -1
        self.complete_observation = False


class PresencePlugin:
    id = "presence_check"
    name = "齐套漏装检查"
    description = (
        "按必装清单累计已检测零件，正常停止、换面或视频结束时判定齐全或漏装；异常中断不判合格。"
    )
    version = "1.0.0"
    api_version = 3
    config_version = 1
    result_version = 1
    tasks = ("detect",)
    capabilities = Capabilities(stateful=True, can_complete=True)

    def validate(
        self, config: dict[str, JsonValue], categories: tuple[Category, ...]
    ) -> dict[str, JsonValue]:
        parsed = Configuration.model_validate(config)
        ids = [item.category_id for item in parsed.required]
        if len(ids) != len(set(ids)):
            raise ValueError("必装类别不能重复")
        if set(ids) - {item.id for item in categories}:
            raise ValueError("必装清单包含模型未提供的类别")
        return parsed.model_dump(mode="json")

    def create(
        self, config: dict[str, JsonValue], categories: tuple[Category, ...]
    ) -> PresenceScene:
        return PresenceScene(
            Configuration.model_validate(self.validate(config, categories)), categories
        )
