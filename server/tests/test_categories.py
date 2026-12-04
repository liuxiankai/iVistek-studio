"""Machine-readable labels, safe deletion and non-destructive legacy migration."""

from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from ivistek_platform.infrastructure import database as database_module
from ivistek_platform.infrastructure.database import Database
from ivistek_platform.modules.annotations.service import AnnotationInput, Annotations, Box
from ivistek_platform.modules.data.service import DataService
from ivistek_platform.modules.data.storage import ImageFiles
from ivistek_platform.modules.projects.models import BusinessError, CategoryInput, ProjectInput, now
from ivistek_platform.modules.projects.repository import Projects
from pydantic import ValidationError
from test_annotations import annotated as annotation_fixture
from test_annotations import values
from test_projects_data import add_file, drain, png
from test_projects_data import services as project_fixture

services = project_fixture
annotated = annotation_fixture


@pytest.mark.parametrize("name", ["person", "cat", "dog", "A01", "001", "seal_ring", "part-1"])
def test_machine_identifier_accepts_english_and_codes(name):
    result = CategoryInput(name=name, description="中文说明", color="#3468db")
    assert result.name == name and result.description == "中文说明"


@pytest.mark.parametrize("name", ["人员", "seal ring", "_part", "-part", "a.b", "a/b", "a" * 61])
def test_machine_identifier_rejects_invalid_values(name):
    with pytest.raises(ValidationError):
        CategoryInput(name=name, color="#3468db")


def test_description_and_rename_keep_annotations_while_used_delete_is_rejected(annotated):
    projects, project, data, annotations, image, category = annotated
    annotations.save(project.id, image, values(category))
    changed = projects.save_category(
        project.id, CategoryInput(name="A01", description="阀体总成", color="#112233"), category.id
    )
    assert changed.id == category.id and changed.description == "阀体总成"
    assert annotations.get(project.id, image)["objects"][0]["category_id"] == category.id
    quality = annotations.quality(project.id)["categories"][0]
    assert quality["name"] == "A01" and quality["description"] == "阀体总成"
    with pytest.raises(BusinessError, match="1 个标注目标"):
        projects.delete_category(project.id, category.id)
    with pytest.raises(BusinessError, match="不区分大小写"):
        projects.save_category(project.id, CategoryInput(name="a01", color="#112233"))
    annotations.save(
        project.id,
        image,
        AnnotationInput(revision=1, mutation_id=uuid4(), state="unannotated", objects=[]),
    )
    projects.delete_category(project.id, category.id)
    assert projects.categories(project.id) == []
    with pytest.raises(BusinessError):
        annotations.save(project.id, image, values(category, revision=2))
    assert annotations.get(project.id, image)["objects"] == []
    assert data.images(project.id, "", "", 1, 48)["total"] == 1


def test_category_deletion_is_scoped_and_archived_projects_are_readonly(services):
    projects, project, _ = services
    item = projects.save_category(project.id, CategoryInput(name="dog", color="#112233"))
    other = projects.create(ProjectInput(name="其他项目"))
    with pytest.raises(BusinessError):
        projects.delete_category(other.id, item.id)
    projects.archive(project.id, True)
    with pytest.raises(BusinessError):
        projects.delete_category(project.id, item.id)
    projects.archive(project.id, False)
    projects.delete_category(project.id, item.id)
    with pytest.raises(BusinessError):
        projects.delete_category(project.id, item.id)


def test_simultaneous_save_and_delete_cannot_leave_dangling_category(annotated):
    projects, project, _, annotations, image, category = annotated

    def execute(action):
        try:
            if action == "save":
                annotations.save(project.id, image, values(category))
            else:
                projects.delete_category(project.id, category.id)
            return True
        except BusinessError:
            return False

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sum(pool.map(execute, ["save", "delete"])) == 1
    doc = annotations.get(project.id, image)
    if doc["objects"]:
        assert projects.categories(project.id)[0].id == category.id
    else:
        assert projects.categories(project.id) == []


def test_migration_preserves_chinese_labels_and_annotation_ids_with_collision(
    tmp_path, monkeypatch
):
    db = Database(tmp_path / "db.sqlite3")
    with monkeypatch.context() as old:
        old.setattr(database_module, "MIGRATIONS", database_module.MIGRATIONS[:3])
        db.migrate()
    projects = Projects(db)
    project_id = uuid4().hex
    category_id = uuid4().hex
    reserved = f"class_{category_id}"
    with db.connect(write=True) as connection:
        connection.execute(
            "INSERT INTO projects VALUES(?,'迁移项目','迁移项目','','detect',0,?,?)",
            (project_id, now(), now()),
        )
        connection.execute(
            "INSERT INTO categories VALUES (?,?,?,?,?,?)",
            (category_id, project_id, "密封圈", "密封圈", "#3468db", now()),
        )
        connection.execute(
            "INSERT INTO categories VALUES (?,?,?,?,?,?)",
            (uuid4().hex, project_id, reserved, reserved, "#112233", now()),
        )
    files = ImageFiles(tmp_path / "images")
    files.prepare()
    data = DataService(db, files)
    batch = data.create_batch(project_id, "迁移图片")
    image = add_file(data, project_id, batch["id"], png())
    data.submit(project_id, batch["id"])
    drain(data)
    annotations = Annotations(db)
    annotations.save(
        project_id,
        image,
        AnnotationInput(
            revision=0,
            mutation_id=uuid4(),
            state="completed",
            objects=[Box(id=uuid4(), category_id=category_id, x=0.1, y=0.1, width=0.4, height=0.4)],
        ),
    )
    db.migrate()
    result = next(item for item in projects.categories(project_id) if item.id == category_id)
    assert result.name == reserved + "_1"
    assert result.description == "密封圈"
    assert annotations.get(project_id, image)["objects"][0]["category_id"] == category_id
    db.migrate()
    assert (
        next(item for item in projects.categories(project_id) if item.id == category_id) == result
    )
