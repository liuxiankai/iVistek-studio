"""Per-slot direct evidence and conservative, explicitly configured coverage chains."""

from dataclasses import dataclass

from ivistek_plugin_sdk import ObjectDetection, Observation

from .configuration import Box, Configuration, intersection, iou


@dataclass(frozen=True)
class Support:
    states: dict[str, str]
    coverers: dict[str, str]


class InstallationEvidence:
    def __init__(self, config: Configuration) -> None:
        self.config = config
        self.confirmed: dict[str, Box] = {}
        self.direct_hits: dict[str, int] = {}
        self.empty_hits: dict[str, int] = {}
        self.sequences: dict[str, int] = {}
        self.revoked: dict[str, str] = {}

    def clear(self) -> None:
        self.confirmed.clear()
        self.direct_hits.clear()
        self.empty_hits.clear()
        self.sequences.clear()
        self.revoked.clear()

    def invalidate(self, identifiers: set[str], reason: str) -> None:
        for identifier in identifiers:
            self.confirmed.pop(identifier, None)
            self.sequences.pop(identifier, None)
            self.direct_hits.pop(identifier, None)
            self.revoked[identifier] = reason

    def observe(
        self,
        observation: Observation,
        detections: list[ObjectDetection],
        required: set[str],
        *,
        gap: bool,
    ) -> Support:
        if gap or observation.truncated:
            self.invalidate(required, "truncated" if observation.truncated else "gap")
            self.empty_hits.clear()
        if observation.truncated:
            return Support(dict.fromkeys(required, "unconfirmed"), {})

        visible: dict[str, Box] = {}
        empty: set[str] = set()
        used: set[int] = set()
        for part in self.config.parts:
            if part.id not in required:
                continue
            candidates = [
                (iou(part.box, (box.x, box.y, box.width, box.height)), index, box)
                for index, box in enumerate(detections)
                if box.category_id == part.category_id and index not in used
            ]
            if candidates:
                score, index, box = max(candidates, key=lambda item: item[0])
                if score >= self.config.position_iou:
                    visible[part.id] = (box.x, box.y, box.width, box.height)
                    used.add(index)
            if part.empty_category_id and any(
                box.category_id == part.empty_category_id
                and iou(part.box, (box.x, box.y, box.width, box.height)) >= self.config.position_iou
                for box in detections
            ):
                empty.add(part.id)

        invalidated: set[str] = set()
        for identifier in required:
            self.empty_hits[identifier] = (
                min(self.empty_hits.get(identifier, 0) + 1, self.config.confirm_frames)
                if identifier in empty
                else 0
            )
            if self.empty_hits[identifier] >= self.config.confirm_frames:
                invalidated.add(identifier)
        # Configuration guarantees a directed acyclic graph, bounded to 32 slots.
        for _ in self.config.parts:
            invalidated |= {
                edge.covered for edge in self.config.covers if edge.covering in invalidated
            }
        self.invalidate(invalidated, "empty")
        for identifier in required:
            direct = identifier in visible and identifier not in empty | invalidated
            self.direct_hits[identifier] = (
                min(self.direct_hits.get(identifier, 0) + 1, self.config.confirm_frames)
                if direct
                else 0
            )
            if self.direct_hits[identifier] >= self.config.confirm_frames:
                self.confirmed[identifier] = visible[identifier]
                self.sequences[identifier] = observation.sequence
                self.revoked.pop(identifier, None)

        states: dict[str, str] = {}
        coverers: dict[str, str] = {}

        def supported(identifier: str) -> bool:
            if identifier in states:
                return states[identifier] in {"visible", "covered"}
            if identifier in empty:
                states[identifier] = "empty"
            elif identifier in visible:
                states[identifier] = "visible"
            elif identifier in self.confirmed:
                old = self.confirmed[identifier]
                for relation in self.config.covers:
                    if relation.covered != identifier or relation.covering not in required:
                        continue
                    covering = relation.covering
                    anchor = visible.get(covering) or self.confirmed.get(covering)
                    if (
                        anchor
                        and supported(covering)
                        and intersection(old, anchor) / (old[2] * old[3])
                        >= self.config.cover_fraction
                    ):
                        states[identifier] = "covered"
                        coverers[identifier] = covering
                        break
                else:
                    states[identifier] = "unconfirmed"
            else:
                states[identifier] = "unconfirmed"
            return states[identifier] in {"visible", "covered"}

        for identifier in sorted(required):
            supported(identifier)
        return Support(states, coverers)
