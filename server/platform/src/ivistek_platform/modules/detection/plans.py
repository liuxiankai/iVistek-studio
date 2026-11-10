"""Deterministic exact-match selection, independent of any scene or product family."""

from ..projects.models import BusinessError
from .models import PlanRoute, SelectionInput


def select_plan(plans: list[PlanRoute], selection: SelectionInput) -> str:
    if selection.plan_id:
        matches = [plan for plan in plans if plan.id == selection.plan_id]
    elif (
        not selection.inspection_item
        and not selection.attributes
        and len(plans) == 1
        and not plans[0].match
    ):
        # The sole plan is also the default for a manual start without routing metadata.
        matches = plans
    else:
        if not selection.inspection_item:
            raise BusinessError(422, "请选择检测方案，或填写检测项和业务属性")
        matches = [
            plan
            for plan in plans
            if plan.inspection_item == selection.inspection_item
            and all(selection.attributes.get(key) == value for key, value in plan.match.items())
        ]
    if not matches:
        raise BusinessError(422, "没有匹配的检测方案，请检查检测项、业务属性和应用配置")
    if len(matches) != 1:
        raise BusinessError(409, "检测方案匹配不唯一，请修改应用配置")
    return matches[0].id
