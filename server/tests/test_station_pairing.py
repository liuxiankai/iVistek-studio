"""Exercise enrollment, native persistence, and bootstrap isolation over real local RPC."""

import importlib
import json
import os
from concurrent.futures import ThreadPoolExecutor

import grpc
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from ivistek_contracts.v1.health_pb2 import HealthRequest
from ivistek_contracts.v1.health_pb2_grpc import HealthStub
from ivistek_contracts.v1.pairing_pb2 import PairingRequest
from ivistek_contracts.v1.pairing_pb2_grpc import (
    StationPairingStub,
    add_StationPairingServicer_to_server,
)
from ivistek_platform.modules.projects.models import BusinessError
from ivistek_platform.modules.stations.pairing import Pairing, pairing_routes
from ivistek_runtime import local_connection
from ivistek_runtime.config import load
from ivistek_runtime.health import serve
from ivistek_runtime.installation.releases import write_config
from ivistek_runtime.native_credentials import prepare_credentials, read_credentials
from ivistek_runtime.native_product import default_config
from ivistek_runtime.rpc import connect


@pytest.fixture
def enrollment(node):
    service = Pairing(node)
    with serve(
        "platform", node, lambda server: add_StationPairingServicer_to_server(service, server)
    ):
        with connect(node.endpoint) as channel:
            yield service, StationPairingStub(channel), channel


def request(service, code):
    return PairingRequest(code=code, platform_id=service.node.service_id, station_id="station-test")


def test_code_is_single_use_and_does_not_authenticate_normal_rpc(enrollment):
    service, stub, channel = enrollment
    code = service.issue()["code"]
    with pytest.raises(grpc.RpcError) as failure:
        HealthStub(channel).Check(
            HealthRequest(protocol_major=1),
            timeout=2,
            metadata=(("authorization", f"Bearer {code}"),),
        )
    assert failure.value.code() == grpc.StatusCode.UNAUTHENTICATED
    with ThreadPoolExecutor(2) as executor:
        attempts = [
            executor.submit(stub.Exchange, request(service, code), timeout=2) for _ in range(2)
        ]
    successful = [attempt.result() for attempt in attempts if attempt.exception() is None]
    assert len(successful) == 1
    assert successful[0].credential == os.environ["IVISTEK_RPC_TOKEN"]
    assert (
        len([attempt for attempt in attempts if isinstance(attempt.exception(), grpc.RpcError)])
        == 1
    )


def test_reissue_expiry_attempt_limit_and_identity(enrollment):
    service, stub, _ = enrollment
    old = service.issue()["code"]
    code = service.issue()["code"]
    for value in (old, "invalid"):
        with pytest.raises(grpc.RpcError):
            stub.Exchange(request(service, value), timeout=2)
    wrong = request(service, code)
    wrong.platform_id = "different"
    with pytest.raises(grpc.RpcError):
        stub.Exchange(wrong, timeout=2)
    service.expires = 0
    with pytest.raises(grpc.RpcError):
        stub.Exchange(request(service, code), timeout=2)
    code = service.issue()["code"]
    for _ in range(10):
        with pytest.raises(grpc.RpcError):
            stub.Exchange(request(service, "x" * 32), timeout=2)
    with pytest.raises(grpc.RpcError):
        stub.Exchange(request(service, code), timeout=2)
    fresh = service.issue()["code"]
    assert stub.Exchange(request(service, fresh), timeout=2).credential


def test_issue_api_rejects_cross_origin_and_rebinding(node):
    app = FastAPI()
    app.include_router(pairing_routes(Pairing(node)))
    from fastapi.responses import JSONResponse

    @app.exception_handler(BusinessError)
    async def business_error(request, error):
        return JSONResponse({"message": error.message}, status_code=error.status)

    with TestClient(app, base_url="http://127.0.0.1:8100") as client:
        endpoint = "/api/stations/connection/pairing"
        for headers in (
            {"Origin": "https://evil.example"},
            {"Host": "evil.example"},
            {"Sec-Fetch-Site": "cross-site"},
        ):
            assert client.post(endpoint, json={}, headers=headers).status_code == 403
        assert client.get(endpoint).status_code == 405
        response = client.post(endpoint, json={}, headers={"Origin": "http://127.0.0.1:8100"})
        assert response.status_code == 200
        assert response.headers["Cache-Control"] == "no-store"
        assert os.environ["IVISTEK_RPC_TOKEN"] not in response.text


@pytest.fixture
def wizard(root, tmp_path, monkeypatch, node):
    monkeypatch.syspath_prepend(str(root / "station/src"))
    module = importlib.import_module("ivistek_station.setup.native")
    config = default_config(tmp_path / "station", "station")
    config.remotes["platform"].service_id = node.service_id
    config.remotes["platform"].endpoint = node.endpoint
    path = tmp_path / "station.toml"
    write_config(path, config)
    control = config.nodes["station"].data_dir / ".launcher"
    (control / "control").mkdir(parents=True)
    monkeypatch.delenv("IVISTEK_RPC_TOKEN")
    setup = module.NativeSetup(path, control, root / "station/src/ivistek_station/setup/static")
    monkeypatch.setenv("IVISTEK_RPC_TOKEN", "isolated-test-service-token-1234567890")
    yield setup, module
    setup.close()


def action(wizard, method, **extra):
    return {
        "settings": wizard.state()["settings"],
        "revision": wizard.revision,
        "method": method,
        **extra,
    }


def test_native_pair_test_start_and_restart_keep_secret_out_of_browser(wizard, enrollment):
    setup, module = wizard
    service, _, _ = enrollment
    code = service.issue()["code"]
    result = setup.action("test", action(setup, "code", code=code))
    assert not result["complete"]
    assert not (setup.root / "credentials.json").exists()
    result = setup.action("start", action(setup, "saved"))
    assert result["complete"]
    saved = read_credentials(setup.root / "credentials.json")
    assert saved == {"IVISTEK_RPC_TOKEN": service.node.endpoint.token()}
    assert service.node.endpoint.token() not in json.dumps(result)
    assert service.node.endpoint.token() not in setup.path.read_text(encoding="utf-8")
    restarted = module.NativeSetup(setup.path, setup.root, setup.assets)
    assert restarted.token == service.node.endpoint.token()
    assert prepare_credentials(setup.root, load(setup.path), "station") == saved
    restarted.close()


def test_local_auto_connect_is_same_account_and_health_checked(
    wizard, enrollment, tmp_path, monkeypatch
):
    setup, _ = wizard
    service, _, _ = enrollment
    monkeypatch.setattr(local_connection, "directory", lambda: tmp_path / "discovery")
    with local_connection.publish(service.node):
        result = setup.action("start", action(setup, "local"))
        assert result["complete"]
        assert service.node.endpoint.token() not in json.dumps(result)
    assert not list((tmp_path / "discovery").glob("*.json"))


def test_failed_pairing_does_not_change_configuration_or_credentials(wizard, enrollment):
    setup, _ = wizard
    original = setup.path.read_bytes()
    with pytest.raises(ValueError, match="配对码"):
        setup.action("start", action(setup, "code", code="invalid"))
    assert setup.path.read_bytes() == original
    assert not (setup.root / "credentials.json").exists()


def test_native_persistence_failure_restores_config(wizard, enrollment, monkeypatch):
    setup, module = wizard
    service, _, _ = enrollment
    original = load(setup.path)
    values = action(setup, "code", code=service.issue()["code"])
    values["settings"]["station_id"] = "changed"

    def fail(*args):
        raise OSError("disk full")

    monkeypatch.setattr(module, "save_credentials", fail)
    with pytest.raises(ValueError, match="未能保存"):
        setup.action("start", values)
    assert load(setup.path) == original
    assert not setup.result


def test_native_rejects_data_migration_and_remote_without_tls(wizard, enrollment):
    setup, _ = wizard
    values = action(setup, "local")
    values["settings"]["data_dir"] += "-other"
    with pytest.raises(ValueError, match="迁移目录"):
        setup.action("start", values)
    values = action(setup, "code", code="x" * 32)
    values["settings"]["platform_address"] = "192.168.1.20:45101"
    with pytest.raises(ValueError):
        setup.action("start", values)
