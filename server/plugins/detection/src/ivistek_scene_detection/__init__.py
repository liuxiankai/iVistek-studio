"""Generic per-frame object observation. No assembly or presence-over-time claims."""

from ivistek_plugin_sdk import Capabilities, Category, EndContext, Observation, SceneResult
from pydantic import JsonValue


class DetectionScene:
    def __init__(self, categories: tuple[Category, ...]) -> None:
        self.categories = categories

    def finish(self, context: EndContext) -> dict[str, JsonValue]:
        return {}

    def close(self) -> None:
        pass

    def evaluate(self, observation: Observation) -> SceneResult:
        if observation.task != "detect":
            raise ValueError("目标检测插件不支持此任务类型")
        counts = dict.fromkeys((category.id for category in self.categories), 0)
        for detection in observation.detections:
            if detection.category_id not in counts:
                raise ValueError("模型返回了未配置类别")
            counts[detection.category_id] += 1
        return SceneResult(
            outcome="incomplete" if observation.truncated else "observed",
            message="目标数量达到推理上限，本帧结果不完整"
            if observation.truncated
            else "本帧识别结果，不作装配合格判定",
            counts=counts,
        )


class DetectionPlugin:
    id = "object_detection"
    version = "1.1.0"
    api_version = 2
    config_version = 1
    result_version = 1
    capabilities = Capabilities()
    name = "通用目标检测"
    description = "显示每帧目标框、置信度与类别数量，不判断装配合格。"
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
