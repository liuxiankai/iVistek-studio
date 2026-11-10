"""One interpretation for live output, field clients and historical records."""

from collections.abc import Mapping

from .models import ACTIVE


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
