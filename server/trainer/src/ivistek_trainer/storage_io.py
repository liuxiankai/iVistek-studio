"""Atomic trainer-owned telemetry and state writes."""

import json
import tempfile
import time
from pathlib import Path


def atomic_json(path: Path, value: object) -> None:
    payload = json.dumps(value, ensure_ascii=False, allow_nan=False)
    with tempfile.NamedTemporaryFile(
        dir=path.parent, prefix=f".{path.name}.", suffix=".tmp", delete=False
    ) as output:
        temporary = Path(output.name)
        output.write(payload.encode("utf-8"))
    try:
        # Windows readers/antivirus may briefly hold a handle without delete sharing.
        # Keep the previous complete document until replacement succeeds.
        for attempt in range(11):
            try:
                temporary.replace(path)
                break
            except PermissionError as error:
                if getattr(error, "winerror", None) not in {5, 32, 33} or attempt == 10:
                    raise
                time.sleep(0.05)
    finally:
        temporary.unlink(missing_ok=True)
