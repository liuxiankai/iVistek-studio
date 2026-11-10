"""Generate bindings into a temporary directory, then compare or publish them."""

import argparse
import tempfile
from pathlib import Path

import grpc_tools
from grpc_tools import protoc

ROOT = Path(__file__).resolve().parents[2]
DESTINATION = ROOT / "shared/contracts/src/ivistek_contracts/v1"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    source = ROOT / "shared/protocols"
    files = sorted(source.glob("ivistek/v1/*.proto"))
    if not files:
        raise RuntimeError("No protocol source files")
    with tempfile.TemporaryDirectory(prefix="ivistek-protocol-") as temporary:
        code = protoc.main(
            [
                "protoc",
                f"-I{source}",
                f"-I{Path(grpc_tools.__file__).parent / '_proto'}",
                f"--python_out={temporary}",
                f"--pyi_out={temporary}",
                f"--grpc_python_out={temporary}",
                *map(str, files),
            ]
        )
        if code:
            return code
        generated = Path(temporary) / "ivistek/v1"
        expected = {"__init__.py": b'"""Generated protocol bindings."""\n'}
        for file in generated.iterdir():
            content = file.read_text(encoding="utf-8")
            content = content.replace("from ivistek.v1 import", "from ivistek_contracts.v1 import")
            content = content.replace(
                f"'ivistek.v1.{file.stem}'", f"'ivistek_contracts.v1.{file.stem}'"
            )
            expected[file.name] = content.encode("utf-8")
        if args.check:
            actual = {
                file.name: file.read_bytes() for file in DESTINATION.glob("*") if file.is_file()
            }
            if actual != expected:
                print(
                    "Protocol bindings differ; from server run uv run python ../shared/tools/generate_protocols.py"
                )
                return 1
        else:
            DESTINATION.mkdir(parents=True, exist_ok=True)
            for name, data in expected.items():
                (DESTINATION / name).write_bytes(data)
    print("Protocol bindings verified")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
