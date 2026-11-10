"""Brake-valve assembly checks. No device access, hard-coded views or product identifiers."""

from ivistek_plugin_sdk import Capabilities, Category
from pydantic import JsonValue, ValidationError

from .configuration import Configuration
from .scene import BrakeValveScene


class BrakeValvePlugin:
    id = "brake_valve"
    version = "1.2.0"
    api_version = 2
    config_version = 2
    result_version = 2
    capabilities = Capabilities(stateful=True, can_complete=True)
    name = "制动阀错漏装"
    description = "按安装位置、步骤与覆盖证据检查一件产品，支持判定后结束或持续复核。"
    tasks = ("detect",)

    def validate(
        self, config: dict[str, JsonValue], categories: tuple[Category, ...]
    ) -> dict[str, JsonValue]:
        try:
            parsed = Configuration.model_validate(config)
        except ValidationError as error:
            locations = "、".join(".".join(map(str, item["loc"])) for item in error.errors()[:3])
            raise ValueError(f"装配配置不完整或超出范围，请检查：{locations}") from None
        parsed.validate_categories(categories)
        return parsed.model_dump(mode="json")

    def create(
        self, config: dict[str, JsonValue], categories: tuple[Category, ...]
    ) -> BrakeValveScene:
        return BrakeValveScene(
            Configuration.model_validate(self.validate(config, categories)), categories
        )
