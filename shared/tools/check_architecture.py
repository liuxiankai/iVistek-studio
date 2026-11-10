"""Validate imports and workspace dependency ownership, including the root station package."""

import ast
import os
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SERVICES = {"ivistek_platform", "ivistek_trainer", "ivistek_inference", "ivistek_station"}


def forbidden(owner: str, dependency: str) -> bool:
    dependency = dependency.split(".")[0].replace("-", "_")
    if dependency in SERVICES and dependency != owner:
        return True
    if dependency.startswith("ivistek_scene_") and owner not in {"ivistek_platform", dependency}:
        return True
    if dependency == "ivistek_plugin_sdk" and not (
        owner in {"ivistek_platform", "ivistek_plugin_sdk"} or owner.startswith("ivistek_scene_")
    ):
        return True
    return owner == "ivistek_contracts" and dependency == "ivistek_runtime"


def check(root: Path) -> list[str]:
    issues = []
    manifests = []
    for folder in ("server", "station", "shared"):
        for current, directories, files in os.walk(root / folder):
            directories[:] = [
                name
                for name in directories
                if not name.startswith(".") and name not in {"node_modules", "dist", "var"}
            ]
            if "pyproject.toml" in files:
                manifests.append(Path(current) / "pyproject.toml")
    for manifest in manifests:
        base = manifest.parent
        member = base.relative_to(root)
        metadata = tomllib.loads(manifest.read_text(encoding="utf-8"))
        if metadata.get("tool", {}).get("uv", {}).get("package") is False:
            continue
        package = metadata["project"]
        owner = package["name"].replace("-", "_")
        for dependency in package.get("dependencies", []):
            name = dependency.split("[")[0].split("=")[0].split(">")[0].split("<")[0].strip()
            if forbidden(owner, name):
                issues.append(f"{member}: forbidden dependency {name}")
        sources = list((base / "src").rglob("*.py"))
        if not sources:
            issues.append(f"{member}: missing Python source")
        for source in sources:
            for node in ast.walk(ast.parse(source.read_text(encoding="utf-8"))):
                imports = []
                if isinstance(node, ast.Import):
                    imports = [alias.name for alias in node.names]
                elif isinstance(node, ast.ImportFrom) and not node.level:
                    imports = [node.module or ""]
                for name in imports:
                    if forbidden(owner, name):
                        issues.append(
                            f"{source.relative_to(root)}:{getattr(node, 'lineno', 0)}: forbidden import {name}"
                        )
    return issues


def main() -> int:
    issues = check(ROOT)
    print("\n".join(issues) if issues else "Architecture boundaries verified")
    return int(bool(issues))


if __name__ == "__main__":
    raise SystemExit(main())
