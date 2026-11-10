"""Comparable evaluation conditions and revision-aware human review lifecycle."""

import json
from uuid import UUID, uuid4

import pytest
from ivistek_contracts.v1 import inference_pb2 as pb
from ivistek_platform.modules.annotations.service import AnnotationInput
from ivistek_platform.modules.datasets.models import DatasetOptions
from ivistek_platform.modules.projects.models import BusinessError, ProjectInput
from ivistek_platform.modules.validation.comparison import Comparisons
from ivistek_platform.modules.validation.reviews import ReviewAdd, Reviews, ReviewUpdate
from test_datasets import create
from test_training import finish, options
from test_validation import dataset as dataset_fixture
from test_validation import evaluation as evaluation_fixture
from test_validation import inference as inference_fixture
from test_validation import row
from test_validation import services as services_fixture
from test_validation import trainer as trainer_fixture
from test_validation import training as training_fixture

dataset, services, trainer, training = (
    dataset_fixture,
    services_fixture,
    trainer_fixture,
    training_fixture,
)
evaluation, inference = evaluation_fixture, inference_fixture


@pytest.fixture
def completed(evaluation):
    service, project, values, remote = evaluation
    run = service.create(project.id, values)
    service.evaluate(row(service, project, run["id"]))
    return service, project, values, run, remote


@pytest.fixture
def pair(completed, training, monkeypatch):
    service, project, values, baseline, remote = completed
    platform, trainer_remote, _, version = training
    task = platform.create(project.id, options(version))
    platform.reconcile(task["id"])
    finish(trainer_remote, task["id"], b"second-model")
    platform.reconcile(task["id"])
    calls = 0

    def predict(*args):
        nonlocal calls
        calls += 1
        detections = (
            [pb.Detection(class_index=0, confidence=0.9, x=0.1, y=0.2, width=0.3, height=0.4)]
            if calls == 1
            else [pb.Detection(class_index=0, confidence=0.9, x=0.7, y=0.7, width=0.1, height=0.1)]
            * 2
        )
        return pb.Prediction(names=["valve"], width=80, height=60, detections=detections)

    monkeypatch.setattr(remote.engine, "predict", predict)
    candidate = service.create(
        project.id,
        values.model_copy(
            update={"request_id": uuid4(), "model_id": UUID(task["id"]), "name": "新模型验证"}
        ),
    )
    service.evaluate(row(service, project, candidate["id"]))
    return service, project, baseline, candidate


def test_comparison_pairs_images_and_matches_categories_by_id(pair):
    service, project, baseline, candidate = pair
    comparisons = Comparisons(service.db)
    report = comparisons.compare(project.id, candidate["id"], baseline["id"], 1, "all")
    assert report["changes"] == {"total": 2, "fewer": 1, "more": 1, "equal": 0, "limited": 0}
    assert report["candidate"]["report"]["tp"] == 1
    assert report["candidate"]["report"]["fn"] == 1
    assert (
        comparisons.compare(project.id, candidate["id"], baseline["id"], 1, "more")["images"][
            "total"
        ]
        == 1
    )
    assert (
        comparisons.compare(project.id, candidate["id"], baseline["id"], 1, "fewer")["images"][
            "total"
        ]
        == 1
    )
    assert (
        comparisons.compare(project.id, candidate["id"], baseline["id"], 2, "all")["images"][
            "items"
        ]
        == []
    )
    assert comparisons.candidates(project.id, candidate["id"], 1)["items"][0]["reason"] == ""


@pytest.mark.parametrize(
    "key,value,reason",
    [
        ("confidence", 0.5, "置信度"),
        ("match_iou", 0.7, "匹配 IoU"),
        ("image_size", 320, "输入尺寸"),
        ("split", "test", "验证范围"),
    ],
)
def test_comparison_rejects_different_evaluation_settings(pair, key, value, reason):
    service, project, baseline, candidate = pair
    with service.db.connect(write=True) as connection:
        saved = row_options = json.loads(
            service.require(connection, project.id, baseline["id"])["options_json"]
        )
        row_options[key] = value
        connection.execute(
            "UPDATE validation_runs SET options_json=? WHERE id=?",
            (json.dumps(saved), baseline["id"]),
        )
    with pytest.raises(BusinessError, match=reason):
        Comparisons(service.db).compare(project.id, candidate["id"], baseline["id"], 1, "all")


def test_comparison_rejects_partial_missing_foreign_and_different_dataset(pair, dataset):
    service, project, baseline, candidate = pair
    comparisons = Comparisons(service.db)
    with pytest.raises(BusinessError, match="另一条"):
        comparisons.compare(project.id, candidate["id"], candidate["id"], 1, "all")
    projects = dataset[0]
    other = projects.create(ProjectInput(name="隔离项目"))
    with pytest.raises(BusinessError):
        comparisons.compare(other.id, candidate["id"], baseline["id"], 1, "all")
    service.state(baseline["id"], "failed")
    with pytest.raises(BusinessError, match="完整结束"):
        comparisons.compare(project.id, candidate["id"], baseline["id"], 1, "all")
    service.state(baseline["id"], "succeeded")
    version, _ = create(
        service.datasets, project.id, name="新数据版本", options=DatasetOptions(seed=43)
    )
    with service.db.connect(write=True) as connection:
        connection.execute(
            "UPDATE validation_runs SET dataset_id=? WHERE id=?", (version["id"], baseline["id"])
        )
    with pytest.raises(BusinessError, match="数据集版本"):
        comparisons.compare(project.id, candidate["id"], baseline["id"], 1, "all")
    with service.db.connect(write=True) as connection:
        connection.execute(
            "UPDATE validation_runs SET dataset_id=? WHERE id=?",
            (candidate["dataset_id"], baseline["id"]),
        )
        connection.execute(
            "DELETE FROM validation_results WHERE run_id=? AND image_id=(SELECT min(image_id) FROM validation_results WHERE run_id=?)",
            (baseline["id"], baseline["id"]),
        )
    with pytest.raises(BusinessError, match="不完整"):
        comparisons.compare(project.id, candidate["id"], baseline["id"], 1, "all")


def test_review_enqueue_idempotency_revision_conflicts_and_reopen(completed, dataset):
    service, project, values, run, _ = completed
    reviews = Reviews(service.db)
    with pytest.raises(BusinessError, match="没有可加入"):
        reviews.add(project.id, run["id"], ReviewAdd(kind="false_negative"))
    with pytest.raises(BusinessError, match="没有可加入"):
        reviews.add(project.id, run["id"], ReviewAdd(category=uuid4()))
    assert reviews.add(project.id, run["id"], ReviewAdd())["added"] == 2
    assert reviews.add(project.id, run["id"], ReviewAdd()) == {
        "added": 0,
        "existing": 2,
        "total": 2,
    }
    page = reviews.list(project.id, 1, "pending", run["id"], "")
    assert page["counts"] == {"total": 2, "pending": 2, "resolved": 0}
    image = page["items"][0]
    frozen = service.result(project.id, run["id"], image["id"])
    assert reviews.list(project.id, 1, "all", run["id"], "", image["id"])["page"] == 1
    assert reviews.list(project.id, 1, "all", run["id"], image["filename"])["total"] == 1
    update = ReviewUpdate(
        version=1, annotation_revision=1, status="confirmed", note="人工标注正确，重复检测"
    )
    with pytest.raises(BusinessError, match="尚未修改"):
        reviews.update(
            project.id, run["id"], image["id"], update.model_copy(update={"status": "corrected"})
        )
    result = reviews.update(project.id, run["id"], image["id"], update)
    assert result["review"]["status"] == "confirmed" and result["review"]["version"] == 2
    assert reviews.update(project.id, run["id"], image["id"], update) == result
    assert reviews.add(project.id, run["id"], ReviewAdd())["added"] == 0
    assert reviews.get(project.id, run["id"], image["id"])["review"]["status"] == "confirmed"
    with pytest.raises(BusinessError, match="复核记录已被更新"):
        reviews.update(
            project.id, run["id"], image["id"], update.model_copy(update={"note": "different"})
        )
    annotations = dataset[3]
    annotations.save(
        project.id,
        image["id"],
        AnnotationInput(revision=1, mutation_id=uuid4(), state="draft", objects=[]),
    )
    assert reviews.list(project.id, 1, "pending", run["id"], "")["total"] == 2
    assert reviews.get(project.id, run["id"], image["id"])["review"]["stale"]
    with pytest.raises(BusinessError, match="标注已发生变化"):
        reviews.update(project.id, run["id"], image["id"], update)
    with pytest.raises(BusinessError, match="保存目标标注"):
        reviews.update(
            project.id,
            run["id"],
            image["id"],
            ReviewUpdate(version=2, annotation_revision=2, status="corrected"),
        )
    annotations.save(
        project.id,
        image["id"],
        AnnotationInput(revision=2, mutation_id=uuid4(), state="empty", objects=[]),
    )
    resolved = reviews.update(
        project.id,
        run["id"],
        image["id"],
        ReviewUpdate(version=2, annotation_revision=3, status="corrected", note="已修正标注"),
    )
    assert resolved["review"]["status"] == "corrected"
    assert reviews.list(project.id, 1, "resolved", None, "")["total"] == 1
    assert service.result(project.id, run["id"], image["id"]) == frozen
    newer, _ = create(
        service.datasets,
        project.id,
        name="复核修正 V2",
        options=DatasetOptions(base_version_id=values.dataset_id),
    )
    snapshot = next(
        item
        for item in service.datasets.images(project.id, newer["id"], "", 1)["items"]
        if item["id"] == image["id"]
    )
    assert snapshot["state"] == "empty" and snapshot["objects"] == []


def test_reviews_archive_and_project_scope(completed, dataset):
    service, project, _, run, _ = completed
    projects = dataset[0]
    reviews = Reviews(service.db)
    reviews.add(project.id, run["id"], ReviewAdd())
    image = reviews.list(project.id, 1, "all", run["id"], "")["items"][0]
    other = projects.create(ProjectInput(name="外部项目"))
    for operation in (
        lambda: reviews.add(other.id, run["id"], ReviewAdd()),
        lambda: reviews.get(other.id, run["id"], image["id"]),
        lambda: reviews.list(other.id, 1, "all", run["id"], ""),
        lambda: reviews.update(
            other.id,
            run["id"],
            image["id"],
            ReviewUpdate(version=1, annotation_revision=1, status="confirmed"),
        ),
    ):
        with pytest.raises(BusinessError):
            operation()
    with service.db.connect(write=True) as connection:
        connection.execute("UPDATE projects SET archived=1 WHERE id=?", (project.id,))
    assert reviews.list(project.id, 1, "pending", run["id"], "")["total"] == 2
    with pytest.raises(BusinessError):
        reviews.add(project.id, run["id"], ReviewAdd())
    with pytest.raises(BusinessError):
        reviews.update(
            project.id,
            run["id"],
            image["id"],
            ReviewUpdate(version=1, annotation_revision=1, status="confirmed"),
        )
