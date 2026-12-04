"""Dataset snapshots, stable grouped splits, integrity and training export."""

import hashlib
import io
import json
import zipfile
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
from ivistek_platform.modules.datasets.export import DatasetExport
from ivistek_platform.modules.datasets.models import DatasetCreate, DatasetOptions
from ivistek_platform.modules.datasets.routes import dataset_routes
from ivistek_platform.modules.datasets.service import Datasets
from ivistek_platform.modules.projects.models import BusinessError, CategoryInput, ProjectInput
from PIL import Image
from pydantic import ValidationError
from test_projects_data import add_file, drain, png
from test_projects_data import services as project_fixture

services = project_fixture


@pytest.fixture
def dataset(services):
    projects, project, data = services
    category = projects.save_category(
        project.id, CategoryInput(name="valve", description="阀体", color="#3468db")
    )
    batch = data.create_batch(project.id, "首批数据")
    identifiers = [
        add_file(data, project.id, batch["id"], png((n * 20, 100, 170)), filename=f"part-{n}.png")
        for n in range(10)
    ]
    data.submit(project.id, batch["id"])
    drain(data)
    annotations = Annotations(data.db)
    for identifier in identifiers:
        annotations.save(
            project.id,
            identifier,
            AnnotationInput(
                revision=0,
                mutation_id=uuid4(),
                state="completed",
                objects=[
                    Box(id=uuid4(), category_id=category.id, x=0.1, y=0.2, width=0.3, height=0.4)
                ],
            ),
        )
    datasets = Datasets(data.db, data.files)
    return projects, project, data, annotations, datasets, category, identifiers, batch


def create(datasets, project_id, name="V1", options=None):
    options = options or DatasetOptions()
    check = datasets.preview(project_id, options)
    assert not check["report"]["errors"], check
    values = DatasetCreate(
        **options.model_dump(), name=name, fingerprint=check["fingerprint"], request_id=uuid4()
    )
    return datasets.create(project_id, values), values


def test_bulk_clear_keeps_frozen_dataset_and_references(dataset):
    _, project, data, annotations, datasets, _, ids, _ = dataset
    version, _ = create(datasets, project.id)
    before = datasets.images(project.id, version["id"], "", 1)
    request = ClearAnnotationsInput(
        request_id=uuid4(), images=[{"image_id": identifier, "revision": 1} for identifier in ids]
    )
    assert annotations.clear_many(project.id, request)["cleared_ids"] == ids
    assert annotations.quality(project.id)["states"]["unannotated"] == len(ids)
    assert datasets.images(project.id, version["id"], "", 1) == before
    data.delete_image(project.id, ids[0])
    assert data.files.original(ids[0]).exists()


def test_snapshot_and_yolo_export_survive_live_annotation_and_class_edits(dataset):
    projects, project, data, annotations, datasets, category, ids, _ = dataset
    version, _ = create(datasets, project.id)
    assert version["report"]["splits"] == {"train": 8, "val": 2, "test": 0}
    snapshots = datasets.images(project.id, version["id"], "", 1)["items"]
    annotations.save(
        project.id,
        ids[0],
        AnnotationInput(revision=1, mutation_id=uuid4(), state="empty", objects=[]),
    )
    projects.save_category(
        project.id, CategoryInput(name="A01", description="新说明", color="#000000"), category.id
    )
    assert datasets.images(project.id, version["id"], "", 1)["items"] == snapshots
    assert datasets.get(project.id, version["id"])["report"]["categories"][0]["name"] == "valve"
    with (
        DatasetExport(datasets).build(project.id, version["id"]) as archive,
        zipfile.ZipFile(archive) as zipped,
    ):
        assert '0: "valve"' in zipped.read("data.yaml").decode()
        manifest = json.loads(zipped.read("manifest.json"))
        assert len(manifest["images"]) == 10
        assert len([name for name in zipped.namelist() if name.startswith("labels/")]) == 10
        labels = (
            zipped.read(next(name for name in zipped.namelist() if name.startswith("labels/")))
            .decode()
            .split()
        )
        assert labels == ["0", "0.2500000000", "0.4000000000", "0.3000000000", "0.4000000000"]
        with Image.open(
            io.BytesIO(
                zipped.read(next(name for name in zipped.namelist() if name.startswith("images/")))
            )
        ) as exported:
            assert exported.size == (80, 60)
    annotations.save(
        project.id,
        ids[0],
        AnnotationInput(revision=2, mutation_id=uuid4(), state="unannotated", objects=[]),
    )
    data.delete_image(project.id, ids[0])
    assert data.files.original(ids[0]).exists()


def test_preview_staleness_and_request_replay_are_atomic(dataset):
    projects, project, _, _, datasets, category, _, _ = dataset
    check = datasets.preview(project.id, DatasetOptions())
    values = DatasetCreate(name="V1", fingerprint=check["fingerprint"], request_id=uuid4())
    projects.save_category(
        project.id,
        CategoryInput(name="valve", description="更改描述", color="#3468db"),
        category.id,
    )
    with pytest.raises(BusinessError, match="已变化"):
        datasets.create(project.id, values)
    assert datasets.list(project.id)["total"] == 0
    version, request = create(datasets, project.id)
    projects.save_category(
        project.id,
        CategoryInput(name="valve", description="再次修改", color="#3468db"),
        category.id,
    )
    assert datasets.create(project.id, request)["id"] == version["id"]
    with pytest.raises(BusinessError):
        datasets.create(project.id, request.model_copy(update={"name": "另一名称"}))
    with pytest.raises(BusinessError, match="名称已存在"):
        create(datasets, project.id)


def test_concurrent_creation_same_request_only_commits_once(dataset):
    _, project, _, _, datasets, _, _, _ = dataset
    check = datasets.preview(project.id, DatasetOptions())
    values = DatasetCreate(name="V1", fingerprint=check["fingerprint"], request_id=uuid4())
    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(lambda _: datasets.create(project.id, values), range(3)))
    assert len({result["id"] for result in results}) == 1
    assert datasets.list(project.id)["total"] == 1


def test_iteration_keeps_splits_and_indices_new_sources_extend_training(dataset):
    projects, project, data, annotations, datasets, category, _, _ = dataset
    base, _ = create(datasets, project.id)
    old = {
        item["id"]: item["split"]
        for item in datasets.images(project.id, base["id"], "", 1)["items"]
    }
    new_category = projects.save_category(project.id, CategoryInput(name="seal", color="#112233"))
    batch = data.create_batch(project.id, "增量数据")
    image = add_file(data, project.id, batch["id"], png((2, 3, 4)))
    data.submit(project.id, batch["id"])
    drain(data)
    annotations.save(
        project.id,
        image,
        AnnotationInput(
            revision=0,
            mutation_id=uuid4(),
            state="completed",
            objects=[
                Box(id=uuid4(), category_id=new_category.id, x=0.2, y=0.2, width=0.5, height=0.5)
            ],
        ),
    )
    version, _ = create(
        datasets,
        project.id,
        "V2",
        DatasetOptions(base_version_id=base["id"], batch_ids=[batch["id"]]),
    )
    current = {
        item["id"]: item["split"]
        for item in datasets.images(project.id, version["id"], "", 1)["items"]
    }
    assert all(current[identifier] == split for identifier, split in old.items())
    assert current[image] == "train"
    assert version["report"]["changes"]["added"] == 1
    assert [item["id"] for item in version["report"]["categories"]] == [
        category.id,
        new_category.id,
    ]
    with pytest.raises(BusinessError, match="其他版本"):
        datasets.delete(project.id, base["id"])
    datasets.delete(project.id, version["id"])
    datasets.delete(project.id, base["id"])


def test_same_video_hash_never_crosses_splits_even_across_batches(dataset):
    _, project, data, _, datasets, _, ids, batch = dataset
    # Reproduce provenance of two imports from the same source video.
    second = data.create_batch(project.id, "重复视频片段")
    data.cancel(project.id, second["id"])
    sha = hashlib.sha256(b"source-video").hexdigest()
    with data.db.connect(write=True) as connection:
        for batch_id in (batch["id"], second["id"]):
            connection.execute(
                "INSERT INTO video_imports(batch_id,interval_seconds,start_seconds,filename,sha256,status) VALUES (?,1,0,'source.mp4',?,'completed')",
                (batch_id, sha),
            )
        connection.execute("UPDATE images SET batch_id=? WHERE id=?", (second["id"], ids[1]))
        for index, identifier in enumerate(ids[:2]):
            connection.execute("INSERT INTO video_frames VALUES (?,?)", (identifier, index))
    version, _ = create(datasets, project.id)
    assigned = {
        item["id"]: item["split"]
        for item in datasets.images(project.id, version["id"], "", 1)["items"]
    }
    assert assigned[ids[0]] == assigned[ids[1]]
    with data.db.connect(write=True) as connection:
        for index, identifier in enumerate(ids[2:]):
            connection.execute("INSERT INTO video_frames VALUES (?,?)", (identifier, index + 2))
    report = datasets.preview(project.id, DatasetOptions())["report"]
    assert any("验证集为空" in item for item in report["errors"])


def test_legacy_draft_migration_preserves_boxes_and_frozen_dataset(dataset):
    _, project, data, annotations, datasets, _, ids, _ = dataset
    version, _ = create(datasets, project.id)
    with data.db.connect(write=True) as connection:
        snapshots = list(
            connection.execute("SELECT snapshot_json FROM dataset_images ORDER BY image_id")
        )
        before = annotations.document(connection, ids[0])
        connection.execute("UPDATE annotations SET state='draft' WHERE image_id IN (?,?)", ids[:2])
        connection.execute("DELETE FROM annotation_boxes WHERE image_id=?", (ids[1],))
        connection.execute("DELETE FROM schema_migrations WHERE version=17")
    data.db.migrate()
    data.db.migrate()
    assert annotations.get(project.id, ids[0]) == before
    assert annotations.get(project.id, ids[1])["state"] == "unannotated"
    assert annotations.quality(project.id)["states"] == {
        "completed": 9,
        "unannotated": 1,
        "empty": 0,
    }
    with data.db.connect() as connection:
        assert (
            list(connection.execute("SELECT snapshot_json FROM dataset_images ORDER BY image_id"))
            == snapshots
        )
        owners = {
            row[0]
            for row in connection.execute(
                "SELECT owner_type FROM image_references WHERE image_id=?", (ids[1],)
            )
        }
        assert "annotation" not in owners
        assert owners  # The frozen dataset still protects this image.
    assert datasets.images(project.id, version["id"], "", 1)["total"] == 10
    assert datasets.preview(project.id, DatasetOptions())["report"]["excluded"] == 1


def test_checks_incomplete_missing_sources_and_export_integrity(dataset):
    _, project, data, annotations, datasets, _, ids, _ = dataset
    annotations.save(
        project.id,
        ids[0],
        AnnotationInput(revision=1, mutation_id=uuid4(), state="draft", objects=[]),
    )
    check = datasets.preview(project.id, DatasetOptions())
    assert check["report"]["excluded"] == 1 and check["report"]["total"] == 9
    version, _ = create(datasets, project.id)
    path = data.files.original(ids[1])
    original = path.read_bytes()
    path.write_bytes(b"X" * len(original))
    with pytest.raises(BusinessError, match="校验失败"):
        DatasetExport(datasets).build(project.id, version["id"])
    path.unlink()
    assert any(
        "原图缺失" in item
        for item in datasets.preview(project.id, DatasetOptions())["report"]["errors"]
    )


def test_versions_protect_categories_and_scope_and_archive(dataset):
    projects, project, data, annotations, datasets, category, ids, _ = dataset
    version, _ = create(datasets, project.id)
    for identifier in ids:
        annotations.save(
            project.id,
            identifier,
            AnnotationInput(revision=1, mutation_id=uuid4(), state="unannotated", objects=[]),
        )
    with pytest.raises(BusinessError, match="数据集版本"):
        projects.delete_category(project.id, category.id)
    report = datasets.preview(project.id, DatasetOptions(base_version_id=version["id"]))["report"]
    assert any("基础版本" in error for error in report["errors"])
    other = projects.create(ProjectInput(name="其他项目"))
    for action in (
        lambda: datasets.get(other.id, version["id"]),
        lambda: datasets.delete(other.id, version["id"]),
        lambda: datasets.preview(other.id, DatasetOptions(base_version_id=version["id"])),
    ):
        with pytest.raises(BusinessError):
            action()
    projects.archive(project.id, True)
    with pytest.raises(BusinessError):
        datasets.delete(project.id, version["id"])
    assert datasets.get(project.id, version["id"])["report"]["total"] == 10
    projects.archive(project.id, False)
    datasets.delete(project.id, version["id"])
    projects.delete_category(project.id, category.id)
    data.delete_image(project.id, ids[0])


@pytest.mark.parametrize(
    "values",
    [
        {"train_percent": 90},
        {"val_percent": 0, "train_percent": 100},
        {"seed": -1},
        {"batch_ids": ["bad-id"]},
        {"unknown": True},
    ],
)
def test_invalid_dataset_options_are_rejected(values):
    with pytest.raises(ValidationError):
        DatasetOptions(**values)


def test_http_version_lifecycle_and_download(dataset):
    _, project, _, _, datasets, _, _, _ = dataset
    app = FastAPI()
    app.include_router(dataset_routes(datasets))
    base = f"/api/projects/{project.id}/datasets"
    with TestClient(app) as client:
        preview = client.post(f"{base}/preview", json={}).json()
        response = client.post(
            base,
            json={
                "name": "HTTP V1",
                "fingerprint": preview["fingerprint"],
                "request_id": str(uuid4()),
            },
        )
        assert response.status_code == 201
        identifier = response.json()["id"]
        assert client.get(base).json()["total"] == 1
        assert client.get(f"{base}/{identifier}/images?split=val").json()["total"] == 2
        download = client.get(f"{base}/{identifier}/export")
        assert download.status_code == 200 and download.headers["content-type"] == "application/zip"
        with zipfile.ZipFile(io.BytesIO(download.content)) as archive:
            assert "data.yaml" in archive.namelist()
        assert client.delete(f"{base}/{identifier}").status_code == 204


def test_export_empty_labels_orientation_and_failure_releases_slot(dataset):
    _, project, data, annotations, datasets, _, ids, _ = dataset
    annotations.save(
        project.id,
        ids[0],
        AnnotationInput(revision=1, mutation_id=uuid4(), state="empty", objects=[]),
    )
    batch = data.create_batch(project.id, "手机竖屏")
    output = io.BytesIO()
    with Image.new("RGB", (60, 80), (1, 8, 20)) as image:
        exif = image.getexif()
        exif[274] = 6
        image.save(output, format="JPEG", exif=exif)
    oriented_id = add_file(data, project.id, batch["id"], output.getvalue(), filename="phone.jpg")
    data.submit(project.id, batch["id"])
    drain(data)
    annotations.save(
        project.id,
        oriented_id,
        AnnotationInput(revision=0, mutation_id=uuid4(), state="empty", objects=[]),
    )
    version, _ = create(datasets, project.id)
    exporter = DatasetExport(datasets)
    path = data.files.original(ids[1])
    original = path.read_bytes()
    path.write_bytes(b"broken")
    with pytest.raises(BusinessError):
        exporter.build(project.id, version["id"])
    path.write_bytes(original)
    with exporter.build(project.id, version["id"]) as archive, zipfile.ZipFile(archive) as zipped:
        assert (
            zipped.read(next(name for name in zipped.namelist() if name.endswith(ids[0] + ".txt")))
            == b""
        )
        with Image.open(
            io.BytesIO(
                zipped.read(
                    next(name for name in zipped.namelist() if name.endswith(oriented_id + ".png"))
                )
            )
        ) as exported:
            assert exported.size == (80, 60)
        assert "path:" not in zipped.read("data.yaml").decode()


def test_export_preserves_normal_rgb_jpeg_bytes_and_reports_progress(dataset):
    _, project, data, annotations, datasets, _, _, _ = dataset
    batch = data.create_batch(project.id, "JPEG")
    output = io.BytesIO()
    with Image.new("RGB", (80, 60), (20, 40, 60)) as image:
        image.save(output, format="JPEG")
    content = output.getvalue()
    identifier = add_file(data, project.id, batch["id"], content, filename="normal.jpg")
    data.submit(project.id, batch["id"])
    drain(data)
    annotations.save(
        project.id,
        identifier,
        AnnotationInput(revision=0, mutation_id=uuid4(), state="empty", objects=[]),
    )
    version, _ = create(datasets, project.id)
    progress = []
    with (
        DatasetExport(datasets).build(
            project.id, version["id"], progress=lambda done, total: progress.append((done, total))
        ) as archive,
        zipfile.ZipFile(archive) as zipped,
    ):
        name = next(name for name in zipped.namelist() if name.endswith(identifier + ".jpg"))
        assert zipped.read(name) == content
        assert not any(name.endswith(identifier + ".png") for name in zipped.namelist())
    assert progress[0][0] == 0
    assert progress[-1][0] == progress[-1][1]


def test_iteration_reports_evaluation_corrections_and_keeps_existing_members(dataset):
    _, project, _, annotations, datasets, _, _, _ = dataset
    version, _ = create(datasets, project.id)
    evaluation = datasets.images(project.id, version["id"], "val", 1)["items"][0]
    annotations.save(
        project.id,
        evaluation["id"],
        AnnotationInput(revision=1, mutation_id=uuid4(), state="empty", objects=[]),
    )
    result, _ = create(datasets, project.id, "V2", DatasetOptions(base_version_id=version["id"]))
    assert result["report"]["changes"]["evaluation_changed"] == 1
    assert any("评估输入" in warning for warning in result["report"]["warnings"])
    assert datasets.images(project.id, version["id"], "val", 1)["items"][0]["objects"]
    restarted = Datasets(datasets.db, datasets.files)
    assert restarted.get(project.id, result["id"]) == result
