"""Allowlisted tools. Reads are project scoped; writes are prepared then confirmed separately."""

import json
from dataclasses import dataclass
from typing import Literal
from uuid import UUID

import grpc
from pydantic import BaseModel, Field

from ..ai.models import JobInput
from ..ai.service import AIAssistance
from ..annotations.service import Annotations
from ..data.service import DataService
from ..datasets.models import DatasetCreate, DatasetOptions
from ..datasets.service import Datasets
from ..projects.models import BusinessError, Input
from ..projects.repository import Projects
from ..training.models import TrainingCreate
from ..training.service import TrainingService
from ..validation.models import ValidationCreate
from ..validation.service import Validations


class Query(Input):
    resource: Literal[
        "overview",
        "categories",
        "images",
        "datasets",
        "models",
        "training",
        "validations",
        "dataset",
        "model",
        "training_task",
        "validation",
        "ai_jobs",
        "ai_job",
        "training_environment",
    ]
    id: UUID | None = None
    page: int = Field(default=1, ge=1, le=10000)
    search: str = Field(default="", max_length=240)
    annotation_state: Literal["", "unannotated", "completed", "empty"] = ""


class ProjectQuery(Input):
    search: str = Field(default="", max_length=80)
    archived: bool = False
    page: int = Field(default=1, ge=1, le=10000)


@dataclass(frozen=True)
class Tool:
    title: str
    model: type[Input]
    write: bool = False
    tab: str = "images"


TOOLS = {
    "list_projects": Tool(
        "列出或按名称搜索平台项目，返回真实项目ID、名称和数据量；每页20条，可查询归档项目",
        ProjectQuery,
    ),
    "query": Tool("查询当前项目；列表每页20条，单项查询需要id", Query),
    "preview_dataset": Tool("检查数据集划分、类别分布与阻止创建的问题", DatasetOptions),
    "create_dataset": Tool("创建固定数据集版本，先检查再确认", DatasetCreate, True, "datasets"),
    "create_training": Tool(
        "提交模型训练，会占用训练资源；参数须确认", TrainingCreate, True, "training"
    ),
    "create_validation": Tool(
        "提交模型验证，会占用推理资源；参数须确认", ValidationCreate, True, "validation"
    ),
    "create_annotations": Tool(
        "调用视觉AI生成标注候选，可能计费；需项目图片发送许可及人工审核", JobInput, True, "ai-tasks"
    ),
}
RESERVED = {"request_id", "fingerprint", "settings_revision"}


def clean(value: object) -> object:
    """Never send credentials, filesystem locations, binary images or raw process logs."""
    if isinstance(value, BaseModel):
        return clean(value.model_dump(mode="json"))
    if isinstance(value, dict):
        return {
            k: clean(v)
            for k, v in value.items()
            if k
            not in {
                "log_tail",
                "path",
                "file_path",
                "base_url",
                "api_key",
                "snapshot",
                "snapshot_json",
                "settings",
                "url",
                "jpeg",
                "error",
            }
        }
    if isinstance(value, list):
        return [clean(v) for v in value]
    return value


class Tools:
    def __init__(
        self,
        projects: Projects,
        data: DataService,
        datasets: Datasets,
        training: TrainingService,
        validations: Validations,
        ai: AIAssistance,
    ) -> None:
        self.projects, self.data, self.datasets = projects, data, datasets
        self.training, self.validations, self.ai = training, validations, ai

    @staticmethod
    def catalog() -> list[dict]:
        items = []
        for name, tool in TOOLS.items():
            schema = tool.model.model_json_schema()
            schema["properties"] = {
                k: v for k, v in schema["properties"].items() if k not in RESERVED
            }
            schema["required"] = [k for k in schema.get("required", []) if k not in RESERVED]
            items.append(
                {
                    "name": name,
                    "description": tool.title,
                    "confirmation_required": tool.write,
                    "parameters": schema,
                    "project_required": name != "list_projects",
                }
            )
        return items

    def query(self, project: str, q: Query) -> object:
        if q.resource == "overview":
            return {
                "project": self.projects.get(project).model_dump(),
                "quality": Annotations(self.data.db).quality(project),
            }
        if q.resource == "categories":
            return [
                c.model_dump() | {"ai_reference": self.ai.resources.profile(project, c.id)}
                for c in self.projects.categories(project)
            ]
        if q.resource == "images":
            return self.data.images(project, q.search, "", q.page, 20, q.annotation_state, "")
        if q.resource == "training_environment":
            try:
                return self.training.client.info()
            except grpc.RpcError:
                raise BusinessError(503, "训练服务无法连接，请查看运行状态") from None
        lists = {
            "datasets": self.datasets.list,
            "models": self.training.models,
            "training": self.training.list,
            "validations": self.validations.list,
        }
        if q.resource in lists:
            return lists[q.resource](project, q.page, 20)
        if q.resource == "ai_jobs":
            return self.ai.list_jobs(project)
        if not q.id:
            raise BusinessError(422, "查询单项需要提供有效 ID，请先查询列表")
        getters = {
            "dataset": self.datasets.get,
            "model": self.training.model,
            "training_task": self.training.get,
            "validation": self.validations.get,
            "ai_job": self.ai.detail,
        }
        result = getters[q.resource](project, q.id.hex)
        if q.resource == "model":
            task = self.training.get(project, q.id.hex)
            options = task["options"]
            if isinstance(options, dict):
                result = result | {"image_size": options.get("image_size")}
        return result

    def read(self, project: str | None, name: str, arguments: dict) -> object:
        result: object
        if name == "list_projects":
            query = ProjectQuery.model_validate(arguments)
            result = self.projects.list_projects(query.search, query.archived, query.page, 20)
        else:
            if not project:
                raise BusinessError(422, "此工具必须指定目标项目ID，请先查询项目列表")
            self.projects.get(project)
            result = (
                self.query(project, Query.model_validate(arguments))
                if name == "query"
                else self.datasets.preview(project, DatasetOptions.model_validate(arguments))
            )
        safe = clean(result)
        if len(json.dumps(safe, ensure_ascii=False)) > 40000:
            raise BusinessError(422, "查询结果过多，请缩小范围或查询具体任务")
        return safe

    def prepare(
        self, project: str, name: str, arguments: dict, action_id: str
    ) -> tuple[dict, dict]:
        if RESERVED & arguments.keys():
            raise BusinessError(422, "请求编号和校验版本由平台生成，模型不能指定")
        values = arguments | {"request_id": action_id}
        preview: dict = {"title": TOOLS[name].title, "project": self.projects.get(project).name}
        if name == "create_dataset":
            options = DatasetOptions.model_validate(
                {k: v for k, v in arguments.items() if k in DatasetOptions.model_fields}
            )
            checked = self.datasets.preview(project, options)
            report = checked["report"]
            if isinstance(report, dict) and report.get("errors"):
                raise BusinessError(422, "数据集检查未通过：" + "；".join(report["errors"]))
            values["fingerprint"] = checked["fingerprint"]
            preview["report"] = report
        elif name == "create_annotations":
            values["settings_revision"] = self.ai.resources.public_settings()["revision"]
        model = TOOLS[name].model.model_validate(values)
        values = model.model_dump(mode="json")
        if isinstance(model, (TrainingCreate, ValidationCreate)):
            dataset = self.datasets.get(project, model.dataset_id.hex)
            preview["dataset"] = dataset["name"]
            preview["report"] = dataset["report"]
        if isinstance(model, TrainingCreate):
            if model.base_model_id:
                preview["model"] = self.training.model(project, model.base_model_id.hex)["name"]
            try:
                environment = self.training.client.info()
            except grpc.RpcError:
                raise BusinessError(503, "训练服务无法连接，请查看运行状态") from None
            if not environment.get("installed"):
                raise BusinessError(409, "训练引擎尚不可用，请先检查运行状态")
        if isinstance(model, ValidationCreate):
            preview["model"] = self.training.model(project, model.model_id.hex)["name"]
        if isinstance(model, JobInput):
            if not self.ai.policy(project)["allowed"]:
                raise BusinessError(409, "请先在项目 AI 任务页允许向视觉服务发送图片和样例")
            if not self.ai.resources.public_settings()["enabled"]:
                raise BusinessError(409, "视觉 AI 服务尚未启用")
            preview["images"] = [
                {"id": v.hex, "filename": self.data.image(project, v.hex)["filename"]}
                for v in model.image_ids
            ]
            preview["categories"] = []
            with self.data.db.connect() as connection:
                for v in model.category_ids:
                    c = self.ai.resources.require_category(connection, project, v.hex)
                    preview["categories"].append(
                        {"id": v.hex, "name": c["name"], "description": c["description"]}
                    )
            preview["notice"] = (
                "将发送这些图片及类别参考资料，可能产生费用。只生成候选，不覆盖正式标注。"
            )
        preview["parameters"] = {k: v for k, v in values.items() if k not in RESERVED}
        return values, preview

    def execute(self, project: str, name: str, arguments: dict) -> dict:
        if name == "create_dataset":
            result = self.datasets.create(project, DatasetCreate.model_validate(arguments))
        elif name == "create_training":
            result = self.training.create(project, TrainingCreate.model_validate(arguments))
        elif name == "create_validation":
            result = self.validations.create(project, ValidationCreate.model_validate(arguments))
        elif name == "create_annotations":
            result = self.ai.create(project, JobInput.model_validate(arguments))
        else:
            raise BusinessError(422, "不支持的操作")
        return {"id": result["id"], "tab": TOOLS[name].tab}

    def status(self, project: str, name: str, result: dict) -> dict:
        getters = {
            "create_dataset": self.datasets.get,
            "create_training": self.training.get,
            "create_validation": self.validations.get,
            "create_annotations": self.ai.detail,
        }
        detail = getters[name](project, result["id"])
        # The browser receives progress, never raw process logs or credentials.
        return {
            k: detail[k]
            for k in ("id", "name", "state", "epoch", "total", "completed", "metrics", "error")
            if k in detail
        }
