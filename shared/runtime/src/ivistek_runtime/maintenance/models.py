"""Portable manifest and path validation for offline backups."""

import re
from pathlib import Path, PurePosixPath
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ..config import Role

INCOMPLETE = ".restore-incomplete"
MANIFEST = "manifest.json"
MAX_MANIFEST = 32 * 1024 * 1024


class MaintenanceError(RuntimeError):
    """Only credential-free, actionable messages may be surfaced to users."""


def safe_relative(value: str) -> str:
    parts = PurePosixPath(value).parts
    if (
        not parts
        or value != "/".join(parts)
        or value.startswith("/")
        or any(
            part in {".", ".."}
            or part.endswith((".", " "))
            or any(ord(c) < 32 or c in '<>:"\\|?*' for c in part)
            or re.fullmatch(r"(?i)(CON|PRN|AUX|NUL|COM[0-9]|LPT[0-9])(?:\..*)?", part)
            for part in parts
        )
        or parts[0] in {".instance.lock", INCOMPLETE}
        or parts[0].startswith(".restore-stage-")
    ):
        raise MaintenanceError("备份包含不安全或无法跨平台还原的文件路径。")
    return value


def checked_path(root: Path, relative: str) -> Path:
    result = root.joinpath(*safe_relative(relative).split("/"))
    for item in [result, *result.parents]:
        if item == root.parent:
            break
        if item.is_symlink() or item.is_junction():
            raise MaintenanceError("维护目录不能包含符号链接或目录联接。")
    if not result.resolve().is_relative_to(root.resolve()):
        raise MaintenanceError("文件路径超出维护目录。")
    return result


class FileEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: Role
    path: str
    size: int = Field(ge=0, strict=True)
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    sqlite: bool = False


class Manifest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    format: Literal[1] = 1
    created_at: str
    services: dict[Role, str]
    files: list[FileEntry] = Field(max_length=200000)

    @model_validator(mode="after")
    def structure(self) -> "Manifest":
        if not self.services or any(
            not re.fullmatch(r"[A-Za-z0-9_.-]{1,80}", identity)
            for identity in self.services.values()
        ):
            raise ValueError("Invalid service identities")
        names: set[tuple[str, str]] = set()
        directories: dict[tuple[str, str], str] = {}
        for entry in self.files:
            safe_relative(entry.path)
            key = (entry.role, entry.path.casefold())
            if entry.role not in self.services or key in names:
                raise ValueError("Duplicate or unknown backup file")
            names.add(key)
            for parent in PurePosixPath(entry.path).parents:
                if str(parent) == ".":
                    continue
                parent_key = (entry.role, str(parent).casefold())
                if parent_key in directories and directories[parent_key] != str(parent):
                    raise ValueError("Case-insensitive directory collision")
                directories[parent_key] = str(parent)
        if names & directories.keys():
            raise ValueError("File/directory collision")
        return self
