"""Compare completed evaluations only when their frozen evaluation conditions agree."""

import json
import sqlite3
from typing import Literal

from ...infrastructure.database import Database
from ..projects.models import BusinessError
from .service import Validations, summary

ComparisonFilter = Literal["all", "fewer", "more", "equal"]


def incompatibility(candidate: sqlite3.Row, baseline: sqlite3.Row) -> str:
    if candidate["id"] == baseline["id"]:
        return "请选择另一条验证记录"
    if any(
        row["state"] != "succeeded" or row["completed"] != row["total"]
        for row in (candidate, baseline)
    ):
        return "仅支持完整结束且成功的验证记录"
    if candidate["model_id"] == baseline["model_id"]:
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
        if a[key] != b[key]:
            return f"{name}不同，请统一条件后重新验证"
    a_context, b_context = (
        json.loads(candidate["context_json"]),
        json.loads(baseline["context_json"]),
    )
    if {c["id"] for c in a_context["categories"]} != {c["id"] for c in b_context["categories"]}:
        return "模型包含的类别不同，不能直接比较总体指标"
    return ""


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
                "SELECT * FROM validation_runs WHERE project_id=? AND id<>? ORDER BY created_at DESC,id LIMIT 20 OFFSET ?",
                (project_id, run_id, (page - 1) * 20),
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
    ) -> dict[str, object]:
        with self.db.connect() as connection:
            candidate = Validations.require(connection, project_id, run_id)
            baseline = Validations.require(connection, project_id, baseline_id)
            if reason := incompatibility(candidate, baseline):
                raise BusinessError(409, reason)
            joined = " FROM validation_results c JOIN validation_results b ON b.image_id=c.image_id WHERE c.run_id=? AND b.run_id=?"
            args = (run_id, baseline_id)
            counts = connection.execute(
                "SELECT count(*) AS total,coalesce(sum(c.fp+c.fn<b.fp+b.fn),0) AS fewer,coalesce(sum(c.fp+c.fn>b.fp+b.fn),0) AS more,coalesce(sum(c.fp+c.fn=b.fp+b.fn),0) AS equal,coalesce(sum(json_extract(c.result_json,'$.limit_reached') OR json_extract(b.result_json,'$.limit_reached')),0) AS limited"
                + joined,
                args,
            ).fetchone()
            if counts["total"] != candidate["total"] or counts["total"] != baseline["total"]:
                raise BusinessError(409, "验证结果不完整或图片集合不一致，无法比较")
            condition = {
                "all": "1",
                "fewer": "c.fp+c.fn<b.fp+b.fn",
                "more": "c.fp+c.fn>b.fp+b.fn",
                "equal": "c.fp+c.fn=b.fp+b.fn",
            }[kind]
            rows = connection.execute(
                "SELECT c.image_id,json_extract(c.result_json,'$.filename') AS filename,c.tp AS c_tp,c.fp AS c_fp,c.fn AS c_fn,b.tp AS b_tp,b.fp AS b_fp,b.fn AS b_fn"
                + joined
                + f" AND {condition} ORDER BY c.image_id LIMIT ? OFFSET ?",
                (*args, page_size, (page - 1) * page_size),
            )
            items = [
                {
                    "image_id": row["image_id"],
                    "filename": row["filename"],
                    "candidate": {key: row[f"c_{key}"] for key in ("tp", "fp", "fn")},
                    "baseline": {key: row[f"b_{key}"] for key in ("tp", "fp", "fn")},
                }
                for row in rows
            ]
            warnings = []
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
                "warnings": warnings,
                "images": {
                    "items": items,
                    "total": counts["total" if kind == "all" else kind],
                    "page": page,
                    "page_size": page_size,
                },
            }
