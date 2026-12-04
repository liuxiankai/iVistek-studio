"""Threshold experiments reuse durable validation tasks, never mutate old predictions."""

import json
from uuid import UUID, uuid5

from pydantic import Field

from ..projects.models import BusinessError, Input
from .comparison import ComparisonFilter, Comparisons, incompatibility
from .models import ValidationCreate
from .service import Validations, summary


class ThresholdRequest(Input):
    request_id: UUID
    confidence: float = Field(ge=0.001, le=1, allow_inf_nan=False)


class SweepRequest(Input):
    request_id: UUID


class Thresholds:
    def __init__(self, validations: Validations) -> None:
        self.validations = validations

    def create(
        self, project_id: str, source_id: str, values: ThresholdRequest
    ) -> dict[str, object]:
        with self.validations.db.connect() as connection:
            source = self.validations.require(connection, project_id, source_id)
            options = ValidationCreate.model_validate_json(source["options_json"])
        # Root links keep subsequent experiments together, even when opened on a child report.
        root = options.threshold_source_id or UUID(source_id)
        return self.validations.create(
            project_id,
            options.model_copy(
                update={
                    "request_id": values.request_id,
                    "confidence": values.confidence,
                    "threshold_source_id": root,
                    "comparison_base_id": None,
                    "name": f"{source['name'][:55]} · 阈值 {values.confidence:g}",
                }
            ),
        )

    def sweep(self, project_id: str, source_id: str, values: SweepRequest) -> dict[str, object]:
        source = self.validations.get(project_id, source_id)
        options = ValidationCreate.model_validate(source["options"])
        if options.threshold_source_id:
            source = self.validations.get(project_id, options.threshold_source_id.hex)
            options = ValidationCreate.model_validate(source["options"])
        points = sorted({0.1, 0.25, 0.4, 0.6, options.confidence})
        # Each child has a deterministic request id. If submission stops halfway,
        # retrying the same sweep finishes the remaining children without duplicate work.
        runs = [
            self.create(
                project_id,
                source_id,
                ThresholdRequest(
                    request_id=uuid5(values.request_id, f"{source_id}:{confidence:g}"),
                    confidence=confidence,
                ),
            )
            for confidence in points
        ]
        return {"items": runs}

    def list(self, project_id: str, source_id: str) -> dict[str, object]:
        with self.validations.db.connect() as connection:
            source = self.validations.require(connection, project_id, source_id)
            original = ValidationCreate.model_validate_json(source["options_json"])
            root_id = (
                original.threshold_source_id.hex if original.threshold_source_id else source_id
            )
            source = self.validations.require(connection, project_id, root_id)
            rows = connection.execute(
                "SELECT * FROM validation_runs WHERE project_id=? AND json_extract(options_json,'$.threshold_source_id')=? ORDER BY created_at DESC,id DESC LIMIT 100",
                (project_id, str(UUID(root_id))),
            ).fetchall()
            total = connection.execute(
                "SELECT count(*) FROM validation_runs WHERE project_id=? AND json_extract(options_json,'$.threshold_source_id')=?",
                (project_id, str(UUID(root_id))),
            ).fetchone()[0]
            reference_confidence = json.loads(source["options_json"])["confidence"]
            reference = next(
                (
                    row
                    for row in rows
                    if row["state"] == "succeeded"
                    and row["completed"] == row["total"]
                    and json.loads(row["options_json"])["confidence"] == reference_confidence
                    and json.loads(row["context_json"]).get("runtime")
                ),
                source,
            )
            items = []
            for row in rows:
                reason = (
                    ""
                    if row["id"] == reference["id"]
                    and json.loads(row["context_json"]).get("runtime")
                    else incompatibility(row, reference, thresholds=True)
                )
                items.append(summary(row) | {"reason": reason})
            return {
                "source": summary(source),
                "reference": summary(reference),
                "items": items,
                "total": total,
                "truncated": total > len(rows),
            }

    def compare(
        self,
        project_id: str,
        source_id: str,
        candidate_id: str,
        baseline_id: str,
        page: int,
        kind: ComparisonFilter,
        page_size: int = 24,
    ) -> dict[str, object]:
        with self.validations.db.connect() as connection:
            root = self.validations.require(connection, project_id, source_id)
            options = ValidationCreate.model_validate_json(root["options_json"])
            root_id = options.threshold_source_id or UUID(source_id)
            for run_id in (candidate_id, baseline_id):
                row = self.validations.require(connection, project_id, run_id)
                child = ValidationCreate.model_validate_json(row["options_json"])
                if run_id != root_id.hex and child.threshold_source_id != root_id:
                    raise BusinessError(409, "验证记录不属于这组阈值分析")
        return Comparisons(self.validations.db).compare(
            project_id, candidate_id, baseline_id, page, kind, page_size, thresholds=True
        )
