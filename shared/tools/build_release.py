"""Build a source-free service directory, not an installer or a signed release.

Run in the owning side's locked build environment. Scratch and reports stay
outside the distributable directory. Never copy development environments.
"""

import argparse
import hashlib
import importlib.metadata
import json
import ntpath
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from filelock import FileLock

ROOT = Path(__file__).resolve().parents[2]
ROLES = ("platform", "trainer", "inference", "station")
VERSION = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}\Z")


def entry_source(role: str) -> str:
    if role not in ROLES:
        raise ValueError("Unknown service")
    worker = ""
    if role in {"trainer", "station"}:
        switch, module = (
            ("--worker", "ivistek_trainer.worker")
            if role == "trainer"
            else ("--capture-worker", "ivistek_station.capture_worker")
        )
        worker = f'''
    if len(sys.argv) > 1 and sys.argv[1] == "{switch}":
        sys.argv.pop(1)
        from {module} import main as worker_main
        return worker_main()
'''
    web = (
        """
    os.environ.setdefault("IVISTEK_WEB_DIR", str(Path(sys.executable).resolve().parent / "web"))
"""
        if role == "platform"
        else ""
    )
    return f"""import multiprocessing
import os
import sys
from pathlib import Path

def main():
    multiprocessing.freeze_support()
{worker}{web}
    from ivistek_{role}.__main__ import main as service_main
    return service_main()

if __name__ == "__main__":
    raise SystemExit(main())
"""


def packages(role: str, engine: bool) -> tuple[list[str], list[str]]:
    modules = [f"ivistek_{role}", "ivistek_runtime", "ivistek_contracts"]
    distributions = [name.replace("_", "-") for name in modules]
    if role == "platform":
        modules.append("ivistek_plugin_sdk")
        distributions.append("ivistek-plugin-sdk")
        entries = list(importlib.metadata.entry_points(group="ivistek.scenes"))
        if not entries:
            raise RuntimeError("No installed scene plugins; refusing to publish an empty platform")
        for entry in entries:
            if entry.dist is None:
                raise RuntimeError("Scene plugin distribution metadata is missing")
            modules.append(entry.module.split(".")[0])
            distributions.append(entry.dist.name)
    if engine:
        modules.extend(["ultralytics", "torchvision", "onnx"])
        distributions.extend(["ultralytics", "torch", "torchvision", "onnx"])
    for name in distributions:
        importlib.metadata.version(name)
    return sorted(set(modules)), sorted(set(distributions))


def audit(directory: Path) -> dict[str, dict[str, object]]:
    """Reject source, Python bytecode, debug symbols, maps and private credentials."""
    files = {}
    denied = {".py", ".pyc", ".pyo", ".pyi", ".pdb", ".map", ".key", ".pfx", ".p12"}
    for path in sorted(directory.rglob("*")):
        if path.is_symlink() or path.is_junction():
            raise RuntimeError(f"Release contains a link: {path.name}")
        if not path.is_file():
            continue
        relative = path.relative_to(directory).as_posix()
        if relative == "release.json":
            # The manifest describes payload files, never its previous contents.
            continue
        if (
            path.suffix.lower() in denied
            or path.name.lower() == "credentials.json"
            or path.name.lower() == ".env"
            or path.name.lower().startswith(".env.")
        ):
            raise RuntimeError(f"Release contains a forbidden file: {relative}")
        if (
            path.suffix.lower() in {".pem", ".crt", ".cer"}
            and b"PRIVATE KEY-----" in path.read_bytes()
        ):
            raise RuntimeError(f"Release contains a private key: {relative}")
        with path.open("rb") as stream:
            files[relative] = {
                "sha256": hashlib.file_digest(stream, "sha256").hexdigest(),
                "size": path.stat().st_size,
            }
    if not files:
        raise RuntimeError("Release is empty")
    return files


def stage_metadata(directory: Path, names: list[str]) -> None:
    """Preserve plugin discovery without editable paths or build-machine metadata."""
    for name in names:
        distribution = importlib.metadata.distribution(name)
        target = directory / f"{name.replace('-', '_')}-{distribution.version}.dist-info"
        target.mkdir(parents=True, exist_ok=True)
        for filename in ("METADATA", "entry_points.txt", "licenses/LICENSE"):
            content = distribution.read_text(filename)
            if content is not None:
                path = target / filename
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(content, encoding="utf-8")


def clear_output(path: Path, owner: Path) -> None:
    """Only remove disposable build output inside its verified owning directory."""
    if (
        path.is_symlink()
        or path.is_junction()
        or not path.resolve().is_relative_to(owner.resolve())
    ):
        raise RuntimeError("Build output must be an owned directory, not a link")
    if path.resolve() == owner.resolve():
        raise RuntimeError("Cannot remove the owning directory")
    if path.exists():
        shutil.rmtree(path)


def publish(distribution: Path, target: Path) -> None:
    """A failed copy must not leave a directory that looks like a complete release."""
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".publish-", dir=target.parent) as temporary:
        staging = Path(temporary) / target.name
        shutil.copytree(distribution, staging)
        if target.exists():
            raise FileExistsError(target)
        staging.rename(target)


def build(role: str, version: str, *, engine: bool, jobs: int, compiler: str) -> Path:
    if role not in ROLES:
        raise ValueError("Unknown service")
    if engine:
        raise ValueError(
            "Full compilation of third-party ML engines is suspended: excessive build cost "
            "and unverified compatibility. The shared official-runtime release is not implemented yet."
        )
    if not 1 <= jobs <= 16 or compiler not in {"auto", "msvc", "zig"}:
        raise ValueError("Invalid build options")
    if not VERSION.fullmatch(version) or version.endswith(".") or ntpath.isreserved(version):
        raise ValueError("Invalid version name")
    side = "station" if role == "station" else "server"
    lock_dir = ROOT / side / "var/build" / version
    lock_dir.mkdir(parents=True, exist_ok=True)
    with FileLock(lock_dir / f"{role}.lock", timeout=0):
        return compile_role(role, version, engine=engine, jobs=jobs, compiler=compiler)


def compile_role(role: str, version: str, *, engine: bool, jobs: int, compiler: str) -> Path:
    side = "station" if role == "station" else "server"
    if engine and role not in {"trainer", "inference"}:
        raise ValueError("Only trainer and inference builds accept --engine")
    if Path(sys.prefix).resolve() != (ROOT / side / ".venv").resolve():
        raise RuntimeError(f"Run with uv run --no-sync from {side}/")
    if importlib.metadata.version("nuitka") != "4.3.5":
        raise RuntimeError("Install the locked build dependency group first")
    modules, distributions = packages(role, engine)
    scratch = ROOT / side / "var/build" / version / role
    target = ROOT / side / "var/releases" / version / role
    if target.exists():
        raise RuntimeError("Release already exists; choose a new version instead of overwriting it")
    scratch.mkdir(parents=True, exist_ok=True)
    entry = scratch / f"ivistek-{role}.py"
    entry.write_text(entry_source(role), encoding="utf-8")
    metadata = scratch / "metadata"
    clear_output(metadata, scratch)
    stage_metadata(metadata, [name for name in distributions if name.startswith("ivistek-")])
    command = [
        sys.executable,
        "-m",
        "nuitka",
        "--mode=standalone",
        "--python-flag=isolated",
        "--python-flag=unbuffered",
        "--assume-yes-for-downloads",
        f"--jobs={jobs}",
        f"--output-dir={scratch}",
        f"--report={scratch / 'compilation-report.xml'}",
        "--noinclude-pytest-mode=nofollow",
        "--noinclude-setuptools-mode=nofollow",
        "--nofollow-import-to=mypy,pytest,ruff",
    ]
    if os.name == "nt":
        command.extend(
            [
                "--windows-console-mode=force",
                "--company-name=iVistek",
                "--product-name=iVistek Studio",
                "--file-version=0.1.0",
            ]
        )
        if compiler == "zig":
            command.append("--zig")
        elif compiler == "msvc":
            command.append("--msvc=latest")
    elif compiler != "auto":
        raise ValueError("Compiler selection is currently Windows-only")
    command.extend(f"--include-package={name}" for name in modules)
    command.append(f"--include-data-dir={metadata}=.")
    command.extend(
        f"--include-distribution-metadata={name}"
        for name in distributions
        if not name.startswith("ivistek-")
    )
    if role == "platform":
        command.append("--include-package=uvicorn")
    if engine:
        command.extend(
            [
                "--include-package-data=ultralytics",
                "--include-distribution-metadata=numpy",
                "--module-parameter=torch-disable-jit=yes",
                "--enable-plugin=no-qt",
            ]
        )
    else:
        command.append("--nofollow-import-to=torch,torchvision,ultralytics,onnx")
    command.append(str(entry))
    (scratch / "build-options.json").write_text(
        json.dumps(command, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"Building {role}; intermediate files and reports: {scratch}", flush=True)
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    subprocess.run(command, cwd=ROOT / side, env=env, check=True)
    distribution = scratch / f"ivistek-{role}.dist"
    return finalize(role, version, engine, distribution, target, distributions)


def finalize(
    role: str,
    version: str,
    engine: bool,
    distribution: Path,
    target: Path,
    distributions: list[str],
) -> Path:
    """Validate an output directory and publish only after all checks pass."""
    executable = distribution / (
        f"ivistek-{role}.exe" if os.name == "nt" else f"ivistek-{role}.bin"
    )
    if not executable.is_file():
        raise RuntimeError("Compiler did not produce the expected executable")
    if role == "platform":
        pnpm = shutil.which("pnpm")
        if not pnpm:
            raise RuntimeError("pnpm is required on the build machine")
        subprocess.run([pnpm, "build"], cwd=ROOT / "server/web", check=True)
        web = distribution / "web"
        clear_output(web, distribution)
        shutil.copytree(ROOT / "server/web/dist", web)
    clean = {
        key: value
        for key, value in os.environ.items()
        if key
        not in {"PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV", "IVISTEK_WEB_DIR", "IVISTEK_STOP_FILE"}
    }
    subprocess.run([str(executable), "--help"], cwd=distribution, env=clean, check=True, timeout=60)
    manifest = {
        "format": 1,
        "role": role,
        "version": version,
        "engine": engine,
        "os": sys.platform,
        "architecture": platform.machine(),
        "python": platform.python_version(),
        "compiler": "Nuitka 4.3.5",
        "executable": executable.name,
        "dependencies": {name: importlib.metadata.version(name) for name in distributions},
        "files": audit(distribution),
        "validation": "executable-help-only",
        "signed": False,
        "runtime_prerequisites": (
            ["Microsoft Visual C++ 2015-2022 x64 Redistributable"] if os.name == "nt" else []
        )
        + (["Compatible NVIDIA driver for CUDA execution"] if engine else []),
    }
    (distribution / "release.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    publish(distribution, target)
    print(
        f"Compiled directory created: {target}. Full business validation and signing still required."
    )
    return target


def main() -> int:
    parser = argparse.ArgumentParser(description="Build a compiled iVistek service directory")
    parser.add_argument("--role", choices=ROLES, required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("--engine", action="store_true")
    parser.add_argument("--jobs", type=int, choices=range(1, 17), default=4)
    parser.add_argument("--compiler", choices=("auto", "msvc", "zig"), default="auto")
    args = parser.parse_args()
    build(args.role, args.version, engine=args.engine, jobs=args.jobs, compiler=args.compiler)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
