"""First-connection configuration, local access controls and real registration lifecycle."""

import importlib
import json
import os
import threading
import time

import httpx
import pytest
from conftest import free_port
from fastapi import FastAPI
from fastapi.testclient import TestClient
from filelock import FileLock
from ivistek_contracts.v1.station_pb2_grpc import add_StationGatewayServicer_to_server
from ivistek_platform.infrastructure.database import Database
from ivistek_platform.modules.stations.routes import station_routes
from ivistek_platform.modules.stations.rpc import Gateway
from ivistek_platform.modules.stations.service import Stations
from ivistek_runtime.config import load
from ivistek_runtime.health import serve


@pytest.fixture
def setup_modules(root, monkeypatch):
    monkeypatch.syspath_prepend(str(root / "station/src"))
    return (
        importlib.import_module("ivistek_station.setup.configuration"),
        importlib.import_module("ivistek_station.setup.web"),
    )


@pytest.fixture
def setup_api(setup_modules, tmp_path):
    _, web = setup_modules
    setup = web.Setup(tmp_path / "deploy/station.toml")
    with web.SetupServer(setup) as server:
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        try:
            with httpx.Client(
                base_url=server.origin,
                headers={"X-Setup-Token": server.capability},
                timeout=15,
            ) as client:
                yield setup, server, client
        finally:
            server.shutdown()
            thread.join(5)
            setup.close()


def payload(setup, node, **changes):
    values = setup.state()["settings"] | {
        "platform_id": node.service_id,
        "platform_address": node.endpoint.address,
        "local_address": f"127.0.0.1:{free_port()}",
    }
    return {
        "settings": values | changes,
        "revision": setup.revision,
        "token": os.environ["IVISTEK_RPC_TOKEN"],
    }


def test_local_setup_rejects_cross_origin_host_and_missing_capability(setup_api):
    _, server, client = setup_api
    assert client.get("/").status_code == 200
    assert "frame-ancestors 'none'" in client.get("/").headers["Content-Security-Policy"]
    for headers in (
        {"X-Setup-Token": ""},
        {"Origin": "https://elsewhere.example"},
        {"Host": "elsewhere.example"},
    ):
        assert client.get("/api/state", headers=headers).status_code == 403
        assert client.post("/api/stop", json={}, headers=headers).status_code == 403
    assert client.post("/api/stop", content="x" * 17000).status_code == 400
    assert client.post("/api/stop", json={"unexpected": True}).status_code == 409
    assert client.get("/../configuration.py").status_code == 404
    assert server.capability not in client.get("/").text


def test_save_is_validated_atomic_and_does_not_persist_credentials(setup_api, node):
    setup, _, client = setup_api
    values = payload(setup, node)
    values["settings"]["station_id"] = "station-A01"
    response = client.post("/api/save", json=values)
    assert response.status_code == 200, response.text
    saved = load(setup.path)
    assert saved.nodes["station"].service_id == "station-A01"
    assert saved.remotes["platform"].endpoint.address == node.endpoint.address
    assert values["token"] not in setup.path.read_text(encoding="utf-8")
    assert values["token"] not in client.get("/api/state").text
    assert values["token"] not in response.text
    assert client.post("/api/save", json=values).status_code == 409
    current = payload(setup, node)
    original = setup.path.read_bytes()
    setup.path.write_bytes(original + b"\n# external change\n")
    assert client.post("/api/save", json=current).status_code == 409
    assert setup.path.read_bytes().endswith(b"# external change\n")


def test_running_station_and_registered_identity_cannot_be_overwritten(setup_api, node):
    setup, _, client = setup_api
    values = payload(setup, node)
    assert client.post("/api/save", json=values).status_code == 200
    values = payload(setup, node)
    root = setup.base.nodes["station"].data_dir
    original = setup.path.read_bytes()
    with FileLock(root / ".instance.lock", timeout=0):
        result = client.post("/api/save", json=values)
        assert result.status_code == 409
        assert "正在使用" in result.text
    (root / "registration.key").write_text("a" * 64)
    values["settings"]["station_id"] = "changed-identity"
    assert client.post("/api/save", json=values).status_code == 409
    assert setup.path.read_bytes() == original


def test_remote_requires_tls_and_invalid_inputs_are_not_reflected(setup_api, node):
    setup, _, client = setup_api
    values = payload(setup, node, platform_address="192.168.1.20:45101")
    result = client.post("/api/save", json=values)
    assert result.status_code == 422
    values = payload(setup, node)
    values["token"] = "SECRET_INVALID_TOKEN"
    result = client.post("/api/save", json=values)
    assert result.status_code == 422
    assert "SECRET_INVALID_TOKEN" not in result.text
    values = payload(setup, node)
    values["settings"]["tls"] = True
    assert client.post("/api/test", json=values).status_code == 409
    assert not setup.path.exists()


def test_health_check_does_not_register_and_start_registers_then_cleans_up(
    setup_api, node, tmp_path
):
    setup, _, client = setup_api
    db = Database(tmp_path / "registration.sqlite3")
    db.migrate()
    stations = Stations(db)

    def register(server):
        add_StationGatewayServicer_to_server(Gateway(stations, node), server)

    with serve("platform", node, register):
        values = payload(setup, node)
        response = client.post("/api/test", json=values)
        assert response.status_code == 200, response.text
        assert stations.list(1)["total"] == 0
        assert not setup.path.exists()
        wrong = values | {"token": "wrong-credential" * 4}
        assert client.post("/api/test", json=wrong).status_code == 409
        response = client.post("/api/start", json=values)
        assert response.status_code == 200, response.text
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            state = client.get("/api/state").json()
            if state["status"]["connected"]:
                break
            time.sleep(0.05)
        assert state["status"]["connected"]
        assert state["identity_locked"]
        assert stations.get("station-local")["online"]
        key = (setup.base.nodes["station"].data_dir / "registration.key").read_bytes()
        assert client.post("/api/save", json=payload(setup, node)).status_code == 409
        stopped = client.post("/api/stop", json={})
        assert stopped.status_code == 200
        assert not stopped.json()["status"]["running"]
        assert not setup.runtime.thread.is_alive()
        assert not setup.runtime.agent.thread.is_alive()
        assert (setup.base.nodes["station"].data_dir / "registration.key").read_bytes() == key


def test_connection_check_rejects_wrong_platform_identity(setup_api, node):
    setup, _, client = setup_api
    with serve("platform", node):
        response = client.post("/api/test", json=payload(setup, node, platform_id="other-platform"))
        assert response.status_code == 409
        assert "其他服务" in response.text
        assert not setup.path.exists()


def test_existing_custom_listener_settings_survive_save(setup_modules, tmp_path, node):
    configuration, web = setup_modules
    path = tmp_path / "station.toml"
    config = configuration.defaults(path)
    config.nodes["station"].bind = "127.0.0.1:45105"
    config.nodes["station"].endpoint.token_env = "CUSTOM_TOKEN"
    path.write_text(configuration.encode(config), encoding="utf-8")
    setup = web.Setup(path)
    try:
        setup.action("save", payload(setup, node))
        saved = load(path)
        assert saved.nodes["station"].bind == "127.0.0.1:45105"
        assert saved.nodes["station"].endpoint.token_env == "CUSTOM_TOKEN"
    finally:
        setup.close()


def test_platform_connection_guidance_contains_no_credential_or_private_paths(node, tmp_path):
    db = Database(tmp_path / "platform.sqlite3")
    db.migrate()
    app = FastAPI()
    app.include_router(station_routes(Stations(db), node))
    with TestClient(app) as client:
        result = client.get("/api/stations/connection/setup")
        assert result.status_code == 200
        assert result.json() == {
            "platform_id": node.service_id,
            "platform_address": node.endpoint.address,
            "local_only": True,
            "tls": False,
            "token_env": "IVISTEK_RPC_TOKEN",
        }
        assert os.environ["IVISTEK_RPC_TOKEN"] not in result.text
        assert str(tmp_path) not in json.dumps(result.json())
