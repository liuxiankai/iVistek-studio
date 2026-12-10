"""Declarative inspection rules. Geometry is normalized to the oriented source image."""

from collections import defaultdict
from collections.abc import Iterator
from graphlib import TopologicalSorter
from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from .geometry import Config, Rect, Unit
from .reference import ReferenceCheck, match_reference
from .workflow import CountNode, KitNode, Mode, ModelId, Name, ReferenceNode, Workflow


class Condition(Config):
    reason: Name
    model_id: ModelId
    category: Name
    region: str = Field(default="", max_length=80)
    confidence: Annotated[float, Field(ge=0.001, le=1, allow_inf_nan=False)] = 0.25
    operator: Literal["eq", "ge", "le"] = "ge"
    expected: int = Field(default=1, strict=True, ge=0, le=1000)


class Rule(Config):
    name: Name
    match: Literal["any", "all"] = "any"
    hold: bool = False
    conditions: list[Condition] = Field(min_length=1, max_length=12)


def count_conditions(graph: Workflow) -> Iterator[tuple[str, Condition]]:
    for node, detector in graph.count_sources():
        if not detector.model_id:
            continue
        if isinstance(node, KitNode):
            for part in node.parts:
                yield (
                    node.id,
                    Condition(
                        reason=part.category,
                        category=part.category,
                        model_id=detector.model_id,
                        confidence=detector.confidence,
                        expected=part.expected,
                    ),
                )
        elif node.category:
            yield (
                node.id,
                Condition(
                    reason=node.name,
                    model_id=detector.model_id,
                    category=node.category,
                    region=node.region,
                    confidence=detector.confidence,
                    operator=node.operator,
                    expected=node.expected,
                ),
            )


class Definition(Config):
    name: Name
    mode: Mode
    rules: list[Rule] = Field(default_factory=list, max_length=24)
    reference_check: ReferenceCheck | None = None
    device_models: set[ModelId] = Field(default_factory=set, max_length=8)
    workflow: Workflow | None = None

    @model_validator(mode="after")
    def consistent(self) -> Self:
        if self.workflow is not None:
            if self.rules or self.reference_check or self.device_models:
                raise ValueError("工作流的检测配置须全部保存在节点中")
        elif self.reference_check is not None:
            if self.mode != "single" or self.rules:
                raise ValueError("基准图比对使用独立的单帧检查")
        elif not self.rules:
            raise ValueError("请至少配置一个检查项")
        if self.mode == "single" and any(rule.hold for rule in self.rules):
            raise ValueError("只有连续检测可以保持判断到本件结束")
        if len({rule.name for rule in self.rules}) != len(self.rules):
            raise ValueError("检查项名称须唯一")
        if len(self.model_ids) > 8:
            raise ValueError("每个模板最多使用 8 个模型")
        if not self.device_models <= self.model_ids:
            raise ValueError("请选择检查项正在使用的模型")
        return self

    @property
    def model_ids(self) -> set[str]:
        if self.workflow is not None:
            return {n.model_id for n in self.workflow.detectors if n.model_id}
        return {c.model_id for rule in self.rules for c in rule.conditions}

    @property
    def device_model_ids(self) -> set[str]:
        if self.workflow is not None:
            return {
                n.model_id for n in self.workflow.detectors if n.model_id and n.compute == "device"
            }
        return self.device_models

    def threshold(self, model: str) -> float:
        if self.workflow is not None:
            return min(n.confidence for n in self.workflow.detectors if n.model_id == model)
        return min(
            c.confidence for rule in self.rules for c in rule.conditions if c.model_id == model
        )

    def conditions(self) -> Iterator[Condition]:
        if self.workflow is None:
            for rule in self.rules:
                yield from rule.conditions
        else:
            for _, condition in count_conditions(self.workflow):
                yield condition

    @property
    def regions(self) -> set[str]:
        if self.workflow is not None:
            return {n.region for n in self.workflow.nodes if isinstance(n, CountNode) and n.region}
        return {c.region for rule in self.rules for c in rule.conditions if c.region}


class Box(Rect):
    model_id: ModelId
    category: Name
    confidence: Unit

    def counted(self, condition: Condition, regions: dict[str, Rect]) -> bool:
        region = regions.get(condition.region)
        return (
            self.model_id == condition.model_id
            and self.category == condition.category
            and self.confidence >= condition.confidence
            and (not region or region.contains_center(self))
        )


class Observation(Config):
    reason: str
    actual: int | float
    expected: int | float
    operator: str
    passed: bool
    unit: Literal["", "%"] = ""


class ItemResult(Config):
    name: str
    node_id: str = ""
    passed: bool
    frame: int
    observations: list[Observation]
    match_region: Rect | None = None


def reference_result(
    check: ReferenceCheck, image: bytes, frame: int, name: str, node_id: str = ""
) -> ItemResult:
    match = match_reference(check, image)
    found = match.score >= check.min_similarity
    observations = [
        Observation(
            reason="外观相似度",
            actual=match.score,
            expected=check.min_similarity,
            operator="ge",
            passed=found,
            unit="%",
        )
    ]
    if found:
        for label, shift in (("水平偏移", match.dx), ("垂直偏移", match.dy)):
            observations.append(
                Observation(
                    reason=label,
                    actual=abs(shift),
                    expected=check.max_shift,
                    operator="le",
                    passed=abs(shift) <= check.max_shift,
                    unit="%",
                )
            )
    return ItemResult(
        name=name,
        node_id=node_id,
        frame=frame,
        passed=all(o.passed for o in observations),
        observations=observations,
        match_region=match.region if found else None,
    )


def count_observation(c: Condition, regions: dict[str, Rect], boxes: list[Box]) -> Observation:
    count = sum(b.counted(c, regions) for b in boxes)
    passed = {"eq": count == c.expected, "ge": count >= c.expected, "le": count <= c.expected}
    return Observation(
        reason=c.reason,
        actual=count,
        expected=c.expected,
        operator=c.operator,
        passed=passed[c.operator],
    )


def evaluate_graph(
    graph: Workflow,
    mode: Mode,
    regions: dict[str, Rect],
    boxes: list[Box],
    previous: list[ItemResult],
    frame: int,
    image: bytes,
) -> list[ItemResult]:
    nodes = {n.id: n for n in graph.nodes}
    parents = graph.inputs()
    conditions: dict[str, list[Condition]] = defaultdict(list)
    for node_id, condition in count_conditions(graph):
        conditions[node_id].append(condition)
    prior = {item.node_id: item for item in previous}
    results: dict[str, ItemResult] = {}
    for key in TopologicalSorter(parents).static_order():
        node = nodes[key]
        if node.kind in {"input", "detect"}:
            continue
        if isinstance(node, ReferenceNode):
            if not node.sample:
                raise ValueError("基准区域尚未标定")
            check = ReferenceCheck(
                sample=node.sample, min_similarity=node.min_similarity, max_shift=node.max_shift
            )
            results[key] = reference_result(check, image, frame, node.name, key)
        elif isinstance(node, CountNode):
            obs = count_observation(conditions[key][0], regions, boxes)
            results[key] = ItemResult(
                name=node.name, node_id=key, frame=frame, passed=obs.passed, observations=[obs]
            )
        elif isinstance(node, KitNode):
            last = prior.get(key) if mode == "continuous" else None
            observations = [count_observation(c, regions, boxes) for c in conditions[key]]
            peaks = {o.reason: o.actual for o in last.observations} if last else {}
            for o in observations:
                o.actual = max(o.actual, peaks.get(o.reason, 0))
                o.passed = o.actual >= o.expected
            results[key] = ItemResult(
                name=node.name,
                node_id=key,
                frame=last.frame if last and last.passed else frame,
                passed=bool(observations) and all(o.passed for o in observations),
                observations=observations,
            )
        else:
            inputs = [results[i] for i in parents[key]]
            if node.kind == "hold":
                held = prior.get(key)
                results[key] = (
                    held
                    if held and held.passed
                    else inputs[0].model_copy(update={"node_id": key, "name": node.name})
                )
            else:
                passed = (
                    any(i.passed for i in inputs)
                    if node.kind == "any"
                    else all(i.passed for i in inputs)
                )
                results[key] = ItemResult(
                    name=node.name,
                    node_id=key,
                    frame=frame,
                    passed=passed,
                    observations=[
                        Observation(
                            reason="通过的输入",
                            actual=sum(i.passed for i in inputs),
                            expected=1 if node.kind == "any" else len(inputs),
                            operator="ge",
                            passed=passed,
                        )
                    ],
                )
    return list(results.values())


def verdict(definition: Definition, items: list[ItemResult]) -> bool:
    if definition.workflow is None:
        return all(i.passed for i in items)
    output = next(n.id for n in definition.workflow.nodes if n.kind == "output")
    return next(i.passed for i in items if i.node_id == output)


def evaluate(
    definition: Definition,
    regions: dict[str, Rect],
    boxes: list[Box],
    previous: list[ItemResult],
    frame: int,
    image: bytes = b"",
) -> list[ItemResult]:
    if regions.keys() != definition.regions:
        raise ValueError("请为模板引用的每个区域画框")
    if definition.workflow is not None:
        return evaluate_graph(
            definition.workflow, definition.mode, regions, boxes, previous, frame, image
        )
    if check := definition.reference_check:
        return [reference_result(check, image, frame, "外观与位置")]
    by_name = {item.name: item for item in previous}
    result = []
    for rule in definition.rules:
        prior = by_name.get(rule.name)
        if rule.hold and prior and prior.passed:
            result.append(prior)
            continue
        observations = [count_observation(c, regions, boxes) for c in rule.conditions]
        aggregate = any if rule.match == "any" else all
        result.append(
            ItemResult(
                name=rule.name,
                passed=aggregate(o.passed for o in observations),
                frame=frame,
                observations=observations,
            )
        )
    return result
