"""Platform composition and browser gateway; future business modules live in this package."""

import asyncio
import logging
import os
import sqlite3
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import grpc
from fastapi import Depends, FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from ivistek_contracts.v1.pairing_pb2_grpc import add_StationPairingServicer_to_server
from ivistek_contracts.v1.station_pb2_grpc import add_StationGatewayServicer_to_server
from ivistek_runtime.config import Deployment
from ivistek_runtime.health import serve
from ivistek_runtime.local_connection import publish
from pydantic import BaseModel
from starlette.middleware.base import RequestResponseEndpoint

from .infrastructure.database import Database
from .modules.accounts.gateway import authorize
from .modules.accounts.routes import account_routes
from .modules.accounts.service import Accounts
from .modules.ai.resources import Resources as AIResources
from .modules.ai.routes import ai_routes
from .modules.ai.service import AIAssistance
from .modules.annotations.assistance import Assistance, assistance_routes
from .modules.api import routes
from .modules.assistant.routes import assistant_routes
from .modules.assistant.service import Assistant
from .modules.assistant.tools import Tools as AssistantTools
from .modules.data.recycle import RecycleBin, recycle_routes
from .modules.data.references import image_reference_routes
from .modules.data.service import DataService
from .modules.data.storage import ImageFiles
from .modules.data.usage import StorageOverview, storage_routes
from .modules.datasets.routes import dataset_routes
from .modules.datasets.service import Datasets
from .modules.detection.field import FieldGateway
from .modules.detection.plugins import Plugins
from .modules.detection.repository import Repository as DetectionRepository
from .modules.detection.routes import detection_routes
from .modules.detection.service import Detections
from .modules.projects.deletion import ProjectDeletion, deletion_routes
from .modules.projects.models import BusinessError
from .modules.projects.repository import Projects
from .modules.projects.transfer_routes import transfer_routes
from .modules.projects.transfers import ProjectTransfers
from .modules.stations.pairing import Pairing, pairing_routes
from .modules.stations.routes import station_routes
from .modules.stations.rpc import Gateway
from .modules.stations.service import Stations
from .modules.training.cleanup import training_storage_routes
from .modules.training.client import TrainerClient
from .modules.training.routes import training_routes
from .modules.training.service import TrainingService
from .modules.validation.client import InferenceClient
from .modules.validation.routes import validation_routes
from .modules.validation.service import Validations
from .status import ServiceStatus, inspect
from .web import mount_workbench


class SystemStatus(BaseModel):
    services: list[ServiceStatus]


def create_app(config: Deployment) -> FastAPI:
    if "platform" not in config.nodes:
        raise ValueError("此安装组合不包含平台")
    root = config.nodes["platform"].data_dir
    database = Database(root / "platform.sqlite3")
    # Files and migrations are initialized only while owning the platform instance lock.
    projects = Projects(database)
    files = ImageFiles(root / "images")
    data = DataService(database, files)
    recycle = RecycleBin(data)
    ai = AIAssistance(AIResources(database, files, root / "ai"))
    transfers = ProjectTransfers(database, files, root / "project-transfers")
    deletion = ProjectDeletion(database, root)
    datasets = Datasets(database, files)
    stations = Stations(database)
    pairing = Pairing(config.nodes["platform"])
    training = TrainingService(
        database, datasets, TrainerClient(config.targets()["trainer"].endpoint), root / "training"
    )
    validations = Validations(
        database, datasets, training, InferenceClient(config.targets()["inference"].endpoint)
    )
    assistance = Assistance(
        training, files, InferenceClient(config.targets()["inference"].endpoint)
    )
    assistant = Assistant(
        ai.resources,
        AssistantTools(projects, data, datasets, training, validations, ai),
    )
    detection_repository = DetectionRepository(database, Plugins())
    detection = Detections(
        detection_repository, training, InferenceClient(config.targets()["inference"].endpoint)
    )
    stations.detection = detection
    stations.field = FieldGateway(detection_repository, detection)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        def register(server: grpc.Server) -> None:
            database.migrate()
            stations.start()
            detection.recover()
            add_StationGatewayServicer_to_server(
                Gateway(stations, config.nodes["platform"]), server
            )
            add_StationPairingServicer_to_server(pairing, server)

        with serve("platform", config.nodes["platform"], register):
            files.prepare()
            recycle.recover()
            app.state.data = data
            data.start()
            try:
                transfers.start()
                deletion.start()
                training.start()
                validations.start()
                detection.start()
                ai.start()
                assistant.start()
                with publish(config.nodes["platform"]):
                    yield
            finally:
                await asyncio.to_thread(assistant.close)
                await asyncio.to_thread(ai.close)
                await asyncio.to_thread(deletion.close)
                await asyncio.to_thread(transfers.close)
                await asyncio.to_thread(assistance.close)
                await asyncio.to_thread(detection.close)
                await asyncio.to_thread(validations.close)
                await asyncio.to_thread(training.close)
                await asyncio.to_thread(data.close)

    def check_access(request: Request) -> None:
        authorize(database, request)

    app = FastAPI(
        title="iVistek Studio",
        lifespan=lifespan,
        dependencies=[Depends(check_access)],
    )
    app.include_router(account_routes(Accounts(database), bool(config.web.public_origin)))

    @app.middleware("http")
    async def team_boundary(request: Request, call_next: RequestResponseEndpoint) -> Response:
        origin = config.web.public_origin
        host = request.headers.get("host", "")
        if origin:
            if "https://" + host != origin:
                return JSONResponse({"message": "网页来源不匹配"}, status_code=403)
        elif request.url.hostname not in {"localhost", "127.0.0.1", "::1"}:
            return JSONResponse({"message": "远程访问需要配置 HTTPS 来源"}, status_code=403)
        if request.method not in {"HEAD", "GET", "OPTIONS"} and request.headers.get("origin") != (
            origin or "http://" + host
        ):
            return JSONResponse({"message": "请从本平台网页提交操作"}, status_code=403)
        response = await call_next(request)
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Frame-Options"] = "DENY"
        return response

    app.include_router(image_reference_routes(database))
    app.include_router(routes(projects, data))
    app.include_router(recycle_routes(recycle))
    app.include_router(storage_routes(StorageOverview(recycle, transfers), config))
    app.include_router(transfer_routes(transfers))
    app.include_router(deletion_routes(deletion))
    app.include_router(dataset_routes(datasets))
    app.include_router(training_routes(training))
    app.include_router(training_storage_routes(training))
    app.include_router(validation_routes(validations))
    app.include_router(assistance_routes(assistance))
    app.include_router(ai_routes(ai))
    app.include_router(assistant_routes(assistant))
    app.include_router(station_routes(stations, config.nodes["platform"]))
    app.include_router(pairing_routes(pairing))
    app.include_router(detection_routes(detection_repository, detection))

    @app.exception_handler(BusinessError)
    async def business_error(request: Request, error: BusinessError) -> JSONResponse:
        return JSONResponse({"message": error.message}, status_code=error.status)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, error: RequestValidationError) -> JSONResponse:
        message = "填写内容或请求参数不符合要求，请检查名称长度、颜色和文件信息。"
        if "/models/" in request.url.path and "/exports" in request.url.path:
            message = "导出参数不符合要求，请检查输入尺寸（64–1280，32 的倍数）和动态输入设置。"
        if request.url.path.startswith("/api/detection"):
            message = "检测配置不符合要求，请检查名称、模型、视频源及参数范围。"
        elif request.url.path.startswith("/api/stations") and request.url.path.endswith(
            "/communication"
        ):
            message = "现场通信配置不符合要求，请检查监听 IP、端口范围和凭据格式。"
        elif request.url.path.startswith("/api/stations"):
            message = (
                "工位配置不符合要求，请检查视频完整路径、RTSP 地址及参数范围；账号密码需单独填写。"
            )
        return JSONResponse(
            {"message": message},
            status_code=422,
        )

    @app.exception_handler(sqlite3.Error)
    async def database_error(request: Request, error: sqlite3.Error) -> JSONResponse:
        logging.getLogger(__name__).exception("Database operation failed", exc_info=error)
        return JSONResponse({"message": "数据暂时无法保存，请稍后重试。"}, status_code=503)

    @app.exception_handler(OSError)
    async def storage_error(request: Request, error: OSError) -> JSONResponse:
        logging.getLogger(__name__).exception("Storage operation failed", exc_info=error)
        return JSONResponse({"message": "文件存储不可用，请检查可用空间后重试。"}, status_code=503)

    @app.get("/api/system", response_model=SystemStatus)
    async def system_status() -> SystemStatus:
        services = await asyncio.gather(
            *(asyncio.to_thread(inspect, role, node) for role, node in config.targets().items())
        )
        return SystemStatus(services=list(services))

    if directory := os.environ.get("IVISTEK_WEB_DIR"):
        mount_workbench(app, Path(directory))
    return app
