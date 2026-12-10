"""Prepare side-specific source installations without moving virtual environments."""

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Literal

from ..config import Deployment
from ..maintenance.backup import absolute
from ..maintenance.models import MaintenanceError
from .state import Installation, python, release_name


def write_config(path: Path, config: Deployment) -> None:
    lines: list[str] = []

    def table(name: str, values: dict[str, object]) -> None:
        lines.append(f"[{name}]")
        children = []
        for key, value in values.items():
            if isinstance(value, dict):
                children.append((key, value))
            else:
                lines.append(f"{key} = {json.dumps(value, ensure_ascii=False)}")
        lines.append("")
        for key, child in children:
            component = json.dumps(key, ensure_ascii=False) if "." in key else key
            table(f"{name}.{component}", child)

    for name, values in config.model_dump(mode="json", exclude_none=True).items():
        table(name, values)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with path.open("x", encoding="utf-8") as stream:
        stream.write("\n".join(lines))


def prepare(
    source: Path,
    root: Path,
    side: Literal["server"],
    version: str,
    engine: bool,
    prebuilt_web: bool = False,
) -> Path:
    source, root = absolute(source), absolute(root)
    if root == source or source.is_relative_to(root):
        raise MaintenanceError("安装目录不能包含开发项目本身。")
    if root.is_relative_to(source) and not root.is_relative_to(source / side / "var"):
        raise MaintenanceError("项目内的安装验收只能写入所属端 var，正式安装请使用项目外目录。")
    target = root / "releases" / release_name(version)
    if target.exists():
        raise MaintenanceError("版本目录已存在，请使用新版本名；不会覆盖旧环境。")
    uv = shutil.which("uv")
    if prebuilt_web:
        dist = source / "server/web/dist"
        if (
            side != "server"
            or not (dist / "index.html").is_file()
            or not any((dist / "assets").glob("*.js"))
        ):
            raise MaintenanceError("预构建服务端包缺少网页入口或资源目录。")
        for item in (dist.parent, dist, *dist.rglob("*")):
            if item.is_symlink() or item.is_junction():
                raise MaintenanceError("预构建网页包含链接。")
    build_web = side == "server" and not prebuilt_web
    pnpm = shutil.which("pnpm") if build_web else None
    if not uv:
        raise MaintenanceError("安装需要 uv。")
    if build_web and not pnpm:
        raise MaintenanceError("从源码构建服务端网页需要 pnpm 和 Node.js。")
    # Explicit source roots prevent runtime data or local credentials entering a release.
    excluded = {
        ".venv",
        "node_modules",
        "dist",
        "var",
        "tests",
        "test-results",
        "playwright-report",
    }

    def ignore(folder: str, names: list[str]) -> set[str]:
        return {
            name
            for name in names
            if name.startswith(".")
            and name not in {".python-version"}
            or name in excluded
            or name == "__pycache__"
            or name.endswith((".pem", ".key", ".pyc"))
        }

    target.mkdir(parents=True, mode=0o700)
    for folder in (side, "shared"):
        for current, dirs, files in os.walk(source / folder, followlinks=False):
            skipped = ignore(current, dirs + files)
            dirs[:] = [name for name in dirs if name not in skipped]
            for name in dirs + [name for name in files if name not in skipped]:
                item = Path(current) / name
                if item.is_symlink() or item.is_junction():
                    raise MaintenanceError("发布源码中包含链接，请使用普通文件的完整源码。")
        shutil.copytree(source / folder, target / folder, ignore=ignore)
    if prebuilt_web:
        shutil.copytree(source / "server/web/dist", target / "server/web/dist")
    env = {
        key: value
        for key, value in os.environ.items()
        if key
        not in {"VIRTUAL_ENV", "UV_PROJECT_ENVIRONMENT", "PYTHONPATH", "PYTHONHOME", "UV_PYTHON"}
    }
    env.update({"UV_PYTHON_INSTALL_DIR": str(root / "python"), "PYTHONUTF8": "1"})
    # Provision an installation-owned Python so autostart does not depend on a user's cache.
    subprocess.run(
        [uv, "python", "install", "3.13", "--no-bin", "--no-registry"], env=env, check=True
    )
    command = [
        uv,
        "sync",
        "--project",
        str(target / side),
        "--frozen",
        "--no-dev",
        "--inexact",
        "--managed-python",
    ]
    if engine:
        command.extend(["--extra", "training", "--extra", "inference"])
    subprocess.run(command, env=env, check=True)
    if pnpm:
        subprocess.run(
            [pnpm, "install", "--frozen-lockfile"], cwd=target / "server/web", env=env, check=True
        )
        subprocess.run([pnpm, "build"], cwd=target / "server/web", env=env, check=True)
    state = Installation(side=side, active=version, config="unused", engine=engine)
    modules = ["ivistek_platform", "ivistek_trainer", "ivistek_inference"]
    if engine:
        modules.extend(["torch", "torchvision", "ultralytics"])
    subprocess.run(
        [str(python(root, state)), "-c", ";".join(f"import {name}" for name in modules)],
        env=env,
        cwd=target,
        check=True,
    )
    return target
