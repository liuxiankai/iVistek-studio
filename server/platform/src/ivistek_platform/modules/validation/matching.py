"""Threshold-specific one-to-one matching. These metrics are not average precision."""

from .models import ResultBox


def iou(a: ResultBox, b: ResultBox) -> float:
    width = max(0.0, min(a.x + a.width, b.x + b.width) - max(a.x, b.x))
    height = max(0.0, min(a.y + a.height, b.y + b.height) - max(a.y, b.y))
    intersection = width * height
    return intersection / (a.width * a.height + b.width * b.height - intersection)


def match(
    truth: list[ResultBox], predictions: list[ResultBox], threshold: float
) -> dict[str, dict[str, int]]:
    counts: dict[str, dict[str, int]] = {}
    remaining = set(range(len(truth)))
    for box in truth:
        box.status = "fn"
    for prediction in sorted(predictions, key=lambda box: box.confidence or 0, reverse=True):
        prediction.status = "fp"
        candidates = [
            (iou(prediction, truth[i]), i)
            for i in sorted(remaining)
            if prediction.category_id == truth[i].category_id
        ]
        if candidates:
            score, index = max(candidates, key=lambda pair: pair[0])
            if score >= threshold:
                prediction.status = truth[index].status = "tp"
                remaining.remove(index)
        count = counts.setdefault(prediction.category_id, {"tp": 0, "fp": 0, "fn": 0})
        count[prediction.status] += 1
    for index in remaining:
        count = counts.setdefault(truth[index].category_id, {"tp": 0, "fp": 0, "fn": 0})
        count["fn"] += 1
    return counts


def metrics(tp: int, fp: int, fn: int) -> dict[str, int | float | None]:
    return {
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "precision": tp / (tp + fp) if tp + fp else None,
        "recall": tp / (tp + fn) if tp + fn else None,
        "f1": 2 * tp / (2 * tp + fp + fn) if 2 * tp + fp + fn else None,
    }
