"""Explain version dependencies and reclaim potential without removing original files."""

import hashlib
import json
import sqlite3
import time
from uuid import UUID

from ivistek_runtime.file_cleanup import plain_path

from ..data.references import VERSION_QUERY, reference_page
from ..data.storage import ImageFiles


def impact(
    connection: sqlite3.Connection, files: ImageFiles, project_id: str, version_id: str
) -> dict[str, object]:
    references = reference_page(connection, VERSION_QUERY, {"version": version_id})
    images = connection.execute(
        "SELECT i.id,i.deleted_at,i.size_bytes FROM images i JOIN dataset_images d ON d.image_id=i.id WHERE d.version_id=? ORDER BY i.id",
        (version_id,),
    ).fetchall()
    eligible = connection.execute(
        """
        SELECT i.id FROM images i JOIN dataset_images d ON d.image_id=i.id
        WHERE d.version_id=? AND i.deleted_at IS NOT NULL
        AND NOT EXISTS (SELECT 1 FROM dataset_images other WHERE other.image_id=i.id AND other.version_id<>?)
        AND NOT EXISTS (SELECT 1 FROM image_references r WHERE r.image_id=i.id AND r.owner_type<>'annotation'
                        AND NOT(r.owner_type='dataset_version' AND r.owner_id=?))
        AND NOT EXISTS (SELECT 1 FROM validation_results v WHERE v.image_id=i.id)
        AND NOT EXISTS (SELECT 1 FROM ai_items a WHERE a.image_id=i.id)
        ORDER BY i.id
    """,
        (version_id, version_id, version_id),
    ).fetchall()
    importing = bool(
        connection.execute(
            "SELECT 1 FROM imports WHERE project_id=? AND state IN ('uploading','queued','running')",
            (project_id,),
        ).fetchone()
    )
    eligible_ids = [row[0] for row in eligible] if not importing else []
    fingerprint = hashlib.sha256(
        json.dumps(
            {
                "version": version_id,
                "images": [dict(row) for row in images],
                "eligible": eligible_ids,
                "references": references,
                "importing": importing,
            },
            sort_keys=True,
        ).encode()
    ).hexdigest()
    estimated = 0
    complete = True
    start = time.monotonic()
    for identifier in eligible_ids:
        if time.monotonic() - start > 3:
            complete = False
            break
        for path in (files.original(UUID(identifier).hex), files.thumbnail(UUID(identifier).hex)):
            try:
                plain_path(path)
                if path.is_file():
                    estimated += path.stat().st_size
            except OSError:
                complete = False
    trashed = sum(row["deleted_at"] is not None for row in images)
    return {
        "references": references,
        "fingerprint": fingerprint,
        "can_delete": not references["total"],
        "image_count": len(images),
        "trashed_count": trashed,
        "retained_trashed_count": trashed - len(eligible_ids),
        "reclaimable_images": len(eligible_ids),
        "reclaimable_bytes": estimated,
        "reclaimable_complete": complete,
        "importing": importing,
        "released_bytes": 0,
    }
