"""Bounded, durable training telemetry, independent of the optional engine."""

from collections.abc import Mapping
from pathlib import Path
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .storage_io import atomic_json

Finite = Annotated[float, Field(allow_inf_nan=False)]
Key = Annotated[str, Field(max_length=64)]
Value = Annotated[str, Field(max_length=300)]


class Epoch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    epoch: int = Field(ge=1, le=1000)
    metrics: dict[Key, Finite] = Field(max_length=24)
    elapsed_seconds: float = Field(ge=0, allow_inf_nan=False)


class Progress(BaseModel):
    model_config = ConfigDict(extra="forbid")
    epoch: int = Field(default=0, ge=0, le=1000)
    metrics: dict[Key, Finite] = Field(default_factory=dict, max_length=24)
    history: list[Epoch] = Field(default_factory=list, max_length=1000)
    best_epoch: int = Field(default=0, ge=0, le=1000)
    runtime: dict[Key, Value] = Field(default_factory=dict, max_length=32)
    final_evaluated: bool = False

    @model_validator(mode="after")
    def ordered(self) -> "Progress":
        epochs = [item.epoch for item in self.history]
        if epochs != sorted(set(epochs)) or any(epoch > self.epoch for epoch in epochs):
            raise ValueError("训练历史轮次重复或超出进度")
        if self.best_epoch and self.best_epoch not in epochs:
            raise ValueError("最佳轮次缺少历史记录")
        return self


class Recorder:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.progress = Progress()

    def runtime(self, values: Mapping[str, str]) -> None:
        self.progress.runtime = dict(values)
        self.save()

    def epoch(self, item: Epoch, *, best: bool) -> None:
        # final_eval emits on_fit_epoch_end again with best.pt metrics.
        # Never overwrite the real last epoch with that second callback.
        if item.epoch <= self.progress.epoch:
            return
        self.progress.history.append(item)
        self.progress.epoch, self.progress.metrics = item.epoch, item.metrics
        if best:
            self.progress.best_epoch = item.epoch
        self.save()

    def finish(self, metrics: dict[str, float]) -> None:
        self.progress.metrics = metrics
        self.progress.final_evaluated = True
        self.save()

    def save(self) -> None:
        atomic_json(self.path, Progress.model_validate(self.progress.model_dump()).model_dump())
