"""Compare completed evaluations only when their frozen evaluation conditions agree."""

import json
import sqlite3
from typing import Literal

from ...infrastructure.database import Database
from ..projects.models import BusinessError
from ..training.service import task_summary
from .provenance import difference
from .service import Validations, summary

ComparisonFilter = Literal[
    "all", "fewer", "more", "equal", "tradeoff", "fp_less", "fn_more", "changed", "new_issues"
]


CategoryChange = Literal["fp_more", "fp_less", "fn_more", "fn_less"]

PAIRED_RESULTS = """ FROM validation_results c JOIN validation_results b ON b.image_id=c.image_id
                     WHERE c.run_id=? AND b.run_id=?"""
NEW_ISSUES = "(b.fp=0 AND b.fn=0 AND (c.fp>0 OR c.fn>0))"


def require_complete_pair(total: int, candidate: sqlite3.Row, baseline: sqlite3.Row) -> None:
    if total != candidate["total"] or total != baseline["total"]:
        raise BusinessError(409, "验证结果不完整或图片集合不一致，无法比较")


def comparison_card(row: sqlite3.Row) -> dict[str, object]:
    return {
        "image_id": row["image_id"],
        "filename": row["filename"],
        "candidate": {key: row[f"c_{key}"] for key in ("tp", "fp", "fn")},
        "baseline": {key: row[f"b_{key}"] for key in ("tp", "fp", "fn")},
    }


def category_images(
    connection: sqlite3.Connection,
    candidate_id: str,
    baseline_id: str,
    category: str,
    change: CategoryChange,
    page: int,
    page_size: int,
) -> tuple[list[sqlite3.Row], int]:
    # A missing category on one side means zero objects of that class in that image.
    field, direction = change.split("_")
    operator = ">" if direction == "more" else "<"
    counts = ", ".join(
        f"coalesce(json_extract({side}.result_json, :path || '.{key}'), 0) AS {side}_{key}"
        for side in ("c", "b")
        for key in ("fp", "fn", "tp")
    )
    query = f"""
        WITH pairs AS (
            SELECT c.image_id, json_extract(c.result_json, '$.filename') AS filename, {counts}
            FROM validation_results c JOIN validation_results b ON c.image_id=b.image_id
            WHERE c.run_id=:candidate AND b.run_id=:baseline
        )
    """
    predicate = f" FROM pairs WHERE c_{field} {operator} b_{field}"
    params = {
        "path": f'$.counts."{category}"',
        "candidate": candidate_id,
        "baseline": baseline_id,
        "limit": page_size,
        "offset": (page - 1) * page_size,
    }
    total = connection.execute(query + "SELECT count(*)" + predicate, params).fetchone()[0]
    rows = connection.execute(
        query
        + "SELECT *"
        + predicate
        + f" ORDER BY abs(c_{field} - b_{field}) DESC, image_id LIMIT :limit OFFSET :offset",
        params,
    ).fetchall()
    return rows, total


def incompatibility(
    candidate: sqlite3.Row, baseline: sqlite3.Row, *, thresholds: bool = False
) -> str:
    if candidate["id"] == baseline["id"]:
        return "请选择另一条验证记录"
    if any(
        row["state"] != "succeeded" or row["completed"] != row["total"]
        for row in (candidate, baseline)
    ):
        return "仅支持完整结束且成功的验证记录"
    if thresholds and candidate["model_id"] != baseline["model_id"]:
        return "阈值分析只能比较同一模型"
    if not thresholds and candidate["model_id"] == baseline["model_id"]:
        return "请选择不同的模型版本"
    if candidate["dataset_id"] != baseline["dataset_id"]:
        return "数据集版本不同，请使用同一版本重新验证"
    a, b = json.loads(candidate["options_json"]), json.loads(baseline["options_json"])
    for key, name in (
        ("split", "验证范围"),
        ("confidence", "置信度阈值"),
        ("match_iou", "匹配 IoU"),
        ("image_size", "输入尺寸"),
    ):
        if key == "confidence" and thresholds:
            continue
        if a[key] != b[key]:
            return f"{name}不同，请统一条件后重新验证"
    a_context, b_context = (
        json.loads(candidate["context_json"]),
        json.loads(baseline["context_json"]),
    )
    if {c["id"] for c in a_context["categories"]} != {c["id"] for c in b_context["categories"]}:
        return "模型包含的类别不同，不能直接比较总体指标"
    return difference(a_context, b_context, strict=thresholds)


def require_model_pair(
    connection: sqlite3.Connection, project_id: str, run_id: str, baseline_id: str
) -> tuple[sqlite3.Row, sqlite3.Row]:
    candidate = Validations.require(connection, project_id, run_id)
    baseline = Validations.require(connection, project_id, baseline_id)
    if reason := incompatibility(candidate, baseline):
        raise BusinessError(409, reason)
    paired = connection.execute(
        "SELECT count(*)" + PAIRED_RESULTS, (run_id, baseline_id)
    ).fetchone()[0]
    require_complete_pair(paired, candidate, baseline)
    return candidate, baseline


class Comparisons:
    def __init__(self, db: Database) -> None:
        self.db = db

    def candidates(self, project_id: str, run_id: str, page: int) -> dict[str, object]:
        with self.db.connect() as connection:
            candidate = Validations.require(connection, project_id, run_id)
            total = connection.execute(
                "SELECT count(*) FROM validation_runs WHERE project_id=? AND id<>?",
                (project_id, run_id),
            ).fetchone()[0]
            rows = connection.execute(
                """SELECT * FROM validation_runs WHERE project_id=? AND id<>?
                   ORDER BY id=coalesce(?, '') DESC,
                     id=coalesce((SELECT run_id FROM validation_baselines WHERE project_id=?), '') DESC,
                     created_at DESC,id LIMIT 20 OFFSET ?""",
                (
                    project_id,
                    run_id,
                    (json.loads(candidate["options_json"]).get("comparison_base_id") or "").replace(
                        "-", ""
                    ),
                    project_id,
                    (page - 1) * 20,
                ),
            )
            return {
                "items": [
                    summary(row) | {"reason": incompatibility(candidate, row)} for row in rows
                ],
                "total": total,
                "page": page,
                "page_size": 20,
            }

    def compare(
        self,
        project_id: str,
        run_id: str,
        baseline_id: str,
        page: int,
        kind: ComparisonFilter,
        page_size: int = 24,
        *,
        thresholds: bool = False,
        category: str | None = None,
        change: CategoryChange | None = None,
    ) -> dict[str, object]:
        with self.db.connect() as connection:
            candidate = Validations.require(connection, project_id, run_id)
            baseline = Validations.require(connection, project_id, baseline_id)
            if reason := incompatibility(candidate, baseline, thresholds=thresholds):
                raise BusinessError(409, reason)
            joined = PAIRED_RESULTS
            args = (run_id, baseline_id)
            counts = connection.execute(
                "SELECT count(*) AS total,coalesce(sum((c.fp<=b.fp AND c.fn<=b.fn AND (c.fp<b.fp OR c.fn<b.fn))),0) AS fewer,coalesce(sum((c.fp>=b.fp AND c.fn>=b.fn AND (c.fp>b.fp OR c.fn>b.fn))),0) AS more,coalesce(sum((c.fp=b.fp AND c.fn=b.fn)),0) AS equal,coalesce(sum((c.fp<b.fp AND c.fn>b.fn) OR (c.fp>b.fp AND c.fn<b.fn)),0) AS tradeoff,coalesce(sum(json_extract(c.result_json,'$.limit_reached') OR json_extract(b.result_json,'$.limit_reached')),0) AS limited,coalesce(sum(c.fp<b.fp),0) AS fp_less,coalesce(sum(c.fn>b.fn),0) AS fn_more,coalesce(sum(c.fp!=b.fp OR c.fn!=b.fn),0) AS changed"
                + f",count(*) FILTER (WHERE {NEW_ISSUES}) AS new_issues"
                + joined,
                args,
            ).fetchone()
            require_complete_pair(counts["total"], candidate, baseline)
            condition = {
                "all": "1",
                "new_issues": NEW_ISSUES,
                "fp_less": "c.fp<b.fp",
                "fn_more": "c.fn>b.fn",
                "changed": "(c.fp!=b.fp OR c.fn!=b.fn)",
                "tradeoff": "((c.fp<b.fp AND c.fn>b.fn) OR (c.fp>b.fp AND c.fn<b.fn))",
                "fewer": "(c.fp<=b.fp AND c.fn<=b.fn AND (c.fp<b.fp OR c.fn<b.fn))",
                "more": "(c.fp>=b.fp AND c.fn>=b.fn AND (c.fp>b.fp OR c.fn>b.fn))",
                "equal": "(c.fp=b.fp AND c.fn=b.fn)",
            }[kind]
            if (category is None) != (change is None) or (category and kind != "all"):
                raise BusinessError(422, "请选择类别和变化方向")
            if category is not None and change is not None:
                if category not in {
                    item["id"] for item in json.loads(candidate["context_json"])["categories"]
                }:
                    raise BusinessError(422, "验证记录中没有此类别")
                rows, image_total = category_images(
                    connection, run_id, baseline_id, category, change, page, page_size
                )
            else:
                image_total = counts["total" if kind == "all" else kind]
                rows = connection.execute(
                    "SELECT c.image_id,json_extract(c.result_json,'$.filename') AS filename,c.tp AS c_tp,c.fp AS c_fp,c.fn AS c_fn,b.tp AS b_tp,b.fp AS b_fp,b.fn AS b_fn"
                    + joined
                    + f" AND {condition} ORDER BY c.image_id LIMIT ? OFFSET ?",
                    (*args, page_size, (page - 1) * page_size),
                ).fetchall()
            items = [comparison_card(row) for row in rows]
            experiments = {}
            for label, run in (("candidate", candidate), ("baseline", baseline)):
                task = connection.execute(
                    "SELECT * FROM training_tasks WHERE id=? AND project_id=?",
                    (run["model_id"], project_id),
                ).fetchone()
                experiments[label] = task_summary(task) if task else None
            warnings = []
            if not json.loads(candidate["context_json"]).get("runtime"):
                warnings.append("历史报告未记录实际推理环境，此对比不能确认执行口径完全一致。")
            if counts["limited"]:
                warnings.append(f"有 {counts['limited']} 张图片达到预测数量上限，结果可能被截断。")
            for label, row in (("当前模型", candidate), ("基准模型", baseline)):
                warnings.extend(
                    f"{label}：{warning}" for warning in json.loads(row["context_json"])["warnings"]
                )
            return {
                "candidate": summary(candidate),
                "baseline": summary(baseline),
                "changes": dict(counts),
                "experiments": experiments,
                "warnings": warnings,
                "images": {
                    "items": items,
                    "total": image_total,
                    "page": page,
                    "page_size": page_size,
                },
            }
