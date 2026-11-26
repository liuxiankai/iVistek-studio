"""Build small native Windows entry points that share the bundled Python runtime."""

import argparse
import os
import shutil
import subprocess
from pathlib import Path

ROLES = {"platform", "trainer", "inference", "station"}


def compile_launcher(output: Path) -> Path:
    if os.name != "nt":
        raise RuntimeError("Native launchers currently require Windows")
    output.mkdir(parents=True, exist_ok=True)
    source = Path(__file__).with_name("native_launcher.c")
    target = output / "launcher.exe"
    compiler = shutil.which("zig")
    if compiler is None:
        cache = Path(os.environ["LOCALAPPDATA"]) / "Nuitka/Nuitka/Cache/downloads"
        candidates = sorted(cache.glob("pip/*/Lib/site-packages/ziglang/zig.exe"))
        if candidates:
            compiler = str(candidates[-1])
    if compiler:
        command = [
            compiler,
            "cc",
            "-O2",
            "-s",
            "-municode",
            "-Wall",
            "-Wextra",
            "-Werror",
            str(source),
            "-o",
            str(target),
            "-luser32",
        ]
    elif compiler := shutil.which("cl"):
        command = [
            compiler,
            "/nologo",
            "/O2",
            "/MT",
            "/utf-8",
            str(source),
            f"/Fe:{target}",
            f"/Fo:{output / 'launcher.obj'}",
            "/link",
            "user32.lib",
        ]
    else:
        raise RuntimeError("Install Zig or run from a Visual Studio x64 developer terminal")
    with (output / "build.log").open("wb") as log:
        subprocess.run(command, cwd=output, stdout=log, stderr=subprocess.STDOUT, check=True)
    return target


def stage_launchers(directory: Path, roles: list[str], output: Path) -> None:
    if not roles or not set(roles) <= ROLES:
        raise ValueError("Unsupported executable roles")
    artifact = compile_launcher(output)
    side = "station" if roles == ["station"] else "server"
    if "station" in roles and side != "station":
        raise ValueError("Server and station cannot share an entry point")
    shutil.copy2(artifact, directory / f"iVistek-{side}.exe")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(compile_launcher(args.output.resolve()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
