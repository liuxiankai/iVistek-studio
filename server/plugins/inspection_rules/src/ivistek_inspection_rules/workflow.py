"""Typed inspection graph. Incomplete graphs are valid documents; execution is checked separately."""

from collections.abc import Iterator
from graphlib import CycleError, TopologicalSorter
from typing import Annotated, Literal, Self

from pydantic import Field, StringConstraints, model_validator

from .geometry import Config
from .reference import ReferenceSample

NodeId = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9_-]{1,64}$")]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
ModelId = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{32}$")]
Mode = Literal["single", "continuous"]
Operator = Literal["eq", "ge", "le"]


class Node(Config):
    id: NodeId
    name: Name
    x: float = Field(default=0, ge=-1_000_000, le=1_000_000, allow_inf_nan=False)
    y: float = Field(default=0, ge=-1_000_000, le=1_000_000, allow_inf_nan=False)


class InputNode(Node):
    kind: Literal["input"]


class DetectNode(Node):
    kind: Literal["detect"]
    model_id: ModelId | None = None
    confidence: float = Field(default=0.25, ge=0.001, le=1, allow_inf_nan=False)
    compute: Literal["platform", "device"] = "platform"


class CountNode(Node):
    kind: Literal["count"]
    category: str = Field(default="", max_length=80)
    region: str = Field(default="", max_length=80)
    operator: Operator = "eq"
    expected: int = Field(default=1, strict=True, ge=0, le=1000)


class PartRequirement(Config):
    category: Name
    expected: int = Field(default=1, strict=True, ge=1, le=1000)


class KitNode(Node):
    kind: Literal["kit"]
    parts: list[PartRequirement] = Field(default_factory=list, max_length=1024)


class ReferenceNode(Node):
    kind: Literal["reference"]
    sample: ReferenceSample | None = None
    min_similarity: int = Field(default=85, ge=50, le=100)
    max_shift: int = Field(default=8, ge=0, le=40)


class LogicNode(Node):
    kind: Literal["all", "any", "hold", "output"]


GraphNode = Annotated[
    InputNode | DetectNode | CountNode | KitNode | ReferenceNode | LogicNode,
    Field(discriminator="kind"),
]


class Edge(Config):
    source: NodeId
    target: NodeId


class Issue(Config):
    node: str = ""
    message: str


class Workflow(Config):
    version: Literal[1] = 1
    nodes: list[GraphNode] = Field(default_factory=list, max_length=1024)
    edges: list[Edge] = Field(default_factory=list, max_length=2048)

    @model_validator(mode="after")
    def valid_document(self) -> Self:
        ids = {n.id for n in self.nodes}
        if len(ids) != len(self.nodes):
            raise ValueError("画布节点 ID 重复")
        links = {(e.source, e.target) for e in self.edges}
        if len(links) != len(self.edges) or any(s not in ids or t not in ids for s, t in links):
            raise ValueError("连线重复或端点不存在")
        return self

    @property
    def detectors(self) -> list[DetectNode]:
        return [n for n in self.nodes if isinstance(n, DetectNode)]

    def inputs(self) -> dict[str, list[str]]:
        parents: dict[str, list[str]] = {node.id: [] for node in self.nodes}
        for edge in self.edges:
            parents[edge.target].append(edge.source)
        return parents

    def count_sources(self) -> Iterator[tuple[CountNode | KitNode, DetectNode]]:
        nodes = {n.id: n for n in self.nodes}
        for edge in self.edges:
            target, source = nodes[edge.target], nodes[edge.source]
            if isinstance(target, (CountNode, KitNode)) and isinstance(source, DetectNode):
                yield target, source

    def issues(self, mode: Mode) -> list[Issue]:
        problems: list[Issue] = []

        def report(node: str, message: str) -> None:
            problems.append(Issue(node=node, message=message))

        nodes = {n.id: n for n in self.nodes}
        parents = self.inputs()
        for kind, title in (("input", "图像输入"), ("output", "返回结果")):
            found = [n for n in self.nodes if n.kind == kind]
            if len(found) != 1:
                report(found[-1].id if found else "", f"工作流需要一个「{title}」节点")
        try:
            tuple(TopologicalSorter(parents).static_order())
        except CycleError as error:
            report(error.args[1][0], "连线形成循环，请断开其中一条连线")

        sources = {e.source for e in self.edges}
        compute: dict[str, str] = {}
        for node in self.nodes:
            incoming = parents[node.id]
            if node.kind != "output" and node.id not in sources:
                report(node.id, "请连接下游节点")
            if node.kind == "input":
                if incoming:
                    report(node.id, "图像输入不能接收入线")
                continue
            if not incoming:
                report(node.id, "请连接输入端口")
            elif len(incoming) > 1 and node.kind not in {"all", "any", "output"}:
                report(node.id, "此节点只能接收一路输入")
            for parent in incoming:
                parent_kind = nodes[parent].kind
                if node.kind in {"detect", "reference"}:
                    compatible = parent_kind == "input"
                elif node.kind in {"count", "kit"}:
                    compatible = parent_kind == "detect"
                else:
                    compatible = parent_kind in {"count", "kit", "reference", "all", "any", "hold"}
                if not compatible:
                    report(node.id, f"「{nodes[parent].name}」的输出与此节点不匹配")
            if isinstance(node, DetectNode):
                if not node.model_id:
                    report(node.id, "请选择模型版本")
                elif compute.setdefault(node.model_id, node.compute) != node.compute:
                    report(node.id, "同一模型在本流程中须使用相同的推理位置")
            if isinstance(node, CountNode) and not node.category:
                report(node.id, "请选择目标类别")
            if isinstance(node, KitNode):
                if not node.parts:
                    report(node.id, "请选择必检零件")
                elif len({p.category for p in node.parts}) != len(node.parts):
                    report(node.id, "必检零件类别重复")
            if isinstance(node, ReferenceNode) and node.sample is None:
                report(node.id, "请在合格样图上框选基准区域")
            if node.kind == "hold" and mode != "continuous":
                report(node.id, "本件保持需要连续检测")
        return problems
