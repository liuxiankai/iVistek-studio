"""Verify a native bundle and create a ZIP without another uncompressed runtime copy."""

import argparse
import hashlib
import json
import os
import shutil
import zipfile
from pathlib import Path

from build_bundle import audit_bundle
from filelock import FileLock


def archive(directory: Path, *, replace: bool = False) -> Path:
    directory = directory.resolve()
    manifest = json.loads((directory / "release.json").read_text(encoding="utf-8"))
    if manifest.get("format") != 2 or manifest.get("side") != directory.name:
        raise ValueError("Expected a native service-side bundle")
    version = manifest["version"]
    from build_release import VERSION

    if not isinstance(version, str) or not VERSION.fullmatch(version):
        raise ValueError("Invalid bundle version")
    target = directory.parent / f"iVistek-studio-{directory.name}-{version}-windows-x64.zip"
    temporary = target.with_suffix(".zip.part")
    with FileLock(directory.parent / f".{directory.name}-archive.lock", timeout=0):
        if (target.exists() and not replace) or temporary.exists():
            raise FileExistsError("Archive or partial archive already exists")
        actual = audit_bundle(directory)
        if actual != manifest["files"]:
            raise ValueError("Bundle files no longer match the release manifest")
        total = sum((directory / name).stat().st_size for name in actual)
        if shutil.disk_usage(directory.parent).free < total + 512 * 1024**2:
            raise OSError("Insufficient space for a safely staged archive")
        try:
            with zipfile.ZipFile(
                temporary, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=1, allowZip64=True
            ) as output:
                for path in sorted(directory.rglob("*")):
                    if path.is_file():
                        output.write(
                            path, directory.name + "/" + path.relative_to(directory).as_posix()
                        )
            with zipfile.ZipFile(temporary) as zipped:
                if damaged := zipped.testzip():
                    raise ValueError(f"Archive verification failed: {damaged}")
            # Detect modification while compression was in progress.
            if (
                audit_bundle(directory) != actual
                or json.loads((directory / "release.json").read_text(encoding="utf-8")) != manifest
            ):
                raise ValueError("Bundle changed while archiving")
            os.replace(temporary, target)
        finally:
            temporary.unlink(missing_ok=True)
        with target.open("rb") as stream:
            checksum = hashlib.file_digest(stream, "sha256").hexdigest()
        target.with_suffix(".zip.sha256").write_text(
            f"{checksum}  {target.name}\n", encoding="ascii"
        )
    print(f"Verified ZIP: {target} ({target.stat().st_size / 1024**3:.3f} GiB)", flush=True)
    return target


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument(
        "--replace", action="store_true", help="Replace an existing ZIP only after full validation"
    )
    args = parser.parse_args()
    archive(args.directory, replace=args.replace)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
