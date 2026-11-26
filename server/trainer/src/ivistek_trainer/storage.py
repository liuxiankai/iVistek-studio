"""Trainer-owned resources, immutable task specifications and durable state."""

import hashlib
import json
import re
import tempfile
import threading
import time
from pathlib import Path, PurePosixPath
from typing import Literal
from zipfile import ZipFile

from pydantic import BaseModel, ConfigDict, Field, model_validator

MAX_BYTES = 10 * 1024**3
TERMINAL = {"succeeded", "failed", "cancelled", "interrupted"}


class TrainerError(Exception):
    pass


def identifier(value: str) -> str:
    if not re.fullmatch(r"[a-f0-9]{32}", value):
        raise TrainerError("任务编号无效")
    return value


def digest_key(value: str) -> str:
    if not re.fullmatch(r"[a-f0-9]{64}", value):
        raise TrainerError("资源校验值无效")
    return value


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def atomic_json(path: Path, value: object) -> None:
    payload = json.dumps(value, ensure_ascii=False, allow_nan=False)
    with tempfile.NamedTemporaryFile(
        dir=path.parent, prefix=f".{path.name}.", suffix=".tmp", delete=False
    ) as output:
        temporary = Path(output.name)
        output.write(payload.encode("utf-8"))
    try:
        # Windows readers/antivirus may briefly hold a handle without delete sharing.
        # Keep the previous complete document until replacement succeeds.
        for attempt in range(11):
            try:
                temporary.replace(path)
                break
            except PermissionError as error:
                if getattr(error, "winerror", None) not in {5, 32, 33} or attempt == 10:
                    raise
                time.sleep(0.05)
    finally:
        temporary.unlink(missing_ok=True)


class Spec(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=r"^[a-f0-9]{32}$")
    dataset_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    preset: Literal[
        "", "yolo26n.pt", "yolo26s.pt", "yolo26m.pt", "yolo11n.pt", "yolo11s.pt", "yolo11m.pt"
    ] = "yolo26n.pt"
    weights_sha256: str = ""
    epochs: int = Field(ge=1, le=1000)
    image_size: int = Field(ge=64, le=1280, multiple_of=32)
    batch: int = Field(ge=1, le=64)
    device: str = Field(pattern=r"^(auto|cpu|[0-9])$")
    seed: int = Field(ge=0, le=2147483647)
    workers: int = Field(default=2, ge=0, le=8)
    amp: bool = True
    image_cache: Literal["auto", "off"] = "auto"

    @model_validator(mode="after")
    def initialization(self) -> "Spec":
        if bool(self.preset) == bool(self.weights_sha256):
            raise ValueError("选择一个模型初始化来源")
        if self.weights_sha256:
            digest_key(self.weights_sha256)
        return self


class ExportSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["onnx"] = "onnx"
    id: str = Field(pattern=r"^[a-f0-9]{32}$")
    weights_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    image_size: int = Field(ge=64, le=1280, multiple_of=32)
    dynamic: bool = False


class Job(BaseModel):
    spec: Spec | ExportSpec
    state: str = "queued"
    epoch: int = 0
    metrics: dict[str, float] = Field(default_factory=dict)
    error: str = ""
    artifact_sha256: str = ""
    artifact_size: int = 0


class Store:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.lock = threading.RLock()
        self.jobs: dict[str, Job] = {}

    def prepare(self) -> None:
        (self.root / "blobs").mkdir(parents=True, exist_ok=True)
        (self.root / "jobs").mkdir(exist_ok=True)
        for path in (self.root / "jobs").glob("*/job.json"):
            job = Job.model_validate_json(path.read_text(encoding="utf-8"))
            if job.state in {"running", "cancelling"}:
                job.state = "interrupted"
                job.error = "任务进程中断，请重新创建任务；不会自动重复执行。"
                self.save(job)
            self.jobs[job.spec.id] = job

    def directory(self, job_id: str) -> Path:
        return self.root / "jobs" / identifier(job_id)

    def blob(self, sha: str) -> Path:
        return self.root / "blobs" / digest_key(sha)

    def get(self, job_id: str) -> Job:
        with self.lock:
            identifier(job_id)
            if job_id not in self.jobs:
                raise TrainerError("训练任务不存在")
            return self.jobs[job_id].model_copy(deep=True)

    def save(self, job: Job) -> None:
        with self.lock:
            directory = self.directory(job.spec.id)
            directory.mkdir(exist_ok=True)
            atomic_json(directory / "job.json", job.model_dump())
            self.jobs[job.spec.id] = job.model_copy(deep=True)

    def submit(self, spec: Spec | ExportSpec) -> Job:
        with self.lock:
            if old := self.jobs.get(spec.id):
                if old.spec != spec:
                    raise TrainerError("相同任务编号不能更改训练参数")
                return old.model_copy(deep=True)
            if sum(job.state not in TERMINAL for job in self.jobs.values()) >= 100:
                raise TrainerError("训练队列已满，请等待任务完成")
            resources = [spec.weights_sha256]
            if isinstance(spec, Spec):
                resources.append(spec.dataset_sha256)
            for sha in resources:
                if sha and not self.blob(sha).is_file():
                    raise TrainerError("训练资源尚未上传完成")
            job = Job(spec=spec)
            self.save(job)
            return job


def artifact_path(directory: Path, job: Job) -> Path:
    if isinstance(job.spec, ExportSpec):
        return directory / "model.onnx"
    return directory / "output" / "weights" / "best.pt"


def extract_dataset(source: Path, destination: Path) -> None:
    """Accept only our fixed export shape; never extract arbitrary archive paths or YAML."""
    destination.mkdir(parents=True, exist_ok=True)
    with ZipFile(source) as archive:
        entries = archive.infolist()
        if len(entries) > 20010 or sum(item.file_size for item in entries) > MAX_BYTES:
            raise TrainerError("数据包超过解压限制")
        names: set[str] = set()
        for item in entries:
            name = item.filename
            path = PurePosixPath(name)
            if (
                name in names
                or path.is_absolute()
                or ".." in path.parts
                or "\\" in name
                or not re.fullmatch(
                    r"(?:images/(?:train|val|test)/[a-f0-9]{32}\.(?:png|jpg)|labels/(?:train|val|test)/[a-f0-9]{32}\.txt|data\.yaml|manifest\.json|README\.txt)",
                    name,
                )
            ):
                raise TrainerError("数据包包含无效或重复路径")
            names.add(name)
        image_stems = [
            str(PurePosixPath(name).with_suffix("")) for name in names if name.startswith("images/")
        ]
        if len(image_stems) != len(set(image_stems)):
            raise TrainerError("数据包包含重复图片编号")
        if (
            "manifest.json" not in names
            or archive.getinfo("manifest.json").file_size > 20 * 1024**2
        ):
            raise TrainerError("数据包缺少有效清单")
        manifest = json.loads(archive.read("manifest.json"))
        categories = manifest["categories"]
        if not categories or len(categories) > 10000:
            raise TrainerError("数据包类别无效")
        yaml = "train: images/train\nval: images/val\nnames:\n"
        for index, category in enumerate(categories):
            if category["class_index"] != index or not re.fullmatch(
                r"[A-Za-z0-9][A-Za-z0-9_-]{0,59}", category["name"]
            ):
                raise TrainerError("类别序号或标识无效")
            yaml += f"  {index}: {json.dumps(category['name'])}\n"
        for item in entries:
            if not item.filename.startswith(("images/", "labels/")):
                continue
            target = destination / item.filename
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(item) as incoming, target.open("wb") as output:
                while chunk := incoming.read(1024 * 1024):
                    output.write(chunk)
        # Ignore YAML supplied by the sender, including executable download directives.
        (destination / "data.yaml").write_text(yaml, encoding="utf-8")
