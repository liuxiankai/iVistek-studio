import importlib.util
import tomllib

import grpc
import pytest
from filelock import Timeout
from ivistek_contracts.v1 import health_pb2 as messages
from ivistek_contracts.v1 import health_pb2_grpc as protocol
from ivistek_platform.status import inspect
from ivistek_runtime.config import Deployment, Endpoint, Node, Remote, Web, compose, load
from ivistek_runtime.health import serve
from ivistek_runtime.rpc import connect, credentials
from pydantic import ValidationError


@pytest.mark.parametrize(
    "address", ["0.0.0.0:51001", "192.168.1.2:51001", "localhost:51001", "server.test:51001"]
)
def test_remote_rpc_requires_tls(address):
    with pytest.raises(ValidationError):
        Endpoint(address=address)


def test_credentials_binding_and_web_boundaries(node, monkeypatch):
    with pytest.raises(ValidationError):
        Node(**{**node.model_dump(), "bind": "0.0.0.0:51001"})
    with pytest.raises(ValidationError):
        Web(host="0.0.0.0")
    monkeypatch.delenv("IVISTEK_RPC_TOKEN")
    with pytest.raises(ValueError):
        node.endpoint.token()


def test_station_has_only_server_reference_and_no_remote_paths(root):
    deployment = load(root / "deploy/station.toml")
    assert list(deployment.nodes) == ["station"]
    assert set(deployment.remotes) == {"platform"}
    assert not hasattr(deployment.remotes["platform"], "data_dir")
    data = deployment.model_dump()
    data["remotes"]["platform"]["data_dir"] = "server-private-path"
    with pytest.raises(ValidationError):
        Deployment.model_validate(data)


def test_service_data_ownership_and_rejected_mode_field(root):
    config = load(root / "deploy/server.toml").model_dump()
    assert len(config["nodes"]) == 3
    config["nodes"]["trainer"]["data_dir"] = config["nodes"]["platform"]["data_dir"] / "nested"
    with pytest.raises(ValidationError):
        Deployment.model_validate(config)
    data = tomllib.loads((root / "deploy/station.toml").read_text(encoding="utf-8"))
    data["mode"] = "server"
    with pytest.raises(ValidationError):
        Deployment.model_validate(data)


def test_composition_keeps_storage_and_accepts_remote_training(root):
    server = load(root / "deploy/server.toml")
    station = load(root / "deploy/station.toml")
    combined = compose([server, station])
    assert set(combined.nodes) == {"platform", "trainer", "inference", "station"}
    assert not combined.remotes
    assert combined.nodes["platform"].data_dir == server.nodes["platform"].data_dir
    assert server.nodes["platform"].data_dir == root / "server/var/platform"
    assert station.nodes["station"].data_dir == root / "station/var/station"
    data = server.model_dump()
    trainer = data["nodes"].pop("trainer")
    data["remotes"]["trainer"] = {key: trainer[key] for key in ("service_id", "endpoint")}
    separated = Deployment.model_validate(data)
    assert isinstance(separated.targets()["trainer"], Remote)
    assert not hasattr(separated.targets()["trainer"], "data_dir")
    worker = Deployment(nodes={"trainer": server.nodes["trainer"]})
    assert compose([separated, worker]) == server
    with pytest.raises(ValueError, match="重复"):
        compose([server, server])
    station.remotes["platform"].service_id = "another-platform"
    with pytest.raises(ValueError, match="不匹配"):
        compose([server, station])


def test_missing_dependencies_and_conflicting_nodes_are_rejected(root):
    server = load(root / "deploy/server.toml")
    with pytest.raises(ValidationError):
        Deployment(nodes={})
    with pytest.raises(ValidationError, match="训练和推理"):
        Deployment(nodes={"platform": server.nodes["platform"]})
    station = load(root / "deploy/station.toml")
    with pytest.raises(ValidationError, match="平台连接"):
        Deployment(nodes=station.nodes)
    with pytest.raises(ValidationError, match="仅连接平台"):
        Deployment(
            nodes=station.nodes,
            remotes={
                **station.remotes,
                "trainer": Remote(service_id="trainer", endpoint=server.nodes["trainer"].endpoint),
            },
        )
    with pytest.raises(ValidationError, match="同时声明"):
        Deployment(
            nodes=server.nodes,
            remotes={
                "trainer": Remote(service_id="trainer", endpoint=server.nodes["trainer"].endpoint)
            },
        )


def test_health_auth_protocol_and_no_false_business_capabilities(node):
    with serve("platform", node), connect(node.endpoint) as channel:
        stub = protocol.HealthStub(channel)
        with pytest.raises(grpc.RpcError) as unauthenticated:
            stub.Check(messages.HealthRequest(protocol_major=1), timeout=1)
        assert unauthenticated.value.code() == grpc.StatusCode.UNAUTHENTICATED
        with pytest.raises(grpc.RpcError) as incompatible:
            stub.Check(
                messages.HealthRequest(protocol_major=9),
                timeout=1,
                metadata=credentials(node.endpoint),
            )
        assert incompatible.value.code() == grpc.StatusCode.FAILED_PRECONDITION
        reply = stub.Check(
            messages.HealthRequest(protocol_major=1), timeout=1, metadata=credentials(node.endpoint)
        )
        assert list(reply.capabilities) == ["health.v1"]
        assert inspect("platform", node).state == "online"
        assert inspect("trainer", node).state == "incompatible"
        assert (
            inspect("platform", node.model_copy(update={"service_id": "other"})).state
            == "incompatible"
        )
        with pytest.raises(Timeout), serve("platform", node):
            pytest.fail("A second process must not own the same data directory")
    assert inspect("platform", node).state == "offline"


def test_boundary_scanner_checks_station_and_shared(tmp_path, root):
    spec = importlib.util.spec_from_file_location(
        "architecture", root / "shared/tools/check_architecture.py"
    )
    checker = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(checker)
    assert checker.check(root) == []
    base = tmp_path / "station"
    source = base / "src/ivistek_station"
    source.mkdir(parents=True)
    (base / "pyproject.toml").write_text(
        '[project]\nname="ivistek-station"\ndependencies=["ivistek-trainer"]', encoding="utf-8"
    )
    (source / "invalid.py").write_text(
        "import ivistek_platform\nimport ivistek_scene_brake_valve\n", encoding="utf-8"
    )
    issues = checker.check(tmp_path)
    assert len(issues) == 3
    assert checker.forbidden("ivistek_runtime", "ivistek_platform")
    assert checker.forbidden("ivistek_contracts", "ivistek-runtime")
    assert checker.forbidden("ivistek_station", "ivistek-plugin-sdk")
    assert checker.forbidden("ivistek_plugin_sdk", "ivistek_inference")
    assert not checker.forbidden("ivistek_scene_detection", "ivistek_plugin_sdk")
    assert not checker.forbidden("ivistek_scene_detection", "ivistek_scene_detection")
