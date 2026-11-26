"""Remember observed categories and peak counts within one detection session."""

from typing import Literal

from ivistek_plugin_sdk import (
    Capabilities,
    Category,
    EndContext,
    EndVerdict,
    Observation,
    SceneResult,
)
from pydantic import JsonValue


class DetectionScene:
    def __init__(self, categories: tuple[Category, ...]) -> None:
        self.categories = categories
        self.counts = dict.fromkeys((category.id for category in categories), 0)
        self.last_sequence = -1
        self.complete_observation = False

    def finish(self, context: EndContext) -> dict[str, JsonValue]:
        return {"aggregation": "session_peak", "counts": dict(self.counts)}

    def close(self) -> None:
        self.counts = dict.fromkeys(self.counts, 0)
        self.last_sequence = -1
        self.complete_observation = False

    def evaluate(self, observation: Observation) -> SceneResult:
        if observation.task != "detect":
            raise ValueError("目标检测插件不支持此任务类型")
        if observation.sequence <= self.last_sequence:
            raise ValueError("目标检测帧序号必须递增")
        counts = dict.fromkeys((category.id for category in self.categories), 0)
        for detection in observation.detections:
            if detection.category_id not in counts:
                raise ValueError("模型返回了未配置类别")
            counts[detection.category_id] += 1
        # A partial frame still proves the returned detections were observed.
        # Validate the entire frame before changing any session state.
        self.counts = {
            identifier: max(count, self.counts[identifier]) for identifier, count in counts.items()
        }
        self.last_sequence = observation.sequence
        self.complete_observation |= not observation.truncated
        missing = [
            category.description or category.name
            for category in self.categories
            if not self.counts[category.id]
        ]
        outcome: Literal["pass", "fail"] = "fail" if missing else "pass"
        missing_names = "、".join(missing)
        if len(missing_names) > 240:
            missing_names = f"{missing_names[:240]}…（共 {len(missing)} 类，详见零件清单）"
        message = f"NG · 未检测到：{missing_names}" if missing else "OK · 全部零件已检测到"
        details: dict[str, JsonValue] = {
            "aggregation": "session_peak",
            "missing": list(missing),
            "checks": [
                {
                    "id": category.id,
                    "name": category.description or category.name,
                    "count": self.counts[category.id],
                }
                for category in self.categories
            ],
            "complete_observation": self.complete_observation,
        }
        return SceneResult(
            outcome=outcome if not missing or self.complete_observation else "incomplete",
            message=message
            if not missing or self.complete_observation
            else f"结果不完整，待确认：{missing_names}",
            counts=dict(self.counts),
            details=details,
            on_end=EndVerdict(outcome=outcome, message=message, details=details)
            if not missing or self.complete_observation
            else None,
        )


class DetectionPlugin:
    id = "object_detection"
    version = "1.3.0"
    api_version = 3
    config_version = 1
    result_version = 3
    capabilities = Capabilities(stateful=True, can_complete=True)
    name = "通用目标检测"
    description = (
        "模型全部类别各需检测到至少一次，见过即保留；齐全为 OK，否则为 NG，正常结束时保存最终结果。"
    )
    tasks = ("detect",)

    def validate(
        self, config: dict[str, JsonValue], categories: tuple[Category, ...]
    ) -> dict[str, JsonValue]:
        if config:
            raise ValueError("通用目标检测插件不接受额外场景配置")
        if not categories:
            raise ValueError("模型没有可用类别")
        return {}

    def create(
        self, config: dict[str, JsonValue], categories: tuple[Category, ...]
    ) -> DetectionScene:
        self.validate(config, categories)
        return DetectionScene(categories)
