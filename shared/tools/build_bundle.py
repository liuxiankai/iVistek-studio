"""Compile first-party packages only; share official dependencies in a portable side bundle."""

import argparse
import hashlib
import importlib.metadata as metadata
import importlib.util
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from build_launchers import stage_launchers
from build_release import ROOT, VERSION, clear_output, stage_metadata
from bundle_runtime import copy_dependency, copy_python, dependencies, validate_project_metadata
from filelock import FileLock

BOOTSTRAP = """import sys
from pathlib import Path

sys._ivistek_worker_entry = str(Path(__file__).resolve())
sys.dont_write_bytecode = True

if __name__ == "__main__":
    from ivistek_runtime.launcher import main
    raise SystemExit(main())
"""


def compile_package(name: str, output: Path, compiler: str, jobs: int) -> Path:
    spec = importlib.util.find_spec(name)
    if spec is None or not spec.submodule_search_locations:
        raise RuntimeError(f"Installed first-party package is missing: {name}")
    source = Path(next(iter(spec.submodule_search_locations)))
    source_hash = hashlib.sha256()
    for path in sorted(source.rglob("*.py")):
        source_hash.update(path.relative_to(source).as_posix().encode())
        source_hash.update(path.read_bytes())
    signature = {
        "source": source_hash.hexdigest(),
        "compiler": compiler,
        "python": sys.version,
        "nuitka": metadata.version("nuitka"),
    }
    signature_path = output / "inputs.json"
    existing = list(output.glob(f"{name}*.pyd"))
    if len(existing) == 1 and signature_path.is_file():
        previous = json.loads(signature_path.read_text(encoding="utf-8"))
        with existing[0].open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        if previous == signature | {"artifact": digest}:
            print(f"Reusing verified native package: {name}", flush=True)
            return existing[0]
    command = [
        sys.executable,
        "-m",
        "nuitka",
        "--mode=package",
        f"--output-dir={output}",
        f"--jobs={jobs}",
        "--assume-yes-for-downloads",
        "--no-pyi-file",
        f"--report={output / 'report.xml'}",
    ]
    if compiler == "zig":
        command.append("--zig")
    elif compiler == "msvc":
        command.append("--msvc=latest")
    command.append(str(source))
    output.mkdir(parents=True, exist_ok=True)
    (output / "command.json").write_text(json.dumps(command, indent=2), encoding="utf-8")
    print(f"Compiling first-party package: {name}", flush=True)
    with (output / "build.log").open("wb") as log:
        subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, check=True)
    products = list(output.glob(f"{name}*.pyd"))
    if len(products) != 1:
        raise RuntimeError(f"Expected one native package: {name}")
    with products[0].open("rb") as stream:
        signature_path.write_text(
            json.dumps(signature | {"artifact": hashlib.file_digest(stream, "sha256").hexdigest()}),
            encoding="utf-8",
        )
    return products[0]


def audit_bundle(directory: Path) -> dict[str, dict[str, object]]:
    files: dict[str, dict[str, object]] = {}
    for path in directory.rglob("*"):
        if path.is_symlink() or path.is_junction():
            raise RuntimeError("Bundle contains a filesystem link")
        if not path.is_file():
            continue
        relative = path.relative_to(directory)
        if relative.as_posix() == "release.json":
            continue
        source = path.suffix.lower() in {".py", ".pyc", ".pyo", ".pyi"}
        if source and (
            relative.parts[0] == "app"
            or any(part.startswith("ivistek_") for part in relative.parts)
        ):
            raise RuntimeError(f"First-party Python source or bytecode leaked: {relative}")
        if relative.as_posix() == "launch.py" and path.read_text(encoding="utf-8") != BOOTSTRAP:
            raise RuntimeError("Unexpected bootstrap source")
        if (
            path.suffix.lower() in {".pdb", ".map", ".key", ".pfx", ".p12"}
            or path.name in {".env", "credentials.json"}
            or path.name.endswith(".pairing.json")
            or path.name.startswith(".env.")
        ):
            raise RuntimeError(f"Forbidden release file: {relative}")
        if (
            path.suffix.lower() in {".pem", ".crt", ".cer"}
            and b"PRIVATE KEY-----" in path.read_bytes()
        ):
            raise RuntimeError(f"Private key in release: {relative}")
        with path.open("rb") as stream:
            files[relative.as_posix()] = {
                "size": path.stat().st_size,
                "sha256": hashlib.file_digest(stream, "sha256").hexdigest(),
            }
    return files


def build(
    side: str, version: str, *, engine: bool, compiler: str, jobs: int, keep_build: bool = False
) -> Path:
    import ntpath

    if (
        side not in {"server", "station"}
        or not VERSION.fullmatch(version)
        or version.endswith(".")
        or ntpath.isreserved(version)
    ):
        raise ValueError("Invalid side or version")
    if engine and side != "server":
        raise ValueError("The station never includes a model engine")
    if os.name != "nt" or Path(sys.prefix).resolve() != (ROOT / side / ".venv").resolve():
        raise RuntimeError(f"Run with uv run --no-sync from {side}/ on Windows")
    if (
        metadata.version("nuitka") != "4.3.5"
        or not 1 <= jobs <= 8
        or compiler not in {"auto", "msvc", "zig"}
    ):
        raise ValueError("Unsupported build tools or options")
    roles = ["platform", "trainer", "inference"] if side == "server" else ["station"]
    requests = [
        f"ivistek-{role}" + ("[engine]" if engine and role in {"trainer", "inference"} else "")
        for role in roles
    ]
    if side == "server":
        for entry in metadata.entry_points(group="ivistek.scenes"):
            if entry.dist is None:
                raise RuntimeError("Plugin metadata is missing")
            requests.append(entry.dist.name)
    selected = dependencies(requests)
    owned = sorted(name for name in selected if name.startswith("ivistek-"))
    for name in owned:
        spec = importlib.util.find_spec(name.replace("-", "_"))
        if spec is None or not spec.submodule_search_locations:
            raise RuntimeError(f"Missing first-party package: {name}")
        project_file = (
            Path(next(iter(spec.submodule_search_locations))).parents[1] / "pyproject.toml"
        )
        validate_project_metadata(project_file, selected[name])
    scratch = ROOT / side / "var/build" / version / "native-bundle"
    target = ROOT / side / "var/releases" / version / side
    scratch.mkdir(parents=True, exist_ok=True)
    target.parent.mkdir(parents=True, exist_ok=True)
    with FileLock(scratch.parent / "native-bundle.lock", timeout=0):
        if target.exists():
            raise FileExistsError(target)
        # One runtime copy only: construct beside the final path, then rename atomically.
        with tempfile.TemporaryDirectory(prefix=f".{side}-", dir=target.parent) as temporary:
            staging = Path(temporary) / side
            app, runtime = staging / "app", staging / "runtime"
            app.mkdir(parents=True)
            runtime.mkdir()
            for owned_name in owned:
                name = owned_name.replace("-", "_")
                package_output = scratch / name
                artifact = compile_package(name, package_output, compiler, jobs)
                shutil.copy2(artifact, app / artifact.name)
                if not keep_build:
                    for path in package_output.glob("*.build"):
                        clear_output(path, package_output)
            stage_metadata(app, owned)
            print("Copying official Python and selected runtime dependencies once...", flush=True)
            copy_python(runtime)
            for name, distribution in selected.items():
                if name not in owned:
                    copy_dependency(distribution, runtime / "site-packages")
            (staging / "launch.py").write_text(BOOTSTRAP, encoding="utf-8")
            stage_launchers(staging, roles, scratch / "launchers")
            shutil.copy2(ROOT / "docs/native-release.md", staging / "README.md")
            template = (ROOT / "deploy" / f"{side}.toml").read_text(encoding="utf-8")
            template = template.replace(f"../{side}/var/", f"D:/iVistek/data/{side}/")
            (staging / "config.example.toml").write_text(template, encoding="utf-8")
            if side == "server":
                pnpm = shutil.which("pnpm")
                if not pnpm:
                    raise RuntimeError("pnpm is required to build the web interface")
                subprocess.run([pnpm, "build"], cwd=ROOT / "server/web", check=True)
                shutil.copytree(ROOT / "server/web/dist", staging / "web")
            else:
                shutil.copytree(
                    ROOT / "station/src/ivistek_station/setup/static", staging / "setup"
                )
                (staging / "工位连接设置.cmd").write_text(
                    '@echo off\n"%~dp0iVistek-station.exe" --setup %*\nif errorlevel 1 pause\n',
                    encoding="ascii",
                )
            clean = {
                key: value
                for key, value in os.environ.items()
                if not key.upper().startswith("PYTHON")
                and key not in {"VIRTUAL_ENV", "IVISTEK_WEB_DIR", "IVISTEK_STOP_FILE"}
            }
            for role in [f"iVistek-{side}", *roles]:
                command = (
                    [str(staging / f"{role}.exe")]
                    if role.startswith("iVistek-")
                    else [str(runtime / "python.exe"), "-I", "-B", str(staging / "launch.py"), role]
                )
                subprocess.run(
                    [*command, "--help"],
                    cwd=staging,
                    env=clean,
                    check=True,
                    timeout=60,
                )
            manifest = {
                "format": 2,
                "side": side,
                "version": version,
                "engine": engine,
                "roles": roles,
                "protection": "first-party-native",
                "python": platform.python_version(),
                "architecture": platform.machine(),
                "dependencies": {
                    name: distribution.version for name, distribution in selected.items()
                },
                "files": audit_bundle(staging),
                "signed": False,
                "validation": "service-help-only",
                "runtime_prerequisites": ["Microsoft Visual C++ 2015-2022 x64 Redistributable"]
                + (["Compatible NVIDIA driver for CUDA"] if engine else []),
            }
            (staging / "release.json").write_text(
                json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            if target.exists():
                raise FileExistsError(target)
            staging.rename(target)
        print(f"Bundle created: {target}; real business validation still required.", flush=True)
        return target


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--side", required=True, choices=("server", "station"))
    parser.add_argument("--version", required=True)
    parser.add_argument("--engine", action="store_true")
    parser.add_argument("--compiler", choices=("auto", "zig", "msvc"), default="auto")
    parser.add_argument("--jobs", type=int, choices=range(1, 9), default=4)
    parser.add_argument("--keep-build", action="store_true")
    args = parser.parse_args()
    build(
        args.side,
        args.version,
        engine=args.engine,
        compiler=args.compiler,
        jobs=args.jobs,
        keep_build=args.keep_build,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
