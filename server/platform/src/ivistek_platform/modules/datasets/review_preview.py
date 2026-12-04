"""Image membership and label differences for a validation's iterative dataset preview."""

import sqlite3
from typing import TYPE_CHECKING

from ..projects.models import BusinessError

if TYPE_CHECKING:
    from .service import Plan


def review_preview(
    connection: sqlite3.Connection, plan: "Plan", run_id: str, image_id: str | None
) -> dict[str, object]:
    statuses = dict(
        connection.execute(
            "SELECT q.image_id, CASE WHEN q.annotation_revision<>coalesce(a.revision,0) "
            "THEN 'pending' ELSE q.status END FROM validation_reviews q "
            "LEFT JOIN annotations a ON a.image_id=q.image_id WHERE q.run_id=?",
            (run_id,),
        )
    )
    current = {image.id: image for image in plan.images}
    included = statuses.keys() | plan.changed | (plan.base_images.keys() ^ current.keys())
    if image_id:
        if image_id not in included:
            raise BusinessError(404, "此图不在当前复核或版本改动中")
        before, after = plan.base_images.get(image_id), current.get(image_id)
        return {
            "detail": {
                "before": before.model_dump(mode="json") if before else None,
                "after": after.model_dump(mode="json") if after else None,
            }
        }
    items: list[dict[str, object]] = []
    for identifier in sorted(included):
        old, new = plan.base_images.get(identifier), current.get(identifier)
        image = new or old
        if image is None:
            continue
        if not old:
            change = "added"
        elif not new:
            change = "trashed" if identifier in plan.trashed else "unfinished"
        else:
            change = "changed" if identifier in plan.changed else "unchanged"
        items.append(
            {
                "id": identifier,
                "filename": image.filename,
                "change": change,
                "status": statuses.get(identifier),
                "before_split": plan.base_splits.get(identifier),
                "after_split": plan.splits.get(identifier),
            }
        )
    return {"review_images": items}
