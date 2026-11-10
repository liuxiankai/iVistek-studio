"""Select the installed dependency closure and copy only official runtime payloads."""

import importlib.metadata as metadata
import os
import shutil
import sys
import tomllib
from pathlib import Path

from packaging.markers import default_environment
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name


def validate_project_metadata(project_file: Path, distribution: metadata.Distribution) -> None:
    project = tomllib.loads(project_file.read_text(encoding="utf-8"))["project"]
    if distribution.version != project["version"]:
        raise RuntimeError(
            f"Stale installed metadata: {distribution.name}; reinstall this local package with --no-deps"
        )
    optional = project.get("optional-dependencies", {})
    environment = {key: str(value) for key, value in default_environment().items()}

    def active(requirements: list[str], extra: str) -> set[tuple[str, str, str | None]]:
        result: set[tuple[str, str, str | None]] = set()
        for value in requirements:
            request = Requirement(value)
            if request.marker is None or request.marker.evaluate(environment | {"extra": extra}):
                result.add((canonicalize_name(request.name), str(request.specifier), request.url))
        return result

    for extra in {"", *optional}:
        expected = active(project.get("dependencies", []) + optional.get(extra, []), extra)
        installed = active(distribution.requires or [], extra)
        if expected != installed:
            raise RuntimeError(
                f"Stale installed metadata: {distribution.name} [{extra}]; reinstall this local package with --no-deps"
            )


def dependencies(requests: list[str]) -> dict[str, metadata.Distribution]:
    result: dict[str, metadata.Distribution] = {}
    visited: set[tuple[str, str]] = set()
    pending = [Requirement(value) for value in requests]
    environment = {key: str(value) for key, value in default_environment().items()}
    while pending:
        request = pending.pop()
        name = canonicalize_name(request.name)
        distribution = metadata.distribution(name)
        if request.specifier and not request.specifier.contains(distribution.version):
            raise RuntimeError(
                f"Installed dependency does not satisfy {request}: {distribution.version}"
            )
        result[name] = distribution
        for extra in {"", *request.extras}:
            if (name, extra) in visited:
                continue
            visited.add((name, extra))
            for value in distribution.requires or []:
                requirement = Requirement(value)
                if requirement.marker is None or requirement.marker.evaluate(
                    environment | {"extra": extra}
                ):
                    pending.append(requirement)
    return result


def copy_dependency(distribution: metadata.Distribution, destination: Path) -> None:
    """Copy wheel-owned files, excluding environment links, generated caches and CLI wrappers."""
    if not distribution.files:
        raise RuntimeError(f"Missing installed file manifest: {distribution.name}")
    source_root = Path(str(distribution.locate_file(""))).resolve()
    for item in distribution.files:
        relative = Path(str(item))
        if relative.is_absolute() or ".." in relative.parts:
            continue  # Wheel console scripts are not needed by the service runtime.
        if relative.suffix.lower() in {".pyc", ".pyo", ".pth"} or "__pycache__" in relative.parts:
            continue
        if relative.name in {"direct_url.json", "uv_cache.json", "uv_build.json"}:
            continue
        if any(part.startswith("ivistek_") for part in relative.parts):
            raise RuntimeError("Third-party distribution contains first-party package files")
        source = Path(str(distribution.locate_file(item)))
        if (
            not source.resolve().is_relative_to(source_root)
            or source.is_symlink()
            or source.is_junction()
        ):
            raise RuntimeError(f"Dependency file escapes its installation: {distribution.name}")
        if not source.is_file():
            raise RuntimeError(
                f"Installed dependency file is missing: {distribution.name}/{relative}"
            )
        target = destination / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            if target.read_bytes() != source.read_bytes():
                raise RuntimeError(f"Conflicting dependency files: {relative}")
        else:
            shutil.copy2(source, target)


def copy_python(destination: Path) -> None:
    if os.name != "nt" or sys.version_info[:2] != (3, 13):
        raise RuntimeError("This runtime bundle currently supports Windows CPython 3.13 only")
    source = Path(sys.base_prefix).resolve()
    for name in (
        "python.exe",
        "python3.dll",
        "python313.dll",
        "vcruntime140.dll",
        "vcruntime140_1.dll",
        "LICENSE.txt",
    ):
        shutil.copy2(source / name, destination / name)
    for name in ("Lib", "DLLs", "tcl"):
        shutil.copytree(
            source / name,
            destination / name,
            ignore=shutil.ignore_patterns(
                "__pycache__",
                "*.pyc",
                "site-packages",
                "test",
                "tests",
                "idlelib",
                "turtledemo",
                "ensurepip",
            ),
        )
    # This also isolates multiprocessing children from user site-packages and .pth hooks.
    (destination / "python313._pth").write_text(
        "Lib\nDLLs\nsite-packages\n../app\n", encoding="utf-8"
    )
