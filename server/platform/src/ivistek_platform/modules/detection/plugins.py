"""Explicitly installed server plugins. Never import code from browser-supplied paths."""

import builtins
import logging
from collections import Counter
from importlib.metadata import entry_points
from typing import cast

from ivistek_plugin_sdk import Plugin, PluginManifest, manifest

from ..projects.models import BusinessError


class Plugins:
    def __init__(self) -> None:
        self.items: dict[str, Plugin] = {}
        self.manifests: dict[str, PluginManifest] = {}
        self.unavailable: dict[str, str] = {}
        entries = list(entry_points(group="ivistek.scenes"))
        counts = Counter(entry.name for entry in entries)
        for entry in entries:
            if counts[entry.name] != 1:
                self.unavailable[entry.name] = "插件标识重复，请检查安装包；所有同名插件均已停用"
                continue
            try:
                plugin = cast(Plugin, entry.load()())
                description = manifest(plugin)
                if description.id != entry.name or not all(
                    callable(getattr(plugin, name, None)) for name in ("validate", "create")
                ):
                    raise ValueError("Invalid plugin contract")
                self.items[description.id] = plugin
                self.manifests[description.id] = description
            except Exception:
                self.unavailable[entry.name] = "插件加载失败或接口不兼容，请检查安装版本"
                logging.getLogger(__name__).error("Scene plugin unavailable: %s", entry.name)

    def get(self, identifier: str, version: str | None = None) -> Plugin:
        plugin = self.items.get(identifier)
        if not plugin or (version is not None and plugin.version != version):
            raise BusinessError(409, "场景插件不可用或版本已变化，请检查插件并重新保存检测应用")
        return plugin

    def contract(self, identifier: str) -> dict[str, object]:
        self.get(identifier)
        return self.manifests[identifier].model_dump(mode="json")

    def require_contract(self, config: dict[str, object]) -> Plugin:
        plugin = self.get(str(config["plugin_id"]), str(config["plugin_version"]))
        if config.get("plugin_contract") != self.contract(plugin.id):
            raise BusinessError(409, "插件能力或配置结构已变化，请重新核对并保存检测应用")
        return plugin

    def list(self) -> list[dict[str, object]]:
        return [
            self.contract(identifier) | {"available": True, "error": ""}
            for identifier in sorted(self.items)
        ]

    def diagnostics(self) -> builtins.list[dict[str, object]]:
        return self.list() + [
            {"id": identifier, "available": False, "error": error}
            for identifier, error in sorted(self.unavailable.items())
        ]
