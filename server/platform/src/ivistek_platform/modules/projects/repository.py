"""Transactional project operations; archived projects are read-only."""

import sqlite3

from ...infrastructure.database import Database
from .models import BusinessError, Category, CategoryInput, Project, ProjectInput, new_id, now

PROJECT_SELECT = """SELECT p.*,
 (SELECT i.id FROM images i WHERE i.project_id=p.id AND i.deleted_at IS NULL
  ORDER BY i.created_at,i.id LIMIT 1) cover_image_id,
 (SELECT count(*) FROM images i WHERE i.project_id=p.id AND i.deleted_at IS NULL) image_count,
 (SELECT count(*) FROM categories c WHERE c.project_id=p.id) category_count FROM projects p"""


def require_project(
    connection: sqlite3.Connection, project_id: str, *, editable: bool = False
) -> sqlite3.Row:
    row = connection.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone()
    if row is None:
        raise BusinessError(404, "项目不存在")
    if editable and row["archived"]:
        raise BusinessError(409, "项目已归档，请先恢复项目")
    return row


class Projects:
    def __init__(self, database: Database) -> None:
        self.db = database

    def list_projects(
        self,
        search: str,
        archived: bool,
        page: int,
        size: int,
        *,
        workspace: str = "default",
        member: str | None = None,
    ) -> dict[str, object]:
        where = " WHERE p.archived=? AND instr(p.name_key,?)>0"
        where += " AND p.workspace_id=?"
        parameters: list[object] = [int(archived), search.casefold(), workspace]
        if member is not None:
            where += " AND EXISTS (SELECT 1 FROM project_members m WHERE m.project_id=p.id AND m.user_id=?)"
            parameters.append(member)
        with self.db.connect() as connection:
            summary = connection.execute(
                """SELECT count(*) total,
                coalesce(sum((SELECT count(*) FROM images i
                  WHERE i.project_id=p.id AND i.deleted_at IS NULL)),0) images,
                coalesce(sum((SELECT count(*) FROM categories c WHERE c.project_id=p.id)),0) categories
                FROM projects p"""
                + where,
                parameters,
            ).fetchone()
            rows = connection.execute(
                PROJECT_SELECT + where + " ORDER BY p.updated_at DESC,p.id LIMIT ? OFFSET ?",
                (*parameters, size, (page - 1) * size),
            ).fetchall()
            return {
                "items": [Project.model_validate(dict(row)) for row in rows],
                "total": summary["total"],
                "image_count": summary["images"],
                "category_count": summary["categories"],
                "page": page,
                "page_size": size,
            }

    def get(self, project_id: str) -> Project:
        with self.db.connect() as connection:
            row = connection.execute(PROJECT_SELECT + " WHERE p.id=?", (project_id,)).fetchone()
            if row is None:
                raise BusinessError(404, "项目不存在")
            return Project.model_validate(dict(row))

    def create(self, values: ProjectInput, workspace: str = "default") -> Project:
        identifier, timestamp = new_id(), now()
        try:
            with self.db.connect(write=True) as connection:
                connection.execute(
                    "INSERT INTO projects(id,name,name_key,description,task,created_at,updated_at,workspace_id) VALUES (?,?,?,?,?,?,?,?)",
                    (
                        identifier,
                        values.name,
                        values.name.casefold(),
                        values.description,
                        values.task,
                        timestamp,
                        timestamp,
                        workspace,
                    ),
                )
        except sqlite3.IntegrityError as error:
            raise BusinessError(409, "项目名称已存在，请使用其他名称") from error
        return self.get(identifier)

    def update(self, project_id: str, values: ProjectInput) -> Project:
        try:
            with self.db.connect(write=True) as connection:
                require_project(connection, project_id, editable=True)
                connection.execute(
                    "UPDATE projects SET name=?,name_key=?,description=?,updated_at=? WHERE id=?",
                    (values.name, values.name.casefold(), values.description, now(), project_id),
                )
        except sqlite3.IntegrityError as error:
            raise BusinessError(409, "项目名称已存在") from error
        return self.get(project_id)

    def archive(self, project_id: str, archived: bool) -> Project:
        with self.db.connect(write=True) as connection:
            require_project(connection, project_id)
            active = connection.execute(
                "SELECT 1 FROM imports WHERE project_id=? AND state IN ('uploading','queued','running') LIMIT 1",
                (project_id,),
            ).fetchone()
            if archived and active:
                raise BusinessError(409, "还有未结束的导入批次，请先完成或取消导入")
            connection.execute(
                "UPDATE projects SET archived=?,updated_at=? WHERE id=?",
                (int(archived), now(), project_id),
            )
        return self.get(project_id)

    def categories(self, project_id: str) -> list[Category]:
        with self.db.connect() as connection:
            require_project(connection, project_id)
            return [
                Category.model_validate(dict(row))
                for row in connection.execute(
                    "SELECT * FROM categories WHERE project_id=? ORDER BY created_at,id",
                    (project_id,),
                )
            ]

    def save_category(
        self, project_id: str, values: CategoryInput, category_id: str | None = None
    ) -> Category:
        identifier = category_id or new_id()
        try:
            with self.db.connect(write=True) as connection:
                require_project(connection, project_id, editable=True)
                if category_id:
                    result = connection.execute(
                        "UPDATE categories SET name=?,name_key=?,description=?,color=? WHERE id=? AND project_id=?",
                        (
                            values.name,
                            values.name.casefold(),
                            values.description,
                            values.color,
                            identifier,
                            project_id,
                        ),
                    )
                    if not result.rowcount:
                        raise BusinessError(404, "类别不存在")
                else:
                    connection.execute(
                        "INSERT INTO categories(id,project_id,name,name_key,color,created_at,description) VALUES (?,?,?,?,?,?,?)",
                        (
                            identifier,
                            project_id,
                            values.name,
                            values.name.casefold(),
                            values.color,
                            now(),
                            values.description,
                        ),
                    )
                connection.execute(
                    "UPDATE projects SET updated_at=? WHERE id=?", (now(), project_id)
                )
                row = connection.execute(
                    "SELECT * FROM categories WHERE id=?", (identifier,)
                ).fetchone()
                return Category.model_validate(dict(row))
        except sqlite3.IntegrityError as error:
            raise BusinessError(409, "该项目中已存在相同类别标识（不区分大小写）") from error

    def delete_category(self, project_id: str, category_id: str) -> None:
        with self.db.connect(write=True) as connection:
            require_project(connection, project_id, editable=True)
            if not connection.execute(
                "SELECT 1 FROM categories WHERE id=? AND project_id=?", (category_id, project_id)
            ).fetchone():
                raise BusinessError(404, "类别不存在")
            count = connection.execute(
                "SELECT count(*) FROM annotation_boxes WHERE category_id=?", (category_id,)
            ).fetchone()[0]
            if count:
                raise BusinessError(
                    409,
                    f"该类别仍被 {count} 个标注目标使用，请先修改这些目标的类别或删除对应标注，再删除类别",
                )
            if connection.execute(
                "SELECT 1 FROM dataset_categories WHERE category_id=? LIMIT 1", (category_id,)
            ).fetchone():
                raise BusinessError(
                    409, "该类别已被数据集版本引用，不能删除；可编辑说明或创建其他类别"
                )
            connection.execute(
                "DELETE FROM categories WHERE id=? AND project_id=?", (category_id, project_id)
            )
            connection.execute("UPDATE projects SET updated_at=? WHERE id=?", (now(), project_id))
