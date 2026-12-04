from uuid import UUID

import grpc
from fastapi import APIRouter, Query

from .baseline import Baselines, BaselineUpdate
from .comparison import CategoryChange, ComparisonFilter, Comparisons
from .models import ResultFilter, ValidationCreate
from .review_comparison import ReviewComparisonFilter, reviewed_comparison
from .reviews import ReviewAdd, ReviewFilter, Reviews, ReviewUpdate
from .service import Validations
from .thresholds import SweepRequest, ThresholdRequest, Thresholds


def validation_routes(service: Validations) -> APIRouter:
    router = APIRouter(prefix="/api")
    comparisons, reviews = Comparisons(service.db), Reviews(service.db)
    baselines = Baselines(service.db)
    thresholds = Thresholds(service)

    @router.get("/projects/{project_id}/validations/{run_id}/thresholds")
    def threshold_list(project_id: str, run_id: str) -> dict[str, object]:
        return thresholds.list(project_id, run_id)

    @router.post("/projects/{project_id}/validations/{run_id}/thresholds", status_code=201)
    def threshold_create(
        project_id: str, run_id: str, values: ThresholdRequest
    ) -> dict[str, object]:
        return thresholds.create(project_id, run_id, values)

    @router.post("/projects/{project_id}/validations/{run_id}/threshold-sweep", status_code=201)
    def threshold_sweep(project_id: str, run_id: str, values: SweepRequest) -> dict[str, object]:
        return thresholds.sweep(project_id, run_id, values)

    @router.get("/projects/{project_id}/validations/{run_id}/threshold-comparison")
    def threshold_compare(
        project_id: str,
        run_id: str,
        candidate: UUID,
        baseline: UUID,
        page: int = Query(1, ge=1),
        kind: ComparisonFilter = "changed",
        page_size: int = Query(24, ge=1, le=100),
    ) -> dict[str, object]:
        return thresholds.compare(
            project_id, run_id, candidate.hex, baseline.hex, page, kind, page_size
        )

    @router.get("/projects/{project_id}/validation-baseline")
    def baseline(project_id: str) -> dict[str, object]:
        return baselines.get(project_id)

    @router.put("/projects/{project_id}/validation-baseline")
    def set_baseline(project_id: str, values: BaselineUpdate) -> dict[str, object]:
        return baselines.set(project_id, values)

    @router.get("/projects/{project_id}/validations/{run_id}/comparison-candidates")
    def comparison_candidates(
        project_id: str, run_id: str, page: int = Query(1, ge=1)
    ) -> dict[str, object]:
        return comparisons.candidates(project_id, run_id, page)

    @router.get("/projects/{project_id}/validations/{run_id}/comparison")
    def comparison(
        project_id: str,
        run_id: str,
        baseline: UUID,
        page: int = Query(1, ge=1),
        category: UUID | None = None,
        change: CategoryChange | None = None,
        kind: ComparisonFilter = "all",
        page_size: int = Query(24, ge=1, le=100),
    ) -> dict[str, object]:
        return comparisons.compare(
            project_id,
            run_id,
            baseline.hex,
            page,
            kind,
            page_size=page_size,
            category=category.hex if category else None,
            change=change,
        )

    @router.get("/projects/{project_id}/validations/{run_id}/review-comparison")
    def compare_reviews(
        project_id: str,
        run_id: str,
        baseline: UUID,
        kind: ReviewComparisonFilter = "all",
        page: int = Query(1, ge=1),
        page_size: int = Query(24, ge=1, le=100),
    ) -> dict[str, object]:
        return reviewed_comparison(
            service.db, project_id, run_id, baseline.hex, kind, page, page_size
        )

    @router.post("/projects/{project_id}/validations/{run_id}/new-issue-reviews")
    def add_new_issue_reviews(project_id: str, run_id: str, baseline: UUID) -> dict[str, int]:
        return reviews.add_new_issues(project_id, run_id, baseline.hex)

    @router.post("/projects/{project_id}/validations/{run_id}/reviews")
    def add_reviews(project_id: str, run_id: str, values: ReviewAdd) -> dict[str, int]:
        return reviews.add(project_id, run_id, values)

    @router.get("/projects/{project_id}/reviews")
    def list_reviews(
        project_id: str,
        page: int = Query(1, ge=1),
        status: ReviewFilter = "pending",
        run_id: UUID | None = None,
        search: str = Query("", max_length=200),
        focus: UUID | None = None,
        new_issues_baseline: UUID | None = None,
        page_size: int = Query(48, ge=1, le=100),
    ) -> dict[str, object]:
        return reviews.list(
            project_id,
            page,
            status,
            run_id.hex if run_id else None,
            search,
            focus.hex if focus else None,
            page_size=page_size,
            new_issues_baseline=new_issues_baseline.hex if new_issues_baseline else None,
        )

    @router.get("/projects/{project_id}/reviews/{run_id}/{image_id}")
    def get_review(project_id: str, run_id: str, image_id: str) -> dict[str, object]:
        return reviews.get(project_id, run_id, image_id)

    @router.put("/projects/{project_id}/reviews/{run_id}/{image_id}")
    def update_review(
        project_id: str, run_id: str, image_id: str, values: ReviewUpdate
    ) -> dict[str, object]:
        return reviews.update(project_id, run_id, image_id, values)

    @router.get("/inference/environment")
    def environment() -> dict[str, object]:
        try:
            return service.client.info() | {"reachable": True}
        except grpc.RpcError:
            return {
                "reachable": False,
                "installed": False,
                "engine_version": "",
                "message": "无法连接推理服务，请检查运行状态。",
            }

    @router.post("/projects/{project_id}/validations", status_code=201)
    def create(project_id: str, values: ValidationCreate) -> dict[str, object]:
        return service.create(project_id, values)

    @router.get("/projects/{project_id}/validations")
    def list_runs(
        project_id: str,
        page: int = Query(1, ge=1),
        page_size: int = Query(20, ge=1, le=100),
        completed_model: UUID | None = None,
    ) -> dict[str, object]:
        return service.list(
            project_id,
            page,
            page_size=page_size,
            completed_model=completed_model.hex if completed_model else None,
        )

    @router.get("/projects/{project_id}/validations/{run_id}")
    def get(project_id: str, run_id: str) -> dict[str, object]:
        return service.get(project_id, run_id)

    @router.post("/projects/{project_id}/validations/{run_id}/cancel")
    def cancel(project_id: str, run_id: str) -> dict[str, object]:
        return service.cancel(project_id, run_id)

    @router.get("/projects/{project_id}/validations/{run_id}/images")
    def images(
        project_id: str,
        run_id: str,
        page: int = Query(1, ge=1),
        kind: ResultFilter = "all",
        category: UUID | None = None,
        page_size: int = Query(24, ge=1, le=100),
    ) -> dict[str, object]:
        return service.results(project_id, run_id, page, kind, category, page_size=page_size)

    @router.get("/projects/{project_id}/validations/{run_id}/images/{image_id}")
    def image(project_id: str, run_id: str, image_id: str) -> dict[str, object]:
        return service.result(project_id, run_id, image_id)

    return router
