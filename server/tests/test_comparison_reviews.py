"""Comparable evaluation conditions and revision-aware human review lifecycle."""

import json
from uuid import UUID, uuid4

import pytest
from ivistek_contracts.v1 import inference_pb2 as pb
from ivistek_platform.modules.annotations.service import AnnotationInput
from ivistek_platform.modules.datasets.models import DatasetCreate, DatasetOptions
from ivistek_platform.modules.projects.models import BusinessError, ProjectInput
from ivistek_platform.modules.validation.comparison import Comparisons
from ivistek_platform.modules.validation.review_comparison import reviewed_comparison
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
    assert report["changes"] == {
        "total": 2,
        "fewer": 1,
        "more": 1,
        "equal": 0,
        "tradeoff": 0,
        "limited": 0,
        "fp_less": 1,
        "fn_more": 1,
        "changed": 2,
        "new_issues": 0,
    }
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


def test_new_issues_filter_and_review_queue_share_exact_frozen_pairs(pair):
    service, project, baseline, candidate = pair
    current, previous = candidate["id"], baseline["id"]
    comparisons, reviews = Comparisons(service.db), Reviews(service.db)
    args = (project.id, current, previous)
    assert comparisons.compare(*args, 1, "new_issues")["images"]["total"] == 0
    ids = [item["image_id"] for item in comparisons.compare(*args, 1, "all")["images"]["items"]]
    with service.db.connect(write=True) as db:
        db.execute("UPDATE validation_results SET fp=0,fn=0 WHERE run_id=?", (previous,))
        db.execute("UPDATE validation_results SET fp=0,fn=1 WHERE run_id=?", (current,))
        db.execute(
            "UPDATE validation_results SET fp=2,fn=0 WHERE run_id=? AND image_id=?",
            (current, ids[0]),
        )
    pages = [comparisons.compare(*args, n, "new_issues", page_size=1) for n in (1, 2)]
    assert [p["images"]["items"][0]["image_id"] for p in pages] == ids
    assert all(p["changes"]["new_issues"] == p["images"]["total"] == 2 for p in pages)
    reviews.add(project.id, current, ReviewAdd(image_id=UUID(ids[0])))
    reviews.update(
        project.id,
        current,
        ids[0],
        ReviewUpdate(version=1, annotation_revision=1, status="confirmed"),
    )
    assert reviews.add_new_issues(*args) == {"added": 1, "existing": 1, "trashed": 0, "total": 2}
    assert reviews.add_new_issues(*args)["added"] == 0
    # Once the baseline also has an error on the second image, that review remains
    # in the run-wide queue but falls outside this comparison's filter.
    with service.db.connect(write=True) as db:
        db.execute(
            "UPDATE validation_results SET fp=1 WHERE run_id=? AND image_id=?", (previous, ids[1])
        )
    scoped = reviews.list(project.id, 1, "all", current, "", new_issues_baseline=previous)
    assert scoped["total"] == scoped["counts"]["confirmed"] == 1
    assert scoped["items"][0]["id"] == ids[0]
    assert reviews.list(project.id, 1, "all", current, "")["total"] == 2
    assert reviews.list(project.id, 1, "all", previous, "")["total"] == 0
    with pytest.raises(BusinessError):
        reviews.list(project.id, 1, "all", current, "", focus=ids[1], new_issues_baseline=previous)
    with service.db.connect(write=True) as db:
        db.execute("UPDATE images SET deleted_at='2026-12-01' WHERE id=?", (ids[0],))
    assert reviews.add_new_issues(*args) == {"added": 0, "existing": 0, "trashed": 1, "total": 1}
    assert (
        reviews.list(project.id, 1, "all", current, "", new_issues_baseline=previous)["total"] == 0
    )
    with pytest.raises(BusinessError):
        reviews.add_new_issues(uuid4().hex, current, previous)
    with pytest.raises(BusinessError):
        reviews.add_new_issues(project.id, current, current)
    with service.db.connect(write=True) as db:
        db.execute(
            "DELETE FROM validation_results WHERE run_id=? AND image_id=?", (previous, ids[0])
        )
    with pytest.raises(BusinessError, match="不完整"):
        reviews.add_new_issues(*args)
    with service.db.connect(write=True) as db:
        db.execute("UPDATE projects SET archived=1 WHERE id=?", (project.id,))
    with pytest.raises(BusinessError, match="归档"):
        reviews.add_new_issues(*args)


def test_category_drilldown_uses_per_image_class_counts(pair):
    service, project, baseline, candidate = pair
    comparison = Comparisons(service.db)
    args = (project.id, candidate["id"], baseline["id"])
    report = comparison.compare(*args, 1, "all")
    category = report["candidate"]["report"]["categories"][0]["id"]
    images = comparison.compare(*args, 1, "all", category=category, change="fn_more")["images"]
    assert images["total"] == 1
    item = images["items"][0]
    assert item["candidate"]["fn"] > item["baseline"]["fn"]
    assert (
        comparison.compare(*args, 2, "all", category=category, change="fn_more")["images"]["items"]
        == []
    )
    with pytest.raises(BusinessError):
        comparison.compare(*args, 1, "all", category=uuid4().hex, change="fp_less")


def test_confirmed_sample_outcomes_are_paginated_and_revision_aware(pair, dataset):
    service, project, baseline, candidate = pair
    args = (service.db, project.id, candidate["id"], baseline["id"])
    reviews = Reviews(service.db)
    reviews.add(project.id, baseline["id"], ReviewAdd())
    assert reviewed_comparison(*args, "all", 1, 24)["images"]["total"] == 0
    for image in reviews.list(project.id, 1, "pending", baseline["id"], "")["items"]:
        reviews.update(
            project.id,
            baseline["id"],
            image["id"],
            ReviewUpdate(version=1, annotation_revision=1, status="confirmed"),
        )
    result = reviewed_comparison(*args, "all", 1, 1)
    assert result["counts"] == {"clear": 1, "worse": 1, "equal": 0, "improved": 0, "mixed": 0}
    assert result["images"]["total"] == 2 and len(result["images"]["items"]) == 1
    assert reviewed_comparison(*args, "all", 2, 1)["images"]["items"] != result["images"]["items"]
    remaining = reviewed_comparison(*args, "remaining", 1, 24)["images"]["items"]
    assert len(remaining) == 1 and remaining[0]["outcome"] == "worse"
    target = remaining[0]["image_id"]
    with service.db.connect(write=True) as db:
        db.execute(
            "UPDATE validation_results SET fp=0,fn=1 WHERE run_id=? AND image_id=?",
            (candidate["id"], target),
        )
    assert reviewed_comparison(*args, "mixed", 1, 24)["images"]["total"] == 1
    dataset[3].save(
        project.id,
        target,
        AnnotationInput(revision=1, mutation_id=uuid4(), state="empty", objects=[]),
    )
    assert reviewed_comparison(*args, "remaining", 1, 24)["images"]["total"] == 0
    reviews.update(
        project.id,
        baseline["id"],
        target,
        ReviewUpdate(version=2, annotation_revision=2, status="corrected"),
    )
    assert reviewed_comparison(*args, "all", 1, 24)["counts"]["clear"] == 1
    assert reviewed_comparison(*args, "all", 1, 24)["images"]["total"] == 1
    with pytest.raises(BusinessError):
        reviewed_comparison(service.db, uuid4().hex, candidate["id"], baseline["id"], "all", 1, 24)
    with service.db.connect(write=True) as db:
        db.execute(
            "DELETE FROM validation_results WHERE run_id=? AND image_id=?",
            (candidate["id"], target),
        )
    with pytest.raises(BusinessError, match="不完整"):
        reviewed_comparison(*args, "all", 1, 24)


def test_confirmed_lineage_uses_evaluated_labels_and_paired_run_metrics(pair, completed, dataset):
    service, project, original, candidate = pair
    reviews = Reviews(service.db)
    reviews.add(project.id, original["id"], ReviewAdd())
    images = reviews.list(project.id, 1, "all", original["id"], "")["items"]
    target = images[0]["id"]
    annotations = dataset[3]
    initial = annotations.get(project.id, target)["objects"]
    annotations.save(
        project.id,
        target,
        AnnotationInput(revision=1, mutation_id=uuid4(), state="empty", objects=[]),
    )
    base = DatasetOptions(base_version_id=UUID(original["dataset_id"]))
    derived = service.datasets.create(
        project.id,
        DatasetCreate(
            **base.model_dump(),
            source_validation_id=UUID(original["id"]),
            name="迭代对比",
            request_id=uuid4(),
            fingerprint=service.datasets.preview(project.id, base)["fingerprint"],
        ),
    )
    annotations.save(
        project.id,
        target,
        AnnotationInput(revision=2, mutation_id=uuid4(), state="completed", objects=initial),
    )
    for image in images:
        reviews.update(
            project.id,
            original["id"],
            image["id"],
            ReviewUpdate(
                version=1,
                annotation_revision=3 if image["id"] == target else 1,
                status="confirmed",
            ),
        )
    runs = []
    for model in (original["model_id"], candidate["model_id"]):
        run = service.create(
            project.id,
            completed[2].model_copy(
                update={
                    "dataset_id": UUID(derived["id"]),
                    "request_id": uuid4(),
                    "model_id": UUID(model),
                }
            ),
        )
        service.evaluate(row(service, project, run["id"]))
        runs.append(run["id"])
    with service.db.connect(write=True) as db:
        db.execute("UPDATE validation_results SET fp=2,fn=2 WHERE run_id=?", (runs[0],))
        db.execute("UPDATE validation_results SET fp=2,fn=1 WHERE run_id=?", (runs[1],))
    result = reviewed_comparison(service.db, project.id, runs[1], runs[0], "all", 1, 24)
    assert {r["id"] for r in result["sources"]} == {runs[0], original["id"]}
    assert result["excluded"] == 1 and result["images"]["total"] == 1
    kept = result["images"]["items"][0]
    assert kept["image_id"] != target and kept["outcome"] == "improved"
    assert kept["baseline"]["fp"] == 2 and kept["baseline"]["fn"] == 2
    reviews.add(project.id, runs[0], ReviewAdd())
    reviews.update(
        project.id,
        runs[0],
        kept["image_id"],
        ReviewUpdate(version=1, annotation_revision=1, status="confirmed"),
    )
    assert (
        reviewed_comparison(service.db, project.id, runs[1], runs[0], "all", 1, 24)["images"][
            "total"
        ]
        == 1
    )

    # Evaluate both models on the original split. Only the training version links to
    # the earlier review now, and a fresh evaluation of the old model has no reviews.
    rerun = service.create(project.id, completed[2].model_copy(update={"request_id": uuid4()}))
    service.evaluate(row(service, project, rerun["id"]))
    args = (service.db, project.id, candidate["id"], rerun["id"], "all", 1, 24)
    assert reviewed_comparison(*args)["images"]["total"] == 0
    with service.db.connect(write=True) as db:
        db.execute(
            "UPDATE model_versions SET dataset_id=? WHERE id=?",
            (derived["id"], candidate["model_id"]),
        )
    linked = reviewed_comparison(*args)
    assert linked["images"]["total"] == 2 and linked["excluded"] == 0
    assert {r["id"] for r in linked["sources"]} == {rerun["id"], original["id"]}


def test_same_condition_run_prefers_its_source_over_project_baseline(pair, completed):
    from ivistek_platform.modules.validation.baseline import Baselines, BaselineUpdate

    service, project, baseline, candidate = pair
    later = service.create(project.id, completed[2].model_copy(update={"request_id": uuid4()}))
    service.evaluate(row(service, project, later["id"]))
    Baselines(service.db).set(project.id, BaselineUpdate(run_id=later["id"]))
    compared = service.create(
        project.id,
        completed[2].model_copy(
            update={
                "request_id": uuid4(),
                "model_id": UUID(candidate["model_id"]),
                "comparison_base_id": UUID(baseline["id"]),
            }
        ),
    )
    items = Comparisons(service.db).candidates(project.id, compared["id"], 1)["items"]
    assert [item["id"] for item in items[:2]] == [baseline["id"], later["id"]]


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
    assert page["counts"] == {
        "total": 2,
        "pending": 2,
        "resolved": 0,
        "confirmed": 0,
        "corrected": 0,
    }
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


def test_review_iteration_three_reviewed_one_label_edit(evaluation, dataset):
    service, project, values, _ = evaluation
    _, _, _, annotations, datasets, _, ids, _ = dataset
    base, _ = create(
        datasets, project.id, "三张验证图片", DatasetOptions(train_percent=70, val_percent=30)
    )
    run = service.create(project.id, values.model_copy(update={"dataset_id": UUID(base["id"])}))
    service.evaluate(row(service, project, run["id"]))
    reviews = Reviews(service.db)
    assert reviews.add(project.id, run["id"], ReviewAdd())["added"] == 3
    reviewed = [item["id"] for item in reviews.list(project.id, 1, "all", run["id"], "")["items"]]
    for index, identifier in enumerate(reviewed):
        boxes = annotations.get(project.id, identifier)["objects"]
        if index == 0:
            boxes[0]["x"] = 0.4
        annotations.save(
            project.id,
            identifier,
            AnnotationInput(
                revision=1,
                mutation_id=uuid4(),
                state="completed",
                objects=boxes,
            ),
        )
        update = ReviewUpdate(version=1, annotation_revision=2, status="corrected")
        if index == 0:
            with pytest.raises(BusinessError, match="与来源快照不同"):
                reviews.update(
                    project.id,
                    run["id"],
                    identifier,
                    update.model_copy(update={"status": "confirmed"}),
                )
        if index:
            with pytest.raises(BusinessError, match="尚未修改"):
                reviews.update(project.id, run["id"], identifier, update)
            update = update.model_copy(update={"status": "confirmed"})
        reviews.update(project.id, run["id"], identifier, update)
    assert reviews.list(project.id, 1, "confirmed", run["id"], "")["total"] == 2
    assert reviews.list(project.id, 1, "corrected", run["id"], "")["total"] == 1
    options = DatasetOptions(base_version_id=base["id"])
    preview = datasets.preview(project.id, options, run["id"])
    assert preview["report"]["changes"]["changed"] == 1
    rows = preview["review_images"]
    assert len(rows) == 3
    assert [r["id"] for r in rows if r["change"] == "changed"] == reviewed[:1]
    assert all(r["before_split"] == r["after_split"] == "val" for r in rows)
    detail = datasets.preview(project.id, options, run["id"], reviewed[0], preview["fingerprint"])[
        "detail"
    ]
    assert detail["before"]["objects"][0]["x"] == 0.1
    assert detail["after"]["objects"][0]["x"] == 0.4
    other = next(identifier for identifier in ids if identifier not in reviewed)
    annotations.save(
        project.id,
        other,
        AnnotationInput(revision=1, mutation_id=uuid4(), state="empty", objects=[]),
    )
    with pytest.raises(BusinessError, match="重新检查"):
        datasets.preview(project.id, options, run["id"], reviewed[0], preview["fingerprint"])
    other_rows = [
        r
        for r in datasets.preview(project.id, options, run["id"])["review_images"]
        if r["status"] is None
    ]
    assert [(r["id"], r["change"], r["after_split"]) for r in other_rows] == [
        (other, "changed", "train")
    ]
    values_to_create = DatasetCreate(
        base_version_id=options.base_version_id,
        source_validation_id=UUID(run["id"]),
        fingerprint=datasets.preview(project.id, options)["fingerprint"],
        request_id=uuid4(),
        name="复核后训练",
    )
    with pytest.raises(BusinessError, match="来源验证的数据集"):
        datasets.create(
            project.id, values_to_create.model_copy(update={"base_version_id": values.dataset_id})
        )
    with pytest.raises(BusinessError, match="来源验证不存在"):
        datasets.create(
            project.id, values_to_create.model_copy(update={"source_validation_id": uuid4()})
        )
    version = datasets.create(project.id, values_to_create)
    assert datasets.create(project.id, values_to_create) == version
    assert datasets.get(project.id, version["id"])["source_validation_id"] == run["id"]
    assert datasets.get(project.id, base["id"])["source_validation_id"] is None
    with pytest.raises(BusinessError, match="来源验证的数据集"):
        datasets.preview(project.id, DatasetOptions(base_version_id=values.dataset_id), run["id"])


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


def test_tradeoff_is_not_counted_as_equal_even_when_total_error_is_equal(pair):
    service, project, baseline, candidate = pair
    with service.db.connect(write=True) as connection:
        connection.execute(
            "UPDATE validation_results SET fp=1,fn=0 WHERE run_id=?", (baseline["id"],)
        )
        connection.execute(
            "UPDATE validation_results SET fp=0,fn=1 WHERE run_id=?", (candidate["id"],)
        )
    report = Comparisons(service.db).compare(
        project.id, candidate["id"], baseline["id"], 1, "tradeoff"
    )
    assert report["changes"]["tradeoff"] == 2
    assert report["changes"]["equal"] == 0
    assert report["images"]["total"] == 2


def test_baseline_is_project_scoped_complete_and_concurrency_checked(pair, dataset):
    from ivistek_platform.modules.validation.baseline import Baselines, BaselineUpdate

    service, project, baseline, candidate = pair
    baselines = Baselines(service.db)
    assert baselines.get(project.id) == {"run": None}
    first = BaselineUpdate(run_id=baseline["id"])
    assert baselines.set(project.id, first)["run"]["id"] == baseline["id"]
    assert baselines.set(project.id, first)["run"]["id"] == baseline["id"]
    with pytest.raises(BusinessError, match="其他页面"):
        baselines.set(project.id, BaselineUpdate(run_id=candidate["id"]))
    baselines.set(
        project.id, BaselineUpdate(run_id=candidate["id"], expected_run_id=baseline["id"])
    )
    other = dataset[0].create(ProjectInput(name="其他项目基准"))
    with pytest.raises(BusinessError):
        baselines.set(other.id, first)
    service.state(baseline["id"], "failed")
    with pytest.raises(BusinessError, match="完整"):
        baselines.set(project.id, first)
    with service.db.connect(write=True) as connection:
        connection.execute("UPDATE projects SET archived=1 WHERE id=?", (project.id,))
    with pytest.raises(BusinessError):
        baselines.set(project.id, BaselineUpdate(run_id=candidate["id"]))


def test_comparison_creation_locks_conditions_server_side(completed):
    service, project, values, baseline, _ = completed
    fresh = values.model_copy(
        update={"request_id": uuid4(), "comparison_base_id": UUID(baseline["id"])}
    )
    run = service.create(project.id, fresh)
    assert run["options"]["comparison_base_id"] == str(UUID(baseline["id"]))
    assert service.create(project.id, fresh)["id"] == run["id"]
    with pytest.raises(BusinessError, match="同条件"):
        service.create(
            project.id, fresh.model_copy(update={"request_id": uuid4(), "confidence": 0.7})
        )
