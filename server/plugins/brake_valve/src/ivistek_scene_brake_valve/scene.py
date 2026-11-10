"""Conservative temporal evidence. Hidden components require prior direct confirmation."""

from typing import Literal

from ivistek_plugin_sdk import Category, EndContext, Observation, SceneResult
from pydantic import JsonValue

from .configuration import Configuration
from .evidence import InstallationEvidence


class BrakeValveScene:
    def __init__(self, config: Configuration, categories: tuple[Category, ...]) -> None:
        self.config = config
        self.category_ids = {category.id for category in categories}
        self.evidence = InstallationEvidence(config)
        self.confirmed = self.evidence.confirmed
        self.current_pass = False
        self.index = 0
        self.hits = 0
        self.forbidden_hits: dict[str, int] = {}
        self.completed: list[JsonValue] = []
        self.started_at: float | None = None
        self.last_time: float | None = None
        self.last_sequence = -1
        self.terminal: SceneResult | None = None

    def finish(self, context: EndContext) -> dict[str, JsonValue]:
        return {
            "completed_steps": len(self.completed),
            "last_sequence": self.last_sequence,
            "mode": self.config.mode,
        }

    def close(self) -> None:
        self.evidence.clear()

    def evaluate(self, observation: Observation) -> SceneResult:
        if observation.task != "detect" or observation.sequence <= self.last_sequence:
            raise ValueError("装配观测任务或帧序号无效")
        if self.last_time is not None and observation.elapsed_seconds <= self.last_time:
            raise ValueError("装配观测时间必须递增")
        if self.terminal:
            return self.terminal
        if any(box.category_id not in self.category_ids for box in observation.detections):
            raise ValueError("装配观测包含未知类别")
        gap = (
            self.last_time is not None
            and observation.elapsed_seconds - self.last_time > self.config.max_gap_seconds
        )
        self.last_sequence, self.last_time = observation.sequence, observation.elapsed_seconds
        if self.started_at is None:
            self.started_at = observation.elapsed_seconds
        if gap or observation.truncated:
            self.hits = 0
            self.forbidden_hits.clear()
        detections = [
            box for box in observation.detections if box.confidence >= self.config.confidence
        ]
        counts = dict.fromkeys(self.category_ids, 0)
        for box in detections:
            counts[box.category_id] += 1
        step = self.config.steps[self.index]
        required = {
            identifier
            for item in self.config.steps[: self.index + 1]
            for identifier in item.required
        }
        evidence = self.evidence.observe(observation, detections, required, gap=gap)
        support, coverers = evidence.states, evidence.coverers
        ready = all(support[identifier] in {"visible", "covered"} for identifier in required)
        forbidden = [identifier for identifier in step.forbidden if counts[identifier] > 0]
        for identifier in step.forbidden:
            self.forbidden_hits[identifier] = (
                min(self.forbidden_hits.get(identifier, 0) + 1, self.config.confirm_frames)
                if identifier in forbidden and not observation.truncated
                else 0
            )
        if self.current_pass and (not ready or forbidden or gap or observation.truncated):
            self.started_at = observation.elapsed_seconds
            self.current_pass = False
        self.hits = (
            min(self.hits + 1, self.config.confirm_frames)
            if ready and not forbidden and not observation.truncated
            else 0
        )
        elapsed = observation.elapsed_seconds - self.started_at
        outcome: Literal["incomplete", "pass", "fail"] = "incomplete"
        terminal = False
        message = f"{step.name}：等待位置与零件连续确认"
        if observation.truncated:
            message = "目标数量达到推理上限，结果不完整，本帧不推进步骤"
        elif forbidden:
            message = f"{step.name}：发现配置的禁止类别，正在复核"
        if any(hits >= self.config.confirm_frames for hits in self.forbidden_hits.values()):
            outcome, terminal = "fail", self.config.mode == "until_decision"
            message = f"{step.name}未通过：禁止类别连续出现"
        elif elapsed >= step.timeout_seconds and not (
            self.config.mode == "continuous" and self.hits >= self.config.confirm_frames
        ):
            outcome, terminal = "fail", self.config.mode == "until_decision"
            message = f"{step.name}未通过：在时限内未完成确认，请复核零件与画面"
        elif self.hits >= self.config.confirm_frames:
            if len(self.completed) == self.index:
                self.completed.append(
                    {
                        "id": step.id,
                        "name": step.name,
                        "sequence": observation.sequence,
                        "elapsed_seconds": observation.elapsed_seconds,
                    }
                )
            if self.index == len(self.config.steps) - 1:
                outcome, terminal = "pass", self.config.mode == "until_decision"
                self.current_pass = True
                message = (
                    "本件产品已通过全部配置步骤的视觉检查"
                    if terminal
                    else "当前全部零件得到视觉证据支持，正在持续复核"
                )
            else:
                message = f"已完成{step.name}，下一步：{self.config.steps[self.index + 1].name}"
        part_rows: list[JsonValue] = [
            {
                "id": part.id,
                "name": part.name,
                "category_id": part.category_id,
                "state": support.get(part.id, "pending"),
                "covering": coverers.get(part.id),
                "confirmed": part.id in self.confirmed,
                "direct_hits": self.evidence.direct_hits.get(part.id, 0),
                "confirmed_sequence": self.evidence.sequences.get(part.id),
                "revoked_reason": self.evidence.revoked.get(part.id, ""),
            }
            for part in self.config.parts
        ]
        result = SceneResult(
            outcome=outcome,
            terminal=terminal,
            message=message,
            counts=counts,
            details={
                "kind": "brake_valve",
                "mode": self.config.mode,
                "step_id": step.id,
                "step_name": step.name,
                "step_index": self.index,
                "step_count": len(self.config.steps),
                "confirm_hits": self.hits,
                "confirm_frames": self.config.confirm_frames,
                "elapsed_seconds": round(elapsed, 2),
                "timeout_seconds": step.timeout_seconds,
                "parts": part_rows,
                "forbidden": [item for item in forbidden],
                "completed": self.completed.copy(),
            },
        )
        if terminal:
            self.terminal = result
        elif self.hits >= self.config.confirm_frames and self.index < len(self.config.steps) - 1:
            self.index += 1
            self.started_at = observation.elapsed_seconds
            self.hits = 0
            self.forbidden_hits.clear()
        return result
