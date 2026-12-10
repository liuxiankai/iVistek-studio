"""Page sizes are bounded at HTTP entry points and applied to database offsets."""

from unittest.mock import Mock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from ivistek_platform.modules.api import routes
from ivistek_platform.modules.datasets.routes import dataset_routes
from ivistek_platform.modules.training.routes import training_routes
from ivistek_platform.modules.training.service import TrainingService
from ivistek_platform.modules.validation.routes import validation_routes
from ivistek_platform.modules.validation.service import Validations
from test_datasets import create
from test_datasets import dataset as dataset_fixture
from test_datasets import services as services

dataset = dataset_fixture


@pytest.fixture
def pagination(dataset, tmp_path):
    projects, project, data, _, datasets, _, _, _ = dataset
    version, _ = create(datasets, project.id)
    training = TrainingService(data.db, datasets, Mock(), tmp_path / "training")
    validations = Validations(data.db, datasets, training, Mock())
    app = FastAPI()
    for router in (
        routes(projects, data),
        dataset_routes(datasets),
        training_routes(training),
        validation_routes(validations),
    ):
        app.include_router(router)
    return TestClient(app), project.id, version["id"]


def test_page_size_changes_real_rows_and_offsets(pagination):
    client, project, version = pagination
    for path, total, key in (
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
    ):
        response = client.get(path, params={"page_size": 3})
        assert response.status_code == 200, (path, response.text)
        assert response.json()["page_size"] == 3, path
        for invalid in (0, -1, 101, "1.5", "bad"):
            assert client.get(path, params={"page_size": invalid}).status_code == 422, path
