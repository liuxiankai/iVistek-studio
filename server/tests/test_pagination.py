"""Page sizes are bounded at HTTP entry points and applied to database offsets."""

from unittest.mock import Mock
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from ivistek_contracts.v1 import station_pb2 as pb
from ivistek_platform.modules.api import routes
from ivistek_platform.modules.datasets.routes import dataset_routes
from ivistek_platform.modules.detection.plugins import Plugins
from ivistek_platform.modules.detection.records import RecordQuery
from ivistek_platform.modules.detection.repository import Repository
from ivistek_platform.modules.detection.routes import detection_routes
from ivistek_platform.modules.stations.routes import station_routes
from ivistek_platform.modules.stations.service import Stations
from ivistek_platform.modules.training.routes import training_routes
from ivistek_platform.modules.training.service import TrainingService
from ivistek_platform.modules.validation.routes import validation_routes
from ivistek_platform.modules.validation.service import Validations
from pydantic import ValidationError
from test_datasets import create
from test_datasets import dataset as dataset_fixture
from test_datasets import services as services

dataset = dataset_fixture


@pytest.fixture
def pagination(dataset, node, tmp_path):
    projects, project, data, _, datasets, _, _, _ = dataset
    version, _ = create(datasets, project.id)
    training = TrainingService(data.db, datasets, Mock(), tmp_path / "training")
    validations = Validations(data.db, datasets, training, Mock())
    stations = Stations(data.db)
    for index in range(7):
        stations.heartbeat(
            pb.StationHeartbeat(
                identity=pb.StationIdentity(
                    station_id=f"station-{index}", registration_key="a" * 64, boot_id=uuid4().hex
                ),
                protocol_major=1,
            )
        )
    repository = Repository(data.db, Plugins())
    app = FastAPI()
    for router in (
        routes(projects, data),
        dataset_routes(datasets),
        training_routes(training),
        validation_routes(validations),
        station_routes(stations, node),
        detection_routes(repository, Mock()),
    ):
        app.include_router(router)
    return TestClient(app), project.id, version["id"]


def test_page_size_changes_real_rows_and_offsets(pagination):
    client, project, version = pagination
    for path, total, key in (
        ("/api/stations", 7, "id"),
        (f"/api/projects/{project}/datasets/{version}/images", 10, "id"),
        (f"/api/projects/{project}/images", 10, "id"),
    ):
        whole = client.get(path, params={"page_size": 100}).json()
        seen = []
        for page in range(1, (total + 2) // 3 + 1):
            response = client.get(path, params={"page": page, "page_size": 3})
            assert response.status_code == 200, response.text
            value = response.json()
            assert value["page_size"] == 3 and value["total"] == total
            assert 0 < len(value["items"]) <= 3
            seen.extend(item[key] for item in value["items"])
        assert seen == [item[key] for item in whole["items"]]
        assert len(set(seen)) == total


def test_list_routes_validate_and_forward_sizes(pagination):
    client, project, version = pagination
    base = f"/api/projects/{project}"
    for path in (
        f"{base}/training",
        f"{base}/models",
        f"{base}/datasets",
        f"{base}/datasets/{version}/images",
        f"{base}/validations",
        f"{base}/reviews",
        "/api/stations",
        "/api/stations/station-0/configuration/history",
        "/api/detection/apps",
        "/api/detection/records",
    ):
        response = client.get(path, params={"page_size": 3})
        assert response.status_code == 200, (path, response.text)
        assert response.json()["page_size"] == 3, path
        for invalid in (0, -1, 101, "1.5", "bad"):
            assert client.get(path, params={"page_size": invalid}).status_code == 422, path
    with pytest.raises(ValidationError):
        RecordQuery(page_size=0)
