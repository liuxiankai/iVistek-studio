"""Local credentials and versioned reference material; exports never include credentials."""

import base64
import json
import os
import sqlite3
from pathlib import Path
from uuid import uuid4

from ivistek_runtime.installation.state import write_json
from ivistek_runtime.native_credentials import protect

from ...infrastructure.database import Database
from ..annotations.service import Annotations
from ..data.storage import ImageFiles
from ..projects.models import BusinessError
from ..projects.repository import require_project
from .models import FromAnnotation, ProfileInput, ReferenceInput, Region, Settings, SettingsInput
from .provider import CompatibleProvider, data_url, image_bytes


class Resources:
    capability_hint = "多模态识别、对话理解与工具选择能力仍需实际验证。"

    def __init__(self, db: Database, files: ImageFiles, root: Path) -> None:
        self.db, self.files, self.root = db, files, root

    def settings(self, connection: sqlite3.Connection) -> Settings:
        row = connection.execute("SELECT config_json FROM ai_settings WHERE id=1").fetchone()
        return Settings.model_validate_json(row[0]) if row else Settings()

    def key(self, base_url: str | None = None) -> str:
        path = self.root / "credentials.json"
        if not path.exists():
            return ""
        if base_url is None:
            with self.db.connect() as connection:
                base_url = self.settings(connection).base_url
        try:
            if path.stat().st_size > 16000:
                raise ValueError()
            value = json.loads(path.read_bytes())
            if os.name == "nt":
                value = json.loads(
                    protect(base64.b64decode(value["dpapi"], validate=True), decrypt=True)
                )
            elif path.stat().st_mode & 0o077:
                raise ValueError()
            key = value["api_key"]
            if value.get("base_url") != base_url:
                raise ValueError("credential endpoint mismatch")
            if not isinstance(key, str) or not key.isascii() or any(c.isspace() for c in key):
                raise ValueError()
            return key
        except Exception:
            raise BusinessError(409, "AI 密钥无法读取，请使用原系统账户或重新填写密钥") from None

    def public_settings(self) -> dict:
        with self.db.connect() as connection:
            value = self.settings(connection).model_dump()
        value["has_key"] = (self.root / "credentials.json").exists()
        return value

    def save_settings(self, values: SettingsInput) -> dict:
        with self.db.connect(write=True) as connection:
            previous = self.settings(connection)
            if values.revision != previous.revision:
                raise BusinessError(409, "AI 配置已变化，请重新载入")
            if connection.execute(
                "SELECT 1 FROM ai_jobs WHERE state IN ('queued','running') UNION ALL SELECT 1 FROM assistant_turns WHERE state IN ('queued','running') LIMIT 1"
            ).fetchone():
                raise BusinessError(409, "请先完成或停止对话、取消标注任务，再修改 AI 服务配置")
            if (
                previous.base_url != values.base_url
                and values.api_key is None
                and (self.root / "credentials.json").exists()
            ):
                raise BusinessError(409, "更换接口地址时必须重新填写密钥，避免向其他服务发送原密钥")
            if values.api_key is not None:
                payload: dict = {"api_key": values.api_key, "base_url": values.base_url}
                if os.name == "nt":
                    payload = {
                        "dpapi": base64.b64encode(protect(json.dumps(payload).encode())).decode()
                    }
                if values.api_key:
                    write_json(self.root / "credentials.json", payload)
                else:
                    (self.root / "credentials.json").unlink(missing_ok=True)
            settings = Settings.model_validate(
                values.model_dump(exclude={"api_key"}) | {"revision": previous.revision + 1}
            )
            connection.execute(
                "INSERT INTO ai_settings VALUES (1,?,?) ON CONFLICT(id) DO UPDATE SET revision=excluded.revision,config_json=excluded.config_json",
                (settings.revision, settings.model_dump_json()),
            )
        return self.public_settings()

    def test_connection(self) -> dict:
        with self.db.connect() as connection:
            settings = self.settings(connection)
            if not settings.base_url or not settings.model:
                raise BusinessError(409, "请先保存接口地址和模型")
            key = self.key(settings.base_url)
        result = CompatibleProvider().request(settings, key)
        models = result.get("data", [])
        found = isinstance(models, list) and any(
            isinstance(m, dict) and m.get("id") == settings.model for m in models
        )
        return {
            "message": "接口可访问，模型已列出；" + self.capability_hint
            if found
            else "接口可访问，但未在模型列表中找到所填模型；请核对模型名称。"
        }

    @staticmethod
    def require_category(
        connection: sqlite3.Connection, project: str, category: str
    ) -> sqlite3.Row:
        require_project(connection, project)
        row = connection.execute(
            "SELECT * FROM categories WHERE id=? AND project_id=?", (category, project)
        ).fetchone()
        if not row:
            raise BusinessError(404, "类别不存在")
        return row

    def profile(self, project: str, category: str) -> dict:
        with self.db.connect() as connection:
            self.require_category(connection, project, category)
            row = connection.execute(
                "SELECT revision,instructions FROM ai_category_profiles WHERE category_id=?",
                (category,),
            ).fetchone()
            result = dict(row) if row else {"revision": 0, "instructions": ""}
            result["references"] = [
                dict(r)
                for r in connection.execute(
                    "SELECT id,kind,note FROM ai_references WHERE category_id=? ORDER BY rowid",
                    (category,),
                )
            ]
            return result

    @staticmethod
    def bump(
        connection: sqlite3.Connection,
        category: str,
        revision: int,
        instructions: str | None = None,
    ) -> None:
        row = connection.execute(
            "SELECT * FROM ai_category_profiles WHERE category_id=?", (category,)
        ).fetchone()
        if (row["revision"] if row else 0) != revision:
            raise BusinessError(409, "类别参考资料已变化，请重新载入")
        text = instructions if instructions is not None else row["instructions"] if row else ""
        connection.execute(
            "INSERT INTO ai_category_profiles VALUES (?,?,?) ON CONFLICT(category_id) DO UPDATE SET revision=excluded.revision,instructions=excluded.instructions",
            (category, revision + 1, text),
        )

    def save_profile(self, project: str, category: str, values: ProfileInput) -> dict:
        with self.db.connect(write=True) as connection:
            require_project(connection, project, editable=True)
            self.require_category(connection, project, category)
            self.bump(connection, category, values.revision, values.instructions)
        return self.profile(project, category)

    def add_reference(self, project: str, category: str, values: ReferenceInput) -> dict:
        try:
            raw = base64.b64decode(values.image_base64, validate=True)
        except ValueError:
            raise BusinessError(422, "参考图片编码无效") from None
        jpeg = image_bytes(raw, values.region)
        with self.db.connect(write=True) as connection:
            require_project(connection, project, editable=True)
            self.require_category(connection, project, category)
            self.insert_reference(
                connection, category, values.revision, jpeg, values.kind, values.note
            )
        return self.profile(project, category)

    def insert_reference(
        self,
        connection: sqlite3.Connection,
        category: str,
        revision: int,
        jpeg: bytes,
        kind: str,
        note: str,
    ) -> None:
        if (
            connection.execute(
                "SELECT count(*) FROM ai_references WHERE category_id=?", (category,)
            ).fetchone()[0]
            >= 8
        ):
            raise BusinessError(
                409, "每个类别最多保存 8 张参考图片，请优先保留清晰且有代表性的样例"
            )
        self.bump(connection, category, revision)
        connection.execute(
            "INSERT INTO ai_references VALUES (?,?,?,?,?)",
            (uuid4().hex, category, kind, note, jpeg),
        )

    def from_annotation(self, project: str, category: str, values: FromAnnotation) -> dict:
        with self.db.connect(write=True) as connection:
            require_project(connection, project, editable=True)
            self.require_category(connection, project, category)
            Annotations.require_image(connection, project, values.image_id.hex)
            document = Annotations.document(connection, values.image_id.hex)
            if document["revision"] != values.annotation_revision:
                raise BusinessError(409, "标注已变化，请重新载入")
            box = connection.execute(
                "SELECT * FROM annotation_boxes WHERE image_id=? AND id=? AND category_id=?",
                (values.image_id.hex, values.box_id.hex, category),
            ).fetchone()
            if not box:
                raise BusinessError(404, "请选择已保存的本类别标注")
            row = connection.execute(
                "SELECT revision FROM ai_category_profiles WHERE category_id=?", (category,)
            ).fetchone()
            region = Region(**{k: box[k] for k in ("x", "y", "width", "height")})
            jpeg = image_bytes(self.files.original(values.image_id.hex).read_bytes(), region)
            self.insert_reference(
                connection, category, row[0] if row else 0, jpeg, "example", "来自人工标注"
            )
        return self.profile(project, category)

    def reference(self, project: str, category: str, reference: str) -> bytes:
        with self.db.connect() as connection:
            self.require_category(connection, project, category)
            row = connection.execute(
                "SELECT jpeg FROM ai_references WHERE category_id=? AND id=?", (category, reference)
            ).fetchone()
            if not row:
                raise BusinessError(404, "参考图片不存在")
            return bytes(row[0])

    def delete_reference(self, project: str, category: str, reference: str, revision: int) -> dict:
        with self.db.connect(write=True) as connection:
            require_project(connection, project, editable=True)
            self.require_category(connection, project, category)
            self.bump(connection, category, revision)
            connection.execute(
                "DELETE FROM ai_references WHERE id=? AND category_id=?", (reference, category)
            )
        return self.profile(project, category)

    def snapshot(
        self, connection: sqlite3.Connection, project: str, categories: list[str]
    ) -> list[dict]:
        result = []
        for identifier in categories:
            category = self.require_category(connection, project, identifier)
            profile = connection.execute(
                "SELECT * FROM ai_category_profiles WHERE category_id=?", (identifier,)
            ).fetchone()
            references = [
                {"kind": r["kind"], "note": r["note"], "url": data_url(r["jpeg"])}
                for r in connection.execute(
                    "SELECT * FROM ai_references WHERE category_id=? ORDER BY rowid", (identifier,)
                )
            ]
            if not any(r["kind"] == "example" for r in references):
                raise BusinessError(409, f"类别 {category['name']} 尚无正向样例，请先添加参考图片")
            result.append(
                {
                    "id": identifier,
                    "name": category["name"],
                    "description": category["description"],
                    "revision": profile["revision"] if profile else 0,
                    "instructions": profile["instructions"] if profile else "",
                    "references": references,
                }
            )
        if sum(len(c["references"]) for c in result) > 40 or len(json.dumps(result)) > 8_000_000:
            raise BusinessError(422, "单次任务最多使用 40 张参考图片，或参考资料过大，请减少类别")
        return result
