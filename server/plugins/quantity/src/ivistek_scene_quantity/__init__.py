"""Configurable category counts, with revocable continuous judgments."""

from typing import Literal, Self

from ivistek_plugin_sdk import Capabilities, Category, EndContext, Observation, SceneResult
from pydantic import BaseModel, ConfigDict, Field, JsonValue, model_validator


class Rule(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    category_id: str = Field(min_length=1, max_length=80)
    minimum: int = Field(default=1, ge=0, le=1000, strict=True)
    maximum: int = Field(default=1, ge=0, le=1000, strict=True)

    @model_validator(mode="after")
    def bounds(self) -> Self:
        if self.minimum > self.maximum:
            raise ValueError("数量下限不能大于上限")
        return self


class Configuration(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)
    mode: Literal["continuous", "until_decision"] = "continuous"
    rules: tuple[Rule, ...] = Field(min_length=1, max_length=64)
    confirm_frames: int = Field(default=3, ge=2, le=30, strict=True)
    max_gap_seconds: float = Field(default=2, ge=0.2, le=10)
    confidence: float = Field(default=0.7, ge=0.1, le=1)

    def validate_categories(self, categories: tuple[Category, ...]) -> None:
        identifiers = [rule.category_id for rule in self.rules]
        if len(set(identifiers)) != len(identifiers):
            raise ValueError("每个类别只能配置一条数量规则")
        if set(identifiers) - {category.id for category in categories}:
            raise ValueError("数量规则包含模型未提供的类别")


class QuantityScene:
    def __init__(self, config: Configuration, categories: tuple[Category, ...]) -> None:
        self.config = config
        self.category_ids = tuple(category.id for category in categories)
        self.category_names = {
            category.id: category.description or category.name for category in categories
        }
        self.last_sequence = -1
        self.last_time: float | None = None
        self.candidate: tuple[bool, ...] | None = None
        self.hits = 0
        self.terminal: SceneResult | None = None

    def evaluate(self, observation: Observation) -> SceneResult:
        if observation.task != "detect" or observation.sequence <= self.last_sequence:
            raise ValueError("数量观测任务或帧序号无效")
        if self.last_time is not None and observation.elapsed_seconds <= self.last_time:
            raise ValueError("数量观测时间必须递增")
        if any(box.category_id not in self.category_ids for box in observation.detections):
            raise ValueError("数量观测包含未知类别")
        if self.terminal is not None:
            return self.terminal
        if (
            self.last_time is not None
            and observation.elapsed_seconds - self.last_time > self.config.max_gap_seconds
        ):
            self.candidate, self.hits = None, 0
        self.last_time, self.last_sequence = observation.elapsed_seconds, observation.sequence
        counts = dict.fromkeys(self.category_ids, 0)
        for detection in observation.detections:
            if detection.confidence >= self.config.confidence:
                counts[detection.category_id] += 1
        matches = tuple(
            rule.minimum <= counts[rule.category_id] <= rule.maximum for rule in self.config.rules
        )
        if observation.truncated:
            self.candidate, self.hits = None, 0
        else:
            self.hits = (
                min(self.hits + 1, self.config.confirm_frames) if matches == self.candidate else 1
            )
            self.candidate = matches
        outcome: Literal["incomplete", "pass", "fail"] = "incomplete"
        if self.hits >= self.config.confirm_frames:
            outcome = "pass" if all(matches) else "fail"
        terminal = outcome != "incomplete" and self.config.mode == "until_decision"
        if observation.truncated:
            message = "目标数量达到推理上限，本帧不作数量判定"
        elif outcome == "incomplete":
            message = "数量状态正在连续确认，当前暂无有效判定"
        elif outcome == "pass":
            message = "配置类别的数量符合要求"
        else:
            message = "配置类别的数量不符合要求，请复核画面和识别结果"
        result = SceneResult(
            outcome=outcome,
            terminal=terminal,
            message=message,
            counts=counts,
            details={
                "mode": self.config.mode,
                "confirm_hits": self.hits,
                "confirm_frames": self.config.confirm_frames,
                "checks": [
                    {
                        "category_id": rule.category_id,
                        "name": self.category_names[rule.category_id],
                        "minimum": rule.minimum,
                        "maximum": rule.maximum,
                        "count": counts[rule.category_id],
                        "matched": matched,
                    }
                    for rule, matched in zip(self.config.rules, matches, strict=True)
                ],
            },
        )
        if terminal:
            self.terminal = result
        return result

    def finish(self, context: EndContext) -> dict[str, JsonValue]:
        # A receipt describes cleanup only; stopping continuous inspection is no verdict.
        return {"last_sequence": self.last_sequence, "mode": self.config.mode}

    def close(self) -> None:
        self.candidate, self.hits = None, 0


class QuantityPlugin:
    id = "quantity_check"
    version = "1.0.0"
    api_version = 2
    config_version = 1
    result_version = 1
    capabilities = Capabilities(stateful=True, can_complete=True)
    name = "目标数量检查"
    description = "按类别数量范围连续确认，支持持续观察或确认后结束；不判断安装位置与遮挡。"
    tasks = ("detect",)

    def validate(
        self, config: dict[str, JsonValue], categories: tuple[Category, ...]
    ) -> dict[str, JsonValue]:
        parsed = Configuration.model_validate(config)
        parsed.validate_categories(categories)
        return parsed.model_dump(mode="json")

    def create(
        self, config: dict[str, JsonValue], categories: tuple[Category, ...]
    ) -> QuantityScene:
        return QuantityScene(
            Configuration.model_validate(self.validate(config, categories)), categories
        )
