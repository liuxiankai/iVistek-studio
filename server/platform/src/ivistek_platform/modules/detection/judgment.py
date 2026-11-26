"""One interpretation for live output, field clients and historical records."""

import json
from collections.abc import Mapping

from ivistek_plugin_sdk import EndVerdict

from .models import ACTIVE


def final_result(
    result: Mapping[str, object], candidate: EndVerdict, stamp: str
) -> dict[str, object]:
    """Build a bounded end summary from an accepted observation, without inventing a frame."""
    scene = result.get("scene")
    if not isinstance(scene, dict):
        raise ValueError("End candidate requires an observation")
    final = dict(result)
    final["scene"] = {**candidate.model_dump(), "terminal": True, "counts": scene["counts"]}
    final.update(result_basis="session_end", finalized_at=stamp, detections=[])
    final.pop("jpeg_base64", None)
    final["judgment"] = judgment("completed", final)
    if len(json.dumps(final, ensure_ascii=False, allow_nan=False).encode()) > 256 * 1024:
        raise ValueError("Final result exceeds size bound")
    return final


def judgment(
    state: str, result: Mapping[str, object] | None, *, historical: bool = False
) -> dict[str, object]:
    empty: dict[str, object] = {"version": 1, "scope": "none", "outcome": "unknown"}
    scene = result.get("scene") if result else None
    if not isinstance(scene, dict):
        return empty
    outcome = scene.get("outcome")
    terminal = scene.get("terminal", False)
    if outcome not in ("observed", "incomplete", "pass", "fail") or type(terminal) is not bool:
        return empty
    if state == "completed":
        scope = "final" if terminal and outcome in ("pass", "fail") else "none"
    elif terminal:
        # A cancelled or uncommitted terminal reply is not a completed inspection.
        return empty
    elif historical:
        scope = "historical"
    elif state in ACTIVE:
        scope = "current"
    else:
        return empty
    return empty if scope == "none" else {"version": 1, "scope": scope, "outcome": outcome}
