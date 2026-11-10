"""Server-only scene extension contract, independent of devices and inference transport."""

from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, JsonValue, model_validator

API_VERSION = 2


class Capabilities(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    inputs: tuple[Literal["detections"], ...] = Field(
        default=("detections",), min_length=1, max_length=1
    )
    stateful: bool = False
    can_complete: bool = False


class PluginManifest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    id: str = Field(pattern=r"^[a-z][a-z0-9_]{0,59}$")
    version: str = Field(pattern=r"^\d+\.\d+\.\d+$")
    api_version: Literal[2]
    config_version: int = Field(ge=1, strict=True)
    result_version: int = Field(ge=1, strict=True)
    name: str = Field(min_length=1, max_length=100)
    description: str = Field(max_length=500)
    tasks: tuple[Literal["detect"], ...] = Field(min_length=1, max_length=1)
    capabilities: Capabilities


class EndContext(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    state: Literal["completed", "stopped", "failed"]
    reason: Literal[
        "completed",
        "stopped",
        "failed",
        "replaced",
        "timeout",
        "shutdown",
        "source_ended",
        "restart",
        "setup_cancelled",
    ]


class EndReport(BaseModel):
    """Lifecycle receipt, never a replacement for the persisted inspection verdict."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    status: Literal["finished", "failed", "unavailable", "not_created"]
    message: str = Field(default="", max_length=300)
    details: dict[str, JsonValue] = Field(default_factory=dict)


class Category(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    id: str
    name: str
    description: str = ""
    color: str
    class_index: int


class ObjectDetection(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)
    category_id: str
    confidence: float = Field(ge=0, le=1)
    x: float = Field(ge=0, le=1)
    y: float = Field(ge=0, le=1)
    width: float = Field(gt=0, le=1)
    height: float = Field(gt=0, le=1)


class Observation(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    task: str
    sequence: int
    elapsed_seconds: float = Field(default=0, ge=0, allow_inf_nan=False)
    detections: tuple[ObjectDetection, ...]
    truncated: bool = False


class SceneResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    # "observed" is never an assembly acceptance decision.
    outcome: Literal["observed", "incomplete", "pass", "fail"]
    terminal: bool = False
    message: str = Field(max_length=300)
    counts: dict[str, int]
    details: dict[str, JsonValue] = Field(default_factory=dict)

    @model_validator(mode="after")
    def valid_terminal(self) -> "SceneResult":
        if self.terminal and self.outcome not in {"pass", "fail"}:
            raise ValueError("A terminal verdict must be pass or fail")
        return self


class Scene(Protocol):
    def evaluate(self, observation: Observation) -> SceneResult: ...

    def finish(self, context: EndContext) -> dict[str, JsonValue]: ...

    def close(self) -> None: ...


class Plugin(Protocol):
    id: str
    version: str
    api_version: int
    name: str
    description: str
    tasks: tuple[str, ...]
    config_version: int
    result_version: int
    capabilities: Capabilities

    def validate(
        self, config: dict[str, JsonValue], categories: tuple[Category, ...]
    ) -> dict[str, JsonValue]: ...

    def create(self, config: dict[str, JsonValue], categories: tuple[Category, ...]) -> Scene: ...


def manifest(plugin: Plugin) -> PluginManifest:
    return PluginManifest.model_validate(
        {name: getattr(plugin, name) for name in PluginManifest.model_fields}
    )
