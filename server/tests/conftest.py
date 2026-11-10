import socket
from pathlib import Path

import pytest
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
