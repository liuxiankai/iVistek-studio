import secrets
import socket
from contextlib import contextmanager
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from ivistek_runtime.config import Endpoint, Node


def free_port():
    with socket.socket() as connection:
        connection.bind(("127.0.0.1", 0))
        return connection.getsockname()[1]


@pytest.fixture
def node(tmp_path, monkeypatch):
    monkeypatch.setenv("IVISTEK_RPC_TOKEN", "isolated-test-service-token-1234567890")
    return Node(
        service_id="platform-test",
        data_dir=tmp_path / "platform",
        endpoint=Endpoint(address=f"127.0.0.1:{free_port()}"),
    )


@pytest.fixture
def root():
    return Path(__file__).resolve().parents[2]


# Only used with freshly created, isolated test data directories.
_OWNER_PASSWORD = secrets.token_urlsafe(32)


def sign_in_owner(client):
    client.headers.update({"Origin": str(client.base_url).rstrip("/"), "X-Workspace": "default"})
    status = client.get("/api/account/session").json()
    action = "setup" if status["setup_required"] else "login"
    response = client.post(
        "/api/account/" + action, json={"email": "owner@example.test", "password": _OWNER_PASSWORD}
    )
    response.raise_for_status()


@contextmanager
def owner_client(app):
    with TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000)) as client:
        sign_in_owner(client)
        yield client
