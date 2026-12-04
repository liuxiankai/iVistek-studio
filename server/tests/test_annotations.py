"""Annotation durability, isolation, optimistic concurrency and quality metrics."""

from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from ivistek_platform.modules.annotations.service import (
    AnnotationInput,
    Annotations,
    Box,
    ClearAnnotationsInput,
)
from ivistek_platform.modules.api import routes
from ivistek_platform.modules.data.recycle import RecycleBin
from ivistek_platform.modules.projects.models import BusinessError, CategoryInput, ProjectInput
from pydantic import ValidationError
from test_projects_data import add_file, drain, png
from test_projects_data import services as project_services

services = project_services


@pytest.fixture
def annotated(services):
    projects, project, data = services
    category = projects.save_category(
        project.id, CategoryInput(name="valve", description="阀体", color="#3468db")
    )
    batch = data.create_batch(project.id, "标注图片")
    image = add_file(data, project.id, batch["id"], png(size=(640, 480)))
    data.submit(project.id, batch["id"])
    drain(data)
    return projects, project, data, Annotations(data.db), image, category


def values(category, revision=0, state="draft", **kwargs):
    return AnnotationInput(
        revision=revision,
        mutation_id=uuid4(),
        state=state,
        objects=[
            Box(id=uuid4(), category_id=category.id, x=0.1, y=0.2, width=0.3, height=0.4, **kwargs)
        ],
    )


def test_annotation_atomic_save_replay_and_conflict(annotated):
    _, project, _, annotations, image, category = annotated
    assert annotations.get(project.id, image)["state"] == "unannotated"
    request = values(category)
    result = annotations.save(project.id, image, request)
    assert result["revision"] == 1
    assert result["state"] == "completed"
    assert annotations.save(project.id, image, request) == result
    assert Annotations(annotations.db).get(project.id, image) == result
    # Simulate an old committed draft whose response was lost across the upgrade.
    with annotations.db.connect(write=True) as connection:
        connection.execute("UPDATE annotations SET state='draft' WHERE image_id=?", (image,))
        connection.execute("DELETE FROM schema_migrations WHERE version=17")
    annotations.db.migrate()
    assert annotations.save(project.id, image, request) == result
    with pytest.raises(BusinessError, match="其他页面更新"):
        annotations.save(project.id, image, values(category))
    with pytest.raises(BusinessError, match="保存编号重复"):
        annotations.save(project.id, image, request.model_copy(update={"state": "completed"}))
    assert annotations.get(project.id, image) == result


def test_concurrent_saves_have_one_winner(annotated):
    _, project, _, annotations, image, category = annotated

    def save(_):
        try:
            annotations.save(project.id, image, values(category))
            return True
        except BusinessError as error:
            assert error.status == 409
            return False

    with ThreadPoolExecutor(max_workers=4) as pool:
        assert sum(pool.map(save, range(4))) == 1
    assert annotations.get(project.id, image)["revision"] == 1


def test_cross_project_category_image_and_archive_protection(annotated):
    projects, project, data, annotations, image, category = annotated
    other = projects.create(ProjectInput(name="其他项目"))
    foreign = projects.save_category(
        other.id, CategoryInput(name="other", description="其他类别", color="#000000")
    )
    with pytest.raises(BusinessError):
        annotations.save(other.id, image, values(category))
    with pytest.raises(BusinessError):
        annotations.get(other.id, image)
    with pytest.raises(BusinessError, match="不属于此项目"):
        annotations.save(project.id, image, values(foreign))
    assert annotations.get(project.id, image)["revision"] == 0
    projects.archive(project.id, True)
    with pytest.raises(BusinessError, match="已归档"):
        annotations.save(project.id, image, values(category))
    projects.archive(project.id, False)
    data.delete_image(project.id, image)
    with pytest.raises(BusinessError):
        annotations.save(project.id, image, values(category))


def test_quality_counts_filters_and_deletion_guard(annotated):
    projects, project, data, annotations, image, category = annotated
    request = values(category, state="completed")
    request.objects[0].width = 0.002
    annotations.save(project.id, image, request)
    quality = annotations.quality(project.id)
    assert quality["states"]["completed"] == 1
    assert quality["tiny_images"] == 1
    assert quality["categories"][0]["objects"] == quality["categories"][0]["images"] == 1
    assert data.images(project.id, "", "", 1, 48, "completed", "tiny")["total"] == 1
    assert data.images(project.id, "", "", 1, 48, "unannotated")["total"] == 0
    data.delete_image(project.id, image)

    RecycleBin(data).restore(project.id, [image])
    projects.save_category(
        project.id,
        CategoryInput(name="valve_body", description="重命名阀体", color="#112233"),
        category.id,
    )
    assert annotations.get(project.id, image)["objects"][0]["category_id"] == category.id
    annotations.save(
        project.id,
        image,
        AnnotationInput(revision=1, mutation_id=uuid4(), state="empty", objects=[]),
    )
    assert annotations.quality(project.id)["states"]["empty"] == 1
    assert annotations.quality(project.id)["tiny_images"] == 0
    data.delete_image(project.id, image)

    RecycleBin(data).restore(project.id, [image])
    annotations.save(
        project.id,
        image,
        AnnotationInput(revision=2, mutation_id=uuid4(), state="unannotated", objects=[]),
    )
    data.delete_image(project.id, image)
    assert annotations.quality(project.id)["total"] == 0


@pytest.mark.parametrize(
    "update",
    [
        {"x": -0.1},
        {"x": 0.9, "width": 0.2},
        {"height": 0},
        {"y": float("nan")},
        {"kind": "polygon"},
        {"extra": 1},
    ],
)
def test_bad_geometry_rejected(update):
    payload = {
        "id": uuid4(),
        "category_id": uuid4(),
        "x": 0.1,
        "y": 0.2,
        "width": 0.3,
        "height": 0.4,
    }
    with pytest.raises(ValidationError):
        Box(**(payload | update))


def test_invalid_states_ids_and_task_rejected(annotated):
    *_, category = annotated
    box = values(category).objects[0]
    for state, objects in [
        ("completed", []),
        ("empty", [box]),
        ("unannotated", [box]),
        ("draft", [box, box]),
    ]:
        with pytest.raises(ValidationError):
            AnnotationInput(revision=0, mutation_id=uuid4(), state=state, objects=objects)
    with pytest.raises(ValidationError):
        AnnotationInput(revision=0, mutation_id=uuid4(), state="draft", task="segment", objects=[])


def test_http_annotation_route_precedes_file_variant_and_validates(annotated):
    projects, project, data, _, image, category = annotated
    app = FastAPI()
    app.include_router(routes(projects, data))
    with TestClient(app) as client:
        path = f"/api/projects/{project.id}/images/{image}/annotation"
        assert client.get(path).json()["revision"] == 0
        assert (
            client.put(path, json=values(category).model_dump(mode="json")).json()["revision"] == 1
        )
        payload = values(category, revision=1).model_dump(mode="json")
        payload["objects"][0]["width"] = -1
        assert client.put(path, json=payload).status_code == 422
        assert client.get(f"/api/projects/{project.id}/quality").json()["states"] == {
            "completed": 1,
            "unannotated": 0,
            "empty": 0,
        }
        assert (
            client.get(f"/api/projects/{project.id}/images?annotation_state=invalid").status_code
            == 422
        )


def test_bulk_clear_revision_retry_and_stale_editor_protection(annotated):
    _, project, data, annotations, image, category = annotated
    annotations.save(project.id, image, values(category))
    listed = data.images(project.id, "", "", 1, 48)["items"][0]
    assert listed["annotation_revision"] == 1
    body = ClearAnnotationsInput(request_id=uuid4(), images=[{"image_id": image, "revision": 1}])
    assert annotations.clear_many(project.id, body) == {"cleared_ids": [image], "skipped": []}
    doc = annotations.get(project.id, image)
    assert (doc["revision"], doc["state"], doc["objects"]) == (2, "unannotated", [])
    assert annotations.clear_many(project.id, body)["cleared_ids"] == [image]
    assert annotations.get(project.id, image)["revision"] == 2
    with pytest.raises(BusinessError, match="其他页面"):
        annotations.save(project.id, image, values(category, revision=1))
    annotations.save(project.id, image, values(category, revision=2))
    outcome = annotations.clear_many(project.id, body)
    assert not outcome["cleared_ids"] and len(outcome["skipped"]) == 1
    assert annotations.get(project.id, image)["objects"]


def test_bulk_clear_negative_blank_archived_and_foreign_images(annotated):
    projects, project, data, annotations, image, _ = annotated
    annotations.save(
        project.id,
        image,
        AnnotationInput(revision=0, mutation_id=uuid4(), state="empty", objects=[]),
    )
    other = projects.create(ProjectInput(name="其他项目"))
    body = ClearAnnotationsInput(
        request_id=uuid4(),
        images=[{"image_id": image, "revision": 1}, {"image_id": uuid4(), "revision": 0}],
    )
    assert not annotations.clear_many(other.id, body)["cleared_ids"]
    outcome = annotations.clear_many(project.id, body)
    assert outcome["cleared_ids"] == [image] and len(outcome["skipped"]) == 1
    assert annotations.quality(project.id)["states"]["unannotated"] == 1
    # Even a blank image advances revision, invalidating drafts open elsewhere.
    blank = ClearAnnotationsInput(request_id=uuid4(), images=[{"image_id": image, "revision": 2}])
    assert annotations.clear_many(project.id, blank)["cleared_ids"] == [image]
    with data.db.connect(write=True) as connection:
        assert (
            connection.execute(
                "SELECT count(*) FROM image_references WHERE image_id=? AND owner_type='annotation'",
                (image,),
            ).fetchone()[0]
            == 0
        )
        connection.execute("UPDATE projects SET archived=1 WHERE id=?", (project.id,))
    with pytest.raises(BusinessError, match="归档"):
        annotations.clear_many(project.id, blank)


def test_bulk_clear_http_validation_and_success(annotated):
    projects, project, data, _, image, _ = annotated
    app = FastAPI()
    app.include_router(routes(projects, data))
    body = {"request_id": str(uuid4()), "images": [{"image_id": image, "revision": 0}]}
    with TestClient(app) as client:
        path = f"/api/projects/{project.id}/images/bulk-clear-annotations"
        assert client.post(path, json=body).json() == {"cleared_ids": [image], "skipped": []}
        for items in (
            [],
            body["images"] * 2,
            [{"image_id": image}],
            [{"image_id": image, "revision": -1}],
            [{"image_id": str(uuid4()), "revision": 0} for _ in range(201)],
        ):
            assert client.post(path, json=body | {"images": items}).status_code == 422
