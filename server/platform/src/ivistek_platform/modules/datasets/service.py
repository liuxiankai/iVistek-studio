"""Read-consistent previews and atomic creation of immutable version snapshots."""

import hashlib
import json
import sqlite3
from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import cast

from pydantic import ValidationError

from ...infrastructure.database import Database
from ..annotations.service import Box, box_contents
from ..data.references import VERSION_QUERY, reference_page
from ..data.storage import ImageFiles
from ..projects.models import BusinessError, new_id, now
from ..projects.repository import require_project
from .deletion import impact
from .models import DatasetCreate, DatasetOptions, SnapshotCategory, SnapshotImage, Split
from .review_preview import review_preview
from .splits import assign_groups

MAX_IMAGES = 10000
MAX_OBJECTS = 200000


def encoded(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


@dataclass
class Plan:
    images: list[SnapshotImage]
    categories: list[SnapshotCategory]
    groups: dict[str, str]
    splits: dict[str, Split]
    fingerprint: str
    report: dict[str, object]
    errors: list[str]
    base_images: dict[str, SnapshotImage]
    base_splits: dict[str, Split]
    changed: set[str]
    trashed: set[str]


class Datasets:
    def __init__(self, db: Database, files: ImageFiles) -> None:
        self.db, self.files = db, files

    @staticmethod
    def require_version(
        connection: sqlite3.Connection, project_id: str, version_id: str
    ) -> sqlite3.Row:
        row = connection.execute(
            "SELECT * FROM dataset_versions WHERE id=? AND project_id=?", (version_id, project_id)
        ).fetchone()
        if row is None:
            raise BusinessError(404, "数据集版本不存在")
        return row

    def plan(
        self, connection: sqlite3.Connection, project_id: str, options: DatasetOptions
    ) -> Plan:
        require_project(connection, project_id)
        errors: list[str] = []
        warnings: list[str] = []
        old_images: dict[str, SnapshotImage] = {}
        base_splits: dict[str, Split] = {}
        old_categories: list[SnapshotCategory] = []
        inherited: dict[str, Split] = {}
        if options.base_version_id:
            base_id = options.base_version_id.hex
            self.require_version(connection, project_id, base_id)
            for row in connection.execute(
                "SELECT * FROM dataset_images WHERE version_id=?", (base_id,)
            ):
                old_images[row["image_id"]] = SnapshotImage.model_validate_json(
                    row["snapshot_json"]
                )
                base_splits[row["image_id"]] = row["split"]
                inherited[row["source_group"]] = row["split"]
            old_categories = [
                SnapshotCategory.model_validate_json(row[0])
                for row in connection.execute(
                    "SELECT snapshot_json FROM dataset_categories WHERE version_id=? ORDER BY class_index",
                    (base_id,),
                )
            ]
        batch_ids = {item.hex for item in options.batch_ids}
        valid_batches = {
            row[0]
            for row in connection.execute(
                "SELECT id FROM imports WHERE project_id=?", (project_id,)
            )
        }
        if not batch_ids <= valid_batches:
            raise BusinessError(422, "所选导入批次不属于当前项目")
        rows = connection.execute(
            "SELECT i.*,a.state,a.revision,v.filename AS source_video,v.sha256 AS video_sha,f.timestamp_seconds "
            "FROM images i LEFT JOIN annotations a ON a.image_id=i.id LEFT JOIN video_frames f ON f.item_id=i.id "
            "LEFT JOIN video_imports v ON v.batch_id=i.batch_id AND f.item_id IS NOT NULL "
            "WHERE i.project_id=? AND i.deleted_at IS NULL ORDER BY i.id",
            (project_id,),
        ).fetchall()
        selected = [
            row
            for row in rows
            if not batch_ids or row["batch_id"] in batch_ids or row["id"] in old_images
        ]
        unfinished = sum(row["state"] not in ("completed", "empty") for row in selected)
        ready = [row for row in selected if row["state"] in ("completed", "empty")]
        if unfinished:
            warnings.append(
                f"{unfinished} 张未标注图片将排除；只有已保存标注和明确无目标的图片进入版本。"
            )
        if len(ready) > MAX_IMAGES:
            raise BusinessError(422, "单个版本最多 10000 张图片，请按导入批次缩小范围")
        selected_ids = {row["id"] for row in ready}
        trashed = {
            row[0]
            for row in connection.execute(
                "SELECT id FROM images WHERE project_id=? AND deleted_at IS NOT NULL", (project_id,)
            )
        } & old_images.keys()
        if trashed:
            names = [old_images[key].filename for key in sorted(trashed)]
            message = f"基础版本有 {len(trashed)} 张图片在回收站：" + "、".join(names[:10])
            if options.exclude_trashed:
                warnings.append(
                    message + "；已从新版本排除，旧版本不变。若涉及验证／测试集，评估基准已变化。"
                )
            else:
                errors.append(message + "；请恢复图片，或勾选排除回收站图片后重新检查。")
        if not (old_images.keys() - trashed) <= selected_ids:
            errors.append(
                "基础版本中有图片已变为未标注，请补充标注或明确标记无目标后再创建迭代版本。"
            )
        category_rows = connection.execute(
            "SELECT * FROM categories WHERE project_id=? ORDER BY created_at,id", (project_id,)
        ).fetchall()
        category_map = {row["id"]: dict(row) for row in category_rows}
        categories: list[SnapshotCategory] = []
        for old in old_categories:
            current = category_map.pop(old.id, None)
            if current is None:
                errors.append("基础版本使用的类别已不可用，请检查类别数据。")
                categories.append(old)
            else:
                categories.append(
                    SnapshotCategory(
                        id=current["id"],
                        name=current["name"],
                        description=current["description"],
                        color=current["color"],
                        class_index=old.class_index,
                    )
                )
        for current in category_map.values():
            categories.append(
                SnapshotCategory(
                    id=current["id"],
                    name=current["name"],
                    description=current["description"],
                    color=current["color"],
                    class_index=len(categories),
                )
            )
        category_ids = {item.id for item in categories}
        objects: dict[str, list[Box]] = defaultdict(list)
        object_count = 0
        for row in connection.execute(
            "SELECT b.* FROM annotation_boxes b JOIN images i ON i.id=b.image_id WHERE i.project_id=? AND i.deleted_at IS NULL ORDER BY b.image_id,b.ordinal",
            (project_id,),
        ):
            if row["image_id"] not in selected_ids:
                continue
            object_count += 1
            if object_count > MAX_OBJECTS:
                raise BusinessError(422, "单个版本最多 200000 个目标，请按批次缩小范围")
            try:
                box = Box(
                    id=row["id"],
                    category_id=row["category_id"],
                    x=row["x"],
                    y=row["y"],
                    width=row["width"],
                    height=row["height"],
                )
                if box.category_id.hex not in category_ids:
                    raise ValueError("Unknown category")
                objects[row["image_id"]].append(box)
            except (ValidationError, ValueError):
                errors.append("存在无效类别或越界目标框，请回到标注工作台修正。")
        images: list[SnapshotImage] = []
        source_groups: dict[str, str] = {}
        groups: dict[str, list[str]] = defaultdict(list)
        missing: list[str] = []
        for row in ready:
            identifier = row["id"]
            boxes = objects[identifier]
            if (row["state"] == "completed" and not boxes) or (row["state"] == "empty" and boxes):
                errors.append("图片标注状态与目标数量不一致，请重新确认标注。")
            try:
                if self.files.original(identifier).stat().st_size != row["size_bytes"]:
                    missing.append(row["filename"])
            except OSError:
                missing.append(row["filename"])
            image = SnapshotImage(
                id=identifier,
                filename=row["filename"],
                sha256=row["sha256"],
                size_bytes=row["size_bytes"],
                width=row["width"],
                height=row["height"],
                media_type=row["media_type"],
                batch_id=row["batch_id"],
                source_video=row["source_video"],
                timestamp_seconds=row["timestamp_seconds"],
                state=row["state"],
                revision=row["revision"],
                objects=boxes,
            )
            images.append(image)
            group = f"video:{row['video_sha']}" if row["video_sha"] else f"image:{row['sha256']}"
            source_groups[identifier] = group
            groups[group].append(identifier)
        if missing:
            errors.append(f"{len(missing)} 张原图缺失或大小不一致，例如：" + "、".join(missing[:3]))
        assignments = assign_groups(groups, inherited, options)
        splits = {image.id: assignments[source_groups[image.id]] for image in images}
        split_counts = dict.fromkeys(("train", "val", "test"), 0)
        class_counts: dict[str, Counter[str]] = {item.id: Counter() for item in categories}
        tiny = 0
        for image in images:
            split_counts[splits[image.id]] += 1
            for box in image.objects:
                class_counts[box.category_id.hex][splits[image.id]] += 1
            tiny += any(
                box.width * image.width < 3 or box.height * image.height < 3
                for box in image.objects
            )
        for split, label in [("train", "训练集"), ("val", "验证集")]:
            if not split_counts[split]:
                errors.append(f"{label}为空。请补充独立图片或不同来源的视频，并完成标注。")
        if not options.base_version_id and options.test_percent and not split_counts["test"]:
            errors.append("测试集为空，请补充独立来源数据或将测试集比例设为 0。")
        if not categories:
            errors.append("项目尚未配置类别。")
        if not any(class_counts[item.id]["train"] for item in categories):
            errors.append("训练集中没有正样本目标，不能只使用无目标图片训练。")
        for item in categories:
            counts = class_counts[item.id]
            if not counts["train"]:
                warnings.append(f"类别 {item.name} 在训练集中没有目标。")
            elif not counts["val"]:
                warnings.append(f"类别 {item.name} 在验证集中没有目标，无法充分评估该类别。")
        if tiny:
            warnings.append(f"{tiny} 张图片包含宽或高小于 3 像素的框，建议先复核。")
        positive_counts = [
            class_counts[item.id]["train"] for item in categories if class_counts[item.id]["train"]
        ]
        if positive_counts and max(positive_counts) > 10 * min(positive_counts):
            warnings.append("训练集类别目标数量相差超过 10 倍，建议补充稀少类别样本。")
        if any(len(items) > 1 for items in groups.values()):
            warnings.append("同源视频帧整体分组，实际划分比例可能与设定比例不同。")
        current_snapshots = {image.id: image.model_dump(mode="json") for image in images}
        changed = {
            image.id
            for image in images
            if (source := old_images.get(image.id)) is not None
            and (
                source.state != image.state
                or box_contents(source.objects) != box_contents(image.objects)
            )
        }
        evaluation_changed = sum(1 for identifier in changed if splits[identifier] != "train")
        evaluation_added = (
            sum(1 for image in images if image.id not in old_images and splits[image.id] != "train")
            if options.base_version_id
            else 0
        )
        if evaluation_changed or evaluation_added:
            warnings.append(
                "验证／测试集有标注修改或同源新增图片，本版本的评估输入与基础版本不同。"
            )
        old_category_map = {item.id: item.model_dump() for item in old_categories}
        category_changes = sum(
            item.id in old_category_map and item.model_dump() != old_category_map[item.id]
            for item in categories
        )
        report: dict[str, object] = {
            "total": len(images),
            "objects": object_count,
            "empty_images": sum(image.state == "empty" for image in images),
            "excluded": unfinished,
            "groups": len(groups),
            "splits": split_counts,
            "categories": [
                {
                    **item.model_dump(),
                    "train": class_counts[item.id]["train"],
                    "val": class_counts[item.id]["val"],
                    "test": class_counts[item.id]["test"],
                }
                for item in categories
            ],
            "changes": {
                "added": len(selected_ids - old_images.keys()),
                "changed": len(changed),
                "retained": len(selected_ids & old_images.keys()),
                "evaluation_changed": evaluation_changed,
                "evaluation_added": evaluation_added,
                "categories_added": len(categories) - len(old_categories),
                "categories_changed": category_changes,
            },
            "errors": list(dict.fromkeys(errors)),
            "warnings": warnings,
        }
        fingerprint = hashlib.sha256(
            encoded(
                {
                    "options": options.model_dump(mode="json"),
                    "images": current_snapshots,
                    "categories": [item.model_dump() for item in categories],
                    "splits": splits,
                    "report": report,
                }
            ).encode()
        ).hexdigest()
        return Plan(
            images,
            categories,
            source_groups,
            splits,
            fingerprint,
            report,
            errors,
            old_images,
            base_splits,
            changed,
            trashed,
        )

    @staticmethod
    def check_review_source(
        connection: sqlite3.Connection, project_id: str, options: DatasetOptions, run_id: str
    ) -> None:
        source = connection.execute(
            "SELECT dataset_id FROM validation_runs WHERE project_id=? AND id=?",
            (project_id, run_id),
        ).fetchone()
        if source is None:
            raise BusinessError(404, "来源验证不存在")
        if not options.base_version_id or options.base_version_id.hex != source["dataset_id"]:
            raise BusinessError(409, "请使用来源验证的数据集版本")

    def preview(
        self,
        project_id: str,
        options: DatasetOptions,
        review_run: str | None = None,
        image_id: str | None = None,
        fingerprint: str | None = None,
    ) -> dict[str, object]:
        with self.db.connect() as connection:
            if image_id and (not review_run or not fingerprint):
                raise BusinessError(422, "查看图片对照需要来源验证和检查记录")
            if review_run:
                self.check_review_source(connection, project_id, options, review_run)
            plan = self.plan(connection, project_id, options)
            if fingerprint and fingerprint != plan.fingerprint:
                raise BusinessError(409, "工作区已变化，请重新检查后再查看对照")
            result: dict[str, object] = {"fingerprint": plan.fingerprint, "report": plan.report}
            if review_run:
                result.update(review_preview(connection, plan, review_run, image_id))
            return result

    def create(self, project_id: str, values: DatasetCreate) -> dict[str, object]:
        source_id = values.source_validation_id.hex if values.source_validation_id else None
        payload = values.model_dump_json(exclude=None if source_id else {"source_validation_id"})
        request_hash = hashlib.sha256(payload.encode()).hexdigest()
        options = DatasetOptions.model_validate(
            values.model_dump(include=set(DatasetOptions.model_fields))
        )
        try:
            with self.db.connect(write=True) as connection:
                require_project(connection, project_id, editable=True)
                existing = connection.execute(
                    "SELECT * FROM dataset_versions WHERE project_id=? AND request_id=?",
                    (project_id, values.request_id.hex),
                ).fetchone()
                if existing:
                    if existing["request_hash"] != request_hash:
                        raise BusinessError(409, "创建请求编号已被使用，请重新检查后提交")
                    return self.summary(existing)
                if source_id:
                    self.check_review_source(connection, project_id, options, source_id)
                plan = self.plan(connection, project_id, options)
                if plan.fingerprint != values.fingerprint:
                    raise BusinessError(409, "数据或标注已变化，请重新运行检查后再创建版本")
                if plan.errors:
                    raise BusinessError(422, "版本检查未通过，请先处理阻止创建的问题")
                identifier, timestamp = new_id(), now()
                connection.execute(
                    "INSERT INTO dataset_versions(id,project_id,name,name_key,description,base_version_id,request_id,request_hash,fingerprint,options_json,report_json,created_at,source_validation_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        identifier,
                        project_id,
                        values.name,
                        values.name.casefold(),
                        values.description,
                        options.base_version_id.hex if options.base_version_id else None,
                        values.request_id.hex,
                        request_hash,
                        plan.fingerprint,
                        options.model_dump_json(),
                        encoded(plan.report),
                        timestamp,
                        source_id,
                    ),
                )
                connection.executemany(
                    "INSERT INTO dataset_categories VALUES (?,?,?,?)",
                    [
                        (identifier, item.id, item.class_index, item.model_dump_json())
                        for item in plan.categories
                    ],
                )
                connection.executemany(
                    "INSERT INTO dataset_images VALUES (?,?,?,?,?)",
                    [
                        (
                            identifier,
                            image.id,
                            plan.splits[image.id],
                            plan.groups[image.id],
                            image.model_dump_json(),
                        )
                        for image in plan.images
                    ],
                )
                connection.executemany(
                    "INSERT INTO image_references VALUES (?,'dataset_version',?)",
                    [(image.id, identifier) for image in plan.images],
                )
                connection.execute(
                    "UPDATE projects SET updated_at=? WHERE id=?", (timestamp, project_id)
                )
                return self.summary(self.require_version(connection, project_id, identifier))
        except sqlite3.IntegrityError as error:
            raise BusinessError(409, "版本名称已存在，请使用其他名称") from error

    @staticmethod
    def summary(row: sqlite3.Row) -> dict[str, object]:
        return {
            key: row[key]
            for key in (
                "id",
                "project_id",
                "name",
                "description",
                "base_version_id",
                "source_validation_id",
                "fingerprint",
                "created_at",
            )
        } | {"options": json.loads(row["options_json"]), "report": json.loads(row["report_json"])}

    def list(self, project_id: str, page: int = 1, page_size: int = 20) -> dict[str, object]:
        with self.db.connect() as connection:
            require_project(connection, project_id)
            rows = connection.execute(
                "SELECT * FROM dataset_versions WHERE project_id=? ORDER BY created_at DESC,id LIMIT ? OFFSET ?",
                (project_id, page_size, (page - 1) * page_size),
            ).fetchall()
            total = connection.execute(
                "SELECT count(*) FROM dataset_versions WHERE project_id=?", (project_id,)
            ).fetchone()[0]
            return {
                "items": [self.summary(row) for row in rows],
                "total": total,
                "page": page,
                "page_size": page_size,
            }

    def get(self, project_id: str, version_id: str) -> dict[str, object]:
        with self.db.connect() as connection:
            return self.summary(self.require_version(connection, project_id, version_id))

    def images(
        self, project_id: str, version_id: str, split: str, page: int, page_size: int = 48
    ) -> dict[str, object]:
        with self.db.connect() as connection:
            self.require_version(connection, project_id, version_id)
            where = " FROM dataset_images WHERE version_id=?" + (" AND split=?" if split else "")
            args = (version_id, split) if split else (version_id,)
            total = connection.execute("SELECT count(*)" + where, args).fetchone()[0]
            rows = connection.execute(
                "SELECT split,snapshot_json" + where + " ORDER BY image_id LIMIT ? OFFSET ?",
                (*args, page_size, (page - 1) * page_size),
            ).fetchall()
            return {
                "items": [
                    {"split": row["split"], **json.loads(row["snapshot_json"])} for row in rows
                ],
                "total": total,
                "page": page,
                "page_size": page_size,
            }

    def deletion_preview(self, project_id: str, version_id: str) -> dict[str, object]:
        with self.db.connect() as connection:
            project = require_project(connection, project_id)
            version = self.require_version(connection, project_id, version_id)
            result = impact(connection, self.files, project_id, version_id)
            return result | {
                "version_id": version_id,
                "name": version["name"],
                "archived": bool(project["archived"]),
                "can_delete": bool(result["can_delete"] and not project["archived"]),
            }

    def references(self, project_id: str, version_id: str, page: int) -> dict[str, object]:
        with self.db.connect() as connection:
            self.require_version(connection, project_id, version_id)
            return reference_page(connection, VERSION_QUERY, {"version": version_id}, page)

    def delete(
        self, project_id: str, version_id: str, fingerprint: str | None = None
    ) -> dict[str, object]:
        with self.db.connect(write=True) as connection:
            require_project(connection, project_id, editable=True)
            previous = connection.execute(
                "SELECT fingerprint,result_json FROM dataset_deletions WHERE version_id=? AND project_id=?",
                (version_id, project_id),
            ).fetchone()
            if previous:
                if fingerprint is not None and previous["fingerprint"] != fingerprint:
                    raise BusinessError(409, "此版本已被其他删除请求处理，请刷新")
                return json.loads(previous["result_json"])
            version = self.require_version(connection, project_id, version_id)
            check = impact(connection, self.files, project_id, version_id)
            if not check["can_delete"]:
                references = reference_page(connection, VERSION_QUERY, {"version": version_id})
                details = "；".join(
                    f"{item['label']}引用：{item['name']}"
                    for item in cast(list[dict[str, str]], references["items"])[:10]
                )
                raise BusinessError(
                    409, f"其他版本或历史对象仍需保留，不能删除：{details}。请查看删除影响。"
                )
            if fingerprint is not None and fingerprint != check["fingerprint"]:
                raise BusinessError(409, "图片回收状态或引用已变化，请重新预览并确认")
            connection.execute(
                "DELETE FROM image_references WHERE owner_type='dataset_version' AND owner_id=?",
                (version_id,),
            )
            connection.execute("DELETE FROM dataset_versions WHERE id=?", (version_id,))
            result = {
                "version_id": version_id,
                "name": version["name"],
                "reclaimable_images": check["reclaimable_images"],
                "reclaimable_bytes": check["reclaimable_bytes"],
                "reclaimable_complete": check["reclaimable_complete"],
                "released_bytes": 0,
                "recycle_href": f"/projects/{project_id}/recycle-bin?reclaimable=true",
            }
            connection.execute(
                "INSERT INTO dataset_deletions VALUES (?,?,?,?,?)",
                (version_id, project_id, check["fingerprint"], json.dumps(result), now()),
            )
            return result
