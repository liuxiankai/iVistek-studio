"""Deterministic, group-aware allocation; inherited assignments never move."""

import hashlib
from collections import Counter

from .models import DatasetOptions, Split


def assign_groups(
    groups: dict[str, list[str]], inherited: dict[str, Split], options: DatasetOptions
) -> dict[str, Split]:
    assigned = dict(inherited)
    if options.base_version_id:
        # Keep evaluation assignments; unseen independent sources extend training only.
        for group in groups:
            assigned.setdefault(group, "train")
        return assigned
    ratios: dict[Split, int] = {
        "train": options.train_percent,
        "val": options.val_percent,
        "test": options.test_percent,
    }
    enabled = [split for split, ratio in ratios.items() if ratio]
    total = sum(len(items) for items in groups.values())
    counts: Counter[Split] = Counter()
    ordered = sorted(
        groups,
        key=lambda group: (
            -len(groups[group]),
            hashlib.sha256(f"{options.seed}:{group}".encode()).hexdigest(),
        ),
    )
    for index, group in enumerate(ordered):
        empty = [split for split in enabled if not counts[split]]
        choices = empty if len(ordered) - index <= len(empty) else enabled
        split = max(choices, key=lambda part: total * ratios[part] / 100 - counts[part])
        assigned[group] = split
        counts[split] += len(groups[group])
    return assigned
