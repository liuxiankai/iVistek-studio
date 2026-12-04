"""Versioned detection documents; atomic saves reject stale revisions and foreign categories."""

import hashlib
import sqlite3
from typing import Literal
from uuid import UUID, uuid5

from pydantic import Field, model_validator

from ...infrastructure.database import Database
from ..accounts.service import Actor, event
from ..projects.models import BusinessError, Input, now
from ..projects.repository import require_project

AnnotationState = Literal["unannotated", "completed", "empty"]
STATE_SQL = "coalesce((SELECT state FROM annotations WHERE image_id=images.id),'unannotated')"
TINY_SQL = "EXISTS (SELECT 1 FROM annotation_boxes b WHERE b.image_id=images.id AND (b.width*images.width<3 OR b.height*images.height<3))"


class Box(Input):
    id: UUID
    category_id: UUID
    kind: Literal["bbox"] = "bbox"
    x: float = Field(ge=0, le=1, allow_inf_nan=False)
    y: float = Field(ge=0, le=1, allow_inf_nan=False)
    width: float = Field(gt=0, le=1, allow_inf_nan=False)
    height: float = Field(gt=0, le=1, allow_inf_nan=False)

    @model_validator(mode="after")
    def bounds(self) -> "Box":
        if self.x + self.width > 1.000000001 or self.y + self.height > 1.000000001:
            raise ValueError("标注框不能越界")
        return self


def box_contents(boxes: list[Box]) -> list[tuple[str, str, float, float, float, float]]:
    """Compare training labels independently of editor IDs and draw order."""
    return sorted((b.kind, b.category_id.hex, b.x, b.y, b.width, b.height) for b in boxes)


class AnnotationInput(Input):
    task: Literal["detect"] = "detect"
    revision: int = Field(ge=0)
    mutation_id: UUID
    # Accept old in-flight/local drafts, but never persist a separate draft state.
    state: AnnotationState | Literal["draft"]
    objects: list[Box] = Field(max_length=2000)

    @model_validator(mode="after")
    def consistent(self) -> "AnnotationInput":
        if self.state in ("empty", "unannotated") and self.objects:
            raise ValueError("无目标或未标注状态不能包含目标框")
        if self.state == "completed" and not self.objects:
            raise ValueError("没有目标时应明确标记为无目标")
        if len({box.id for box in self.objects}) != len(self.objects):
            raise ValueError("目标编号不能重复")
        return self


class ClearImageInput(Input):
    image_id: UUID
    revision: int = Field(ge=0)


class ClearAnnotationsInput(Input):
    request_id: UUID
    images: list[ClearImageInput] = Field(min_length=1, max_length=200)

    @model_validator(mode="after")
    def unique_images(self) -> "ClearAnnotationsInput":
        if len({item.image_id for item in self.images}) != len(self.images):
            raise ValueError("图片编号不能重复")
        return self


class Annotations:
    def __init__(self, database: Database) -> None:
        self.db = database

    @staticmethod
    def require_image(connection: sqlite3.Connection, project_id: str, image_id: str) -> None:
        if not connection.execute(
            "SELECT 1 FROM images WHERE id=? AND project_id=? AND deleted_at IS NULL",
            (image_id, project_id),
        ).fetchone():
            raise BusinessError(404, "图片不存在或已删除")

    @staticmethod
    def document(connection: sqlite3.Connection, image_id: str) -> dict[str, object]:
        row = connection.execute(
            "SELECT task,state,revision,updated_at FROM annotations WHERE image_id=?", (image_id,)
        ).fetchone()
        result = (
            dict(row)
            if row
            else {"task": "detect", "state": "unannotated", "revision": 0, "updated_at": None}
        )
        result["objects"] = [
            dict(box)
            for box in connection.execute(
                "SELECT id,category_id,'bbox' AS kind,x,y,width,height FROM annotation_boxes WHERE image_id=? ORDER BY ordinal",
                (image_id,),
            )
        ]
        return result

    def get(self, project_id: str, image_id: str) -> dict[str, object]:
        with self.db.connect() as connection:
            self.require_image(connection, project_id, image_id)
            return self.document(connection, image_id)

    def save(
        self, project_id: str, image_id: str, values: AnnotationInput, actor: Actor | None = None
    ) -> dict[str, object]:
        with self.db.connect(write=True) as connection:
            return self.save_in_connection(connection, project_id, image_id, values, actor=actor)

    def save_in_connection(
        self,
        connection: sqlite3.Connection,
        project_id: str,
        image_id: str,
        values: AnnotationInput,
        *,
        actor: Actor | None = None,
    ) -> dict[str, object]:
        """Allow audited consumers to save annotations and their receipt atomically."""
        # Hash the original request so pre-upgrade retries retain their mutation identity.
        payload_hash = hashlib.sha256(values.model_dump_json().encode()).hexdigest()
        state = (
            "completed" if values.objects else "empty" if values.state == "empty" else "unannotated"
        )
        require_project(connection, project_id, editable=True)
        self.require_image(connection, project_id, image_id)
        row = connection.execute(
            "SELECT * FROM annotations WHERE image_id=?", (image_id,)
        ).fetchone()
        if row and row["mutation_id"] == values.mutation_id.hex:
            if row["payload_hash"] != payload_hash:
                raise BusinessError(409, "保存编号重复，请重新载入标注")
            return self.document(connection, image_id)
        if values.revision != (row["revision"] if row else 0):
            raise BusinessError(
                409,
                "标注已在其他页面更新。当前修改仍保留，请导出草稿后重新载入，避免覆盖已有标注。",
            )
        categories = {
            r[0]
            for r in connection.execute(
                "SELECT id FROM categories WHERE project_id=?", (project_id,)
            )
        }
        if any(box.category_id.hex not in categories for box in values.objects):
            raise BusinessError(422, "标注包含不属于此项目的类别，请刷新类别后重试")
        timestamp = now()
        connection.execute(
            "INSERT INTO annotations VALUES (?,?,?,?,?,?,?) ON CONFLICT(image_id) DO UPDATE SET state=excluded.state,revision=excluded.revision,mutation_id=excluded.mutation_id,payload_hash=excluded.payload_hash,updated_at=excluded.updated_at",
            (
                image_id,
                values.task,
                state,
                values.revision + 1,
                values.mutation_id.hex,
                payload_hash,
                timestamp,
            ),
        )
        connection.execute("DELETE FROM annotation_boxes WHERE image_id=?", (image_id,))
        connection.executemany(
            "INSERT INTO annotation_boxes VALUES (?,?,?,?,?,?,?,?)",
            [
                (
                    image_id,
                    box.id.hex,
                    box.category_id.hex,
                    box.x,
                    box.y,
                    box.width,
                    box.height,
                    index,
                )
                for index, box in enumerate(values.objects)
            ],
        )
        connection.execute(
            "DELETE FROM image_references WHERE image_id=? AND owner_type='annotation'",
            (image_id,),
        )
        if state != "unannotated":
            connection.execute(
                "INSERT INTO image_references VALUES (?,'annotation',?)", (image_id, image_id)
            )
        connection.execute("UPDATE projects SET updated_at=? WHERE id=?", (timestamp, project_id))
        if actor:
            event(
                connection,
                actor,
                f"保存标注（修订 {values.revision + 1}）",
                project_id + "/" + image_id,
            )
        return self.document(connection, image_id)

    def quality(self, project_id: str) -> dict[str, object]:
        with self.db.connect() as connection:
            require_project(connection, project_id)
            states = {state: 0 for state in ("unannotated", "completed", "empty")}
            for row in connection.execute(
                f"SELECT {STATE_SQL} AS state,count(*) AS count FROM images WHERE project_id=? AND deleted_at IS NULL GROUP BY state",
                (project_id,),
            ):
                states[row["state"]] = row["count"]
            tiny = connection.execute(
                f"SELECT count(*) FROM images WHERE project_id=? AND deleted_at IS NULL AND {TINY_SQL}",
                (project_id,),
            ).fetchone()[0]
            categories = [
                dict(row)
                for row in connection.execute(
                    "SELECT c.id,c.name,c.description,c.color,count(b.id) AS objects,count(DISTINCT b.image_id) AS images FROM categories c LEFT JOIN annotation_boxes b ON b.category_id=c.id AND b.image_id IN (SELECT id FROM images WHERE project_id=? AND deleted_at IS NULL) WHERE c.project_id=? GROUP BY c.id ORDER BY c.created_at,c.id",
                    (project_id, project_id),
                )
            ]
            return {
                "states": states,
                "total": sum(states.values()),
                "tiny_images": tiny,
                "categories": categories,
            }

    def clear_many(self, project_id: str, values: ClearAnnotationsInput) -> dict[str, object]:
        with self.db.connect() as connection:
            require_project(connection, project_id, editable=True)
        cleared: list[str] = []
        skipped: list[dict[str, str]] = []
        for item in values.images:
            identifier = item.image_id.hex
            try:
                # Reuse normal saves: revision conflict protection, reference cleanup,
                # and retry identity. Never touch frozen dataset/review snapshots.
                self.save(
                    project_id,
                    identifier,
                    AnnotationInput(
                        revision=item.revision,
                        mutation_id=uuid5(values.request_id, identifier),
                        state="unannotated",
                        objects=[],
                    ),
                )
                cleared.append(identifier)
            except BusinessError as error:
                skipped.append({"id": identifier, "reason": error.message})
        return {"cleared_ids": cleared, "skipped": skipped}
