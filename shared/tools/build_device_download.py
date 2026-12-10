"""Build the Windows device download in the station's uv environment."""

import os
import platform
import subprocess
import sys
import tempfile
import time
import tomllib
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
STATION = ROOT / "station"
OUTPUT = ROOT / "server/web/src/features/inspection/downloads"


def main() -> None:
    if sys.platform != "win32" or platform.machine().lower() != "amd64":
        raise SystemExit("Build this package on Windows x64.")
    version = tomllib.loads((STATION / "pyproject.toml").read_text("utf-8"))["project"]["version"]
    OUTPUT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as scratch:
        build = Path(scratch)
        entry = build / "device.py"
        entry.write_text(
            "import sys\n"
            "if len(sys.argv) == 1:\n"
            "    from ivistek_device.desktop import main\n"
            "else:\n"
            "    if sys.stdout is not None and not sys.stdout.isatty():\n"
            "        sys.stdout.reconfigure(encoding='utf-8')\n"
            "    from ivistek_device.__main__ import main\n"
            "raise SystemExit(main())\n"
        )
        subprocess.run(
            [
                sys.executable,
                "-m",
                "PyInstaller",
                "--onedir",
                "--hide-console",
                "hide-early",
                "--noupx",
                "--name",
                "ivistek-device",
                "--distpath",
                str(build / "dist"),
                "--workpath",
                str(build / "work"),
                "--specpath",
                str(build),
                "--paths",
                str(STATION / "src"),
                "--paths",
                str(ROOT / "shared/runtime/src"),
                "--paths",
                str(ROOT / "shared/contracts/src"),
                str(entry),
            ],
            cwd=STATION,
            check=True,
        )
        bundle = build / "dist/ivistek-device"
        subprocess.run([str(bundle / "ivistek-device.exe"), "--help"], cwd=build, check=True)
        with tempfile.NamedTemporaryFile(dir=OUTPUT, suffix=".tmp", delete=False) as tmp:
            archive = Path(tmp.name)
        try:
            with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED, compresslevel=5) as output:
                for path in sorted(bundle.rglob("*")):
                    if path.is_file():
                        output.write(path, path.relative_to(bundle))
                output.write(STATION / "device.example.toml", "device.example.toml")
                output.write(STATION / "windows-device.md", "使用说明.md")
                output.writestr("VERSION", version + "\n")
            # Windows may briefly keep a newly written archive open for scanning.
            for attempt in range(11):
                try:
                    os.replace(archive, OUTPUT / "ivistek-device-windows-x64.zip")
                    break
                except PermissionError as error:
                    if error.winerror != 32 or attempt == 10:
                        raise
                    time.sleep(0.5)
        finally:
            archive.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
