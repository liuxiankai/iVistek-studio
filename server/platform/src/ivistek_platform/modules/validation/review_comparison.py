"""Track confirmed model errors across evaluations with matching frozen conditions."""

import sqlite3
from itertools import groupby
from typing import Literal

from ...infrastructure.database import Database
from ..annotations.service import box_contents
from ..datasets.models import SnapshotImage
from .comparison import comparison_card, require_model_pair

Outcome = Literal["clear", "improved", "equal", "worse", "mixed"]
ReviewComparisonFilter = Literal["all", "remaining", "clear", "improved", "equal", "worse", "mixed"]


def outcome(row: sqlite3.Row) -> Outcome:
    if row["c_fp"] == row["c_fn"] == 0:
        return "clear"
    fp, fn = row["c_fp"] - row["b_fp"], row["c_fn"] - row["b_fn"]
    if fp == fn == 0:
        return "equal"
    if max(fp, fn) <= 0:
        return "improved"
    if min(fp, fn) >= 0:
        return "worse"
    return "mixed"


def matching_labels(row: sqlite3.Row) -> bool:
    if row["same_version"] or row["original"] == row["evaluated"]:
        return True
    old = SnapshotImage.model_validate_json(row["original"])
    new = SnapshotImage.model_validate_json(row["evaluated"])
    return old.state == new.state and box_contents(old.objects) == box_contents(new.objects)


def reviewed_comparison(
    db: Database,
    project_id: str,
    run_id: str,
    baseline_id: str,
    kind: ReviewComparisonFilter,
    page: int,
    page_size: int,
) -> dict[str, object]:
    with db.connect() as connection:
        candidate, baseline = require_model_pair(connection, project_id, run_id, baseline_id)
        sources = connection.execute(
            """SELECT id,name FROM validation_runs
               WHERE project_id=:project AND model_id=:old_model AND
                 (id=:baseline OR id IN (
                     SELECT source_validation_id FROM dataset_versions WHERE project_id=:project AND
                       (id=:evaluated OR id=(SELECT dataset_id FROM model_versions
                                             WHERE project_id=:project AND id=:new_model))))
               ORDER BY id=:baseline DESC,id""",
            {
                "project": project_id,
                "baseline": baseline_id,
                "old_model": baseline["model_id"],
                "new_model": candidate["model_id"],
                "evaluated": candidate["dataset_id"],
            },
        ).fetchall()
        placeholders = ",".join("?" for _ in sources)
        rows = connection.execute(
            f"""SELECT q.image_id,c.image_id IS NOT NULL AND d.image_id IS NOT NULL AS included,
                       json_extract(c.result_json,'$.filename') AS filename,
                       c.tp AS c_tp,c.fp AS c_fp,c.fn AS c_fn,b.tp AS b_tp,b.fp AS b_fp,b.fn AS b_fn,
                       r.dataset_id=d.version_id AS same_version,
                       CASE WHEN r.dataset_id<>d.version_id THEN s.snapshot_json END AS original,
                       CASE WHEN r.dataset_id<>d.version_id THEN d.snapshot_json END AS evaluated
                FROM validation_reviews q
                JOIN validation_runs r ON r.id=q.run_id
                JOIN images i ON i.id=q.image_id AND i.deleted_at IS NULL
                LEFT JOIN annotations a ON a.image_id=i.id
                JOIN dataset_images s ON s.version_id=r.dataset_id AND s.image_id=i.id
                LEFT JOIN dataset_images d ON d.version_id=? AND d.image_id=i.id
                LEFT JOIN validation_results c ON c.run_id=? AND c.image_id=i.id
                LEFT JOIN validation_results b ON b.run_id=? AND b.image_id=i.id
                WHERE q.run_id IN ({placeholders}) AND q.status='confirmed'
                      AND q.annotation_revision=coalesce(a.revision,0)
                ORDER BY q.image_id""",
            (candidate["dataset_id"], run_id, baseline_id, *(s["id"] for s in sources)),
        )
        counts = dict.fromkeys(("clear", "improved", "equal", "worse", "mixed"), 0)
        excluded = filtered = 0
        items = []
        for _, group in groupby(rows, key=lambda row: row["image_id"]):
            sample = next((r for r in group if r["included"] and matching_labels(r)), None)
            if sample is None:
                excluded += 1
                continue
            status = outcome(sample)
            counts[status] += 1
            if kind in ("all", status) or (kind == "remaining" and status != "clear"):
                if (page - 1) * page_size <= filtered < page * page_size:
                    items.append(comparison_card(sample) | {"outcome": status})
                filtered += 1
        return {
            "sources": [dict(source) for source in sources],
            "counts": counts,
            "excluded": excluded,
            "images": {"items": items, "total": filtered, "page": page, "page_size": page_size},
        }
