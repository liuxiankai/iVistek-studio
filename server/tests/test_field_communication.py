"""Field commands, frozen results, real TCP/WebSocket transports and bounded disconnects."""

import base64
import copy
import importlib
import json
import os
import socket
import ssl
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from types import SimpleNamespace
from uuid import uuid4

import grpc
import psutil
import pytest
from conftest import free_port
from ivistek_contracts.v1 import station_pb2 as pb
from ivistek_contracts.v1.station_pb2_grpc import (
    StationGatewayStub,
    add_StationGatewayServicer_to_server,
)
from ivistek_platform.modules.detection.field import FieldGateway
from ivistek_platform.modules.detection.service import InputFrame
from ivistek_platform.modules.projects.models import BusinessError
from ivistek_platform.modules.stations.communication import CommunicationInput, Communications
from ivistek_platform.modules.stations.diagnostics import DiagnosticInput
from ivistek_platform.modules.stations.models import SourceInput, StationConfigInput
from ivistek_platform.modules.stations.rpc import Gateway
from ivistek_runtime.field import MAX_COMMAND, MAX_IMAGE_REPLY, FieldCommand, FieldConfig
from ivistek_runtime.health import serve
from ivistek_runtime.rpc import connect
from pydantic import ValidationError
from test_detection import dataset as dataset
from test_detection import evaluation as evaluation
from test_detection import inference as inference
from test_detection import live as live_fixture
from test_detection import publish
from test_detection import services as services
from test_detection import trainer as trainer
from test_detection import training as training
from test_stations import wait_until
from test_tls import certificates as certificates_fixture
from websockets.sync.client import connect as websocket_connect

TOKEN = "field-test-credential-" + "a" * 32
live = live_fixture
certificates = certificates_fixture


@pytest.fixture
def field(live):
    repository, runtime, stations, heartbeat, values = live
    communications = Communications(repository.db)
    settings = CommunicationInput(
        request_id=uuid4(),
        revision=0,
        enabled=True,
        token=TOKEN,
        tcp_port=free_port(),
        twin_enabled=True,
        twin_port=free_port(),
    )
    communications.save(heartbeat.identity.station_id, settings)
    heartbeat.field_revision = 1
    heartbeat.field_protocol = 1
    heartbeat.field_state = "listening"
    stations.heartbeat(heartbeat)
    gateway = FieldGateway(repository, runtime)
    stations.field = gateway
    app = repository.save(values.model_copy(update={"external_code": "VALVE_A"}))
    return gateway, communications, settings, app


def command(live, request_id, kind="start", **changes):
    payload = {"version": 1, "type": kind, "request_id": str(request_id)}
    if kind == "start":
        payload |= {"code": "VALVE_A", "product_id": "SN001"}
    payload.update(changes)
    return pb.FieldCommandRequest(
        identity=live[3].identity, field_revision=1, command_json=json.dumps(payload)
    )


def test_field_config_private_idempotent_and_conflicting(field, live):
    _, communications, settings, _ = field
    station_id = live[3].identity.station_id
    saved = communications.get(station_id)
    assert saved["has_token"] and "token" not in saved
    assert TOKEN not in json.dumps(saved)
    assert saved["applied_revision"] == saved["revision"] == 1
    assert communications.save(station_id, settings) == saved
    for change in ({"host": "localhost"}, {"token": "short"}, {"twin_port": settings.tcp_port}):
        with pytest.raises(BusinessError) as error:
            communications.save(
                station_id,
                settings.model_copy(update={"request_id": uuid4(), "revision": 1, **change}),
            )
        assert error.value.status == 422
    with pytest.raises(BusinessError):
        communications.save(station_id, settings.model_copy(update={"tcp_port": free_port()}))
    with pytest.raises(BusinessError):
        communications.save(station_id, settings.model_copy(update={"request_id": uuid4()}))
    retained = settings.model_copy(update={"revision": 1, "request_id": uuid4(), "token": None})
    assert communications.save(station_id, retained)["revision"] == 2
    assignment = live[2].heartbeat(live[3])
    assert FieldConfig.model_validate_json(assignment.field_config_json).token == TOKEN


def test_concurrent_start_replay_conflicts_and_stop_is_scoped(field, live):
    gateway, _, _, app = field
    repository = live[0]
    request_id = uuid4()
    request = command(live, request_id)
    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(lambda _: gateway.command(request), range(4)))
    assert len({value["session_id"] for value in results}) == 1
    assert repository.sessions(app["id"], 1)["total"] == 1
    assert results[0]["product_id"] == "SN001" and not results[0]["valid"]
    for change in ({"product_id": "SN002"}, {"code": "OTHER"}):
        with pytest.raises(BusinessError) as error:
            gateway.command(command(live, request_id, **change))
        assert error.value.status == 409
    replacement = gateway.command(command(live, uuid4()))
    assert replacement["replaces_session_id"] == results[0]["session_id"]
    stopped = gateway.command(command(live, request_id, "stop"))
    assert stopped["terminal"] and stopped["result"] is None
    assert stopped["end_reason"] == "replaced"
    assert stopped["replaced_by_session_id"] == replacement["session_id"]
    newer = gateway.command(command(live, uuid4()))
    gateway.command(command(live, request_id, "stop"))
    assert repository.get_session(newer["session_id"])["state"] == "loading"
    assert gateway.command(request)["state"] == "stopped"
    repository.finish(newer["session_id"], "stopped")
    repository.delete(app["id"], 1)
    assert gateway.command(request)["session_id"] == results[0]["session_id"]
    with pytest.raises(BusinessError) as error:
        gateway.command(command(live, uuid4()))
    assert error.value.status == 404


def test_unique_station_code_and_no_cross_station_or_boot_access(field, live):
    gateway, _, _, app = field
    repository, _, _, heartbeat, values = live
    with pytest.raises(BusinessError):
        repository.save(
            values.model_copy(update={"external_code": "VALVE_A", "request_id": uuid4()})
        )
    repository.save(
        values.model_copy(
            update={"external_code": "VALVE_A", "request_id": uuid4(), "revision": 1}
        ),
        app["id"],
    )
    request = command(live, uuid4())
    for key, value in (
        ("boot_id", uuid4().hex),
        ("registration_key", "x" * 64),
        ("station_id", "unknown"),
    ):
        forged = pb.FieldCommandRequest()
        forged.CopyFrom(request)
        setattr(forged.identity, key, value)
        with pytest.raises(BusinessError):
            gateway.command(forged)
    stale = command(live, uuid4())
    stale.field_revision = 0
    with pytest.raises(BusinessError):
        gateway.command(stale)
    with pytest.raises(BusinessError):
        gateway.command(command(live, uuid4(), "status"))
    assert heartbeat.field_revision == 1


def test_config_change_interrupts_external_session_and_rejects_old_revision(field, live):
    gateway, communications, settings, _ = field
    request_id = uuid4()
    result = gateway.command(command(live, request_id))
    communications.save(
        live[3].identity.station_id,
        settings.model_copy(update={"request_id": uuid4(), "revision": 1, "token": None}),
    )
    assert live[0].get_session(result["session_id"])["state"] == "failed"
    with pytest.raises(BusinessError):
        gateway.command(command(live, request_id, "status"))
    query = command(live, request_id, "status")
    query.field_revision = 2
    result = gateway.command(query)
    assert result["terminal"] and not result["valid"] and result["result"] is None


def test_freshness_invalidates_previous_observation_and_keeps_product_identity(field, live):
    gateway = field[0]
    repository, runtime, *_ = live
    request_id = uuid4()
    result = gateway.command(command(live, request_id))
    with repository.db.connect() as connection:
        row = repository.require_session(connection, result["session_id"])
    runtime.prepare(row)
    assert publish(live, row) and runtime.evaluate(row)
    fresh = gateway.command(command(live, request_id, "status"))
    assert fresh["valid"] and fresh["result"]["scene"]["counts"]
    assert "jpeg_base64" not in fresh["result"]
    with runtime.lock:
        output = runtime.outputs[row["id"]]
        runtime.outputs[row["id"]] = type(output)(
            InputFrame(output.frame.jpeg, 1, time.monotonic() - 9), output.data
        )
    stale = gateway.command(command(live, request_id, "status"))
    assert not stale["valid"] and stale["result"] is None
    assert stale["event_id"] != fresh["event_id"]
    assert stale["product_id"] == fresh["product_id"] == "SN001"


def test_completed_assembly_verdict_survives_runtime_cleanup(field, live):
    gateway, _, _, app = field
    repository, runtime, _, _, values = live
    category = repository.model_categories(
        values.plans[0].project_id.hex, values.plans[0].model_id.hex
    )[0]
    config = {
        "parts": [
            {
                "id": "valve",
                "name": "Valve",
                "category_id": category["id"],
                "box": [0.1, 0.2, 0.3, 0.4],
            }
        ],
        "steps": [{"id": "check", "name": "Install", "required": ["valve"]}],
    }
    repository.save(
        values.model_copy(
            update={
                "request_id": uuid4(),
                "revision": 1,
                "external_code": "VALVE_A",
                "plans": [
                    values.plans[0].model_copy(
                        update={"plugin_id": "brake_valve", "plugin_config": config}
                    )
                ],
            }
        ),
        app["id"],
    )
    request_id = uuid4()
    initial = gateway.command(command(live, request_id))
    with repository.db.connect() as connection:
        row = repository.require_session(connection, initial["session_id"])
    runtime.prepare(row)
    for sequence in range(1, 4):
        assert publish(live, row, sequence) and runtime.evaluate(row)
    runtime.monitor_once()
    result = gateway.command(command(live, request_id, "status"))
    assert result["terminal"] and result["valid"] and result["state"] == "completed"
    assert result["result"]["scene"]["outcome"] == "pass"
    assert gateway.command(command(live, request_id, "stop"))["state"] == "completed"


@pytest.mark.parametrize(
    "changes",
    [
        {"version": True},
        {"version": 1.0},
        {"version": 2},
        {"unexpected": 1},
        {"request_id": "bad"},
        {"code": "中文"},
        {"product_id": ""},
        {"product_id": "S\x00N"},
        {"type": "stop"},
        {"include_image": True},
        {"include_image": "true"},
        {"include_image": 1},
    ],
)
def test_strict_command_contract(changes):
    with pytest.raises(ValidationError):
        FieldCommand.model_validate_json(
            json.dumps(
                {
                    "version": 1,
                    "type": "start",
                    "request_id": str(uuid4()),
                    "code": "A",
                    "product_id": "S",
                    **changes,
                }
            )
        )


@pytest.fixture
def gateway_node(node, tmp_path):
    return node.model_copy(
        update={
            "data_dir": tmp_path / "field-gateway",
            "endpoint": node.endpoint.model_copy(update={"address": f"127.0.0.1:{free_port()}"}),
        }
    )


@pytest.fixture
def bridge(field, live, gateway_node, root, monkeypatch):
    node = gateway_node
    monkeypatch.syspath_prepend(str(root / "station/src"))
    module = importlib.import_module("ivistek_station.communication")
    bridge = module.FieldBridge(node, node.endpoint, live[3].identity)
    raw = json.dumps(field[2].model_dump(exclude={"revision", "request_id"}))
    with serve(
        "platform",
        node,
        lambda server: add_StationGatewayServicer_to_server(Gateway(live[2], node), server),
    ):
        bridge.apply(1, raw, time.monotonic() + 60)
        bridge.start()
        try:
            wait_until(lambda: bridge.status()[1] == "listening")
            yield bridge
        finally:
            bridge.close()
            assert not bridge.thread.is_alive()
            assert not bridge.clients


def encode(value):
    return json.dumps(value).encode() + b"\n"


@contextmanager
def controller(port, token=TOKEN):
    with socket.create_connection(("127.0.0.1", port), timeout=6) as client:
        with client.makefile("rb") as stream:
            client.sendall(encode({"version": 1, "type": "auth", "token": token}))
            yield client, stream, json.loads(stream.readline())


def test_real_tcp_trigger_twin_readonly_subscription_and_reconnect(field, live, bridge):
    port, twin_port = field[2].tcp_port, field[2].twin_port
    request_id = uuid4()
    start = json.loads(
        command(
            live, request_id, inspection_item="default", attributes={"batch": "B-42"}
        ).command_json
    )
    with controller(port, "wrong") as (_, stream, reply):
        assert reply["code"] == 401
        assert stream.readline() == b""
    with controller(port) as (client, stream, ready):
        assert ready["type"] == "ready" and not ready["readonly"]
        data = encode(start)
        client.sendall(data[:12])
        client.sendall(data[12:])
        initial = json.loads(stream.readline())
        assert initial["type"] == "snapshot" and initial["product_id"] == "SN001"
        assert initial["plan_id"] == "default" and initial["attributes"] == {"batch": "B-42"}
        with websocket_connect(f"ws://127.0.0.1:{twin_port}") as twin:
            twin.send(json.dumps({"version": 1, "type": "auth", "token": TOKEN}))
            assert json.loads(twin.recv(timeout=5))["readonly"]
            twin.send(json.dumps(start))
            assert json.loads(twin.recv(timeout=5))["code"] == 403
            time.sleep(0.06)
            twin.send(
                json.dumps({"version": 1, "type": "subscribe", "request_id": str(request_id)})
            )
            assert json.loads(twin.recv(timeout=5))["session_id"] == initial["session_id"]
            with live[0].db.connect() as connection:
                row = live[0].require_session(connection, initial["session_id"])
            live[1].prepare(row)
            assert publish(live, row) and live[1].evaluate(row)
            observed = None
            for _ in range(4):
                observed = json.loads(twin.recv(timeout=5))
                if observed.get("valid"):
                    break
            assert observed["valid"] and observed["result"]["detections"]
            live[0].finish(initial["session_id"], "failed", "camera disconnected")
            terminal = json.loads(twin.recv(timeout=5))
            assert terminal["terminal"] and not terminal["valid"] and terminal["result"] is None
    with controller(port) as (client, stream, _):
        client.sendall(encode(start))
        replay = json.loads(stream.readline())
        assert replay["session_id"] == initial["session_id"] and replay["state"] == "failed"


def test_image_subscription_pairs_frames_heartbeats_reconnects_and_clears_on_replacement(
    field,
    live,
    bridge,
):
    gateway = field[0]
    request_id = uuid4()
    initial = gateway.command(command(live, request_id))
    with live[0].db.connect() as connection:
        row = live[0].require_session(connection, initial["session_id"])
    live[1].prepare(row)
    assert publish(live, row) and live[1].evaluate(row)
    subscribe = {
        "version": 1,
        "type": "subscribe",
        "request_id": request_id.hex,
        "include_image": True,
    }
    with controller(field[2].tcp_port) as (client, stream, ready):
        assert not ready["capabilities"]["images"]
        client.sendall(encode(subscribe))
        assert json.loads(stream.readline())["code"] == 422
    for reconnect in (False, True):
        with websocket_connect(f"ws://127.0.0.1:{field[2].twin_port}", proxy=None) as twin:
            twin.send(json.dumps({"version": 1, "type": "auth", "token": TOKEN}))
            assert json.loads(twin.recv(timeout=5))["capabilities"]["images"]
            twin.send(json.dumps(subscribe))
            value = json.loads(twin.recv(timeout=5))
            assert value["image_valid"] and value["image_requested"]
            assert value["session_id"] == initial["session_id"]
            assert value["result"]["session_id"] == initial["session_id"]
            assert value["result"]["sequence"] == 1
            assert (
                base64.b64decode(value["result"]["jpeg_base64"], validate=True)
                == live[1].outputs[row["id"]].frame.jpeg
            )
            assert 0 < value["image_remaining_ms"] <= 8000
            if not reconnect:
                heartbeat = json.loads(twin.recv(timeout=4))
                assert heartbeat["event_id"] == value["event_id"]
                assert 0 < heartbeat["image_remaining_ms"] < value["image_remaining_ms"]
            else:
                newer = gateway.command(command(live, uuid4(), product_id="NEXT"))
                stopped = json.loads(twin.recv(timeout=5))
                assert stopped["terminal"] and stopped["end_reason"] == "replaced"
                assert not stopped["image_valid"] and stopped["result"]["detections"] == []
                assert stopped["judgment"] == {"version": 1, "scope": "final", "outcome": "pass"}
                assert "jpeg_base64" not in stopped["result"]
                assert stopped["product_id"] == "SN001"
                assert stopped["replaced_by_session_id"] == newer["session_id"]
    assert live[0].sessions(field[3]["id"], 1)["total"] == 2


@pytest.mark.parametrize("ending", ["expired", "stopped", "failed"])
def test_opted_image_clears_for_expiry_and_all_terminal_states(field, live, ending):
    gateway = field[0]
    request_id = uuid4()
    initial = gateway.command(command(live, request_id))
    with live[0].db.connect() as connection:
        row = live[0].require_session(connection, initial["session_id"])
    runtime = live[1]
    runtime.prepare(row)
    assert publish(live, row) and runtime.evaluate(row)
    fresh = gateway.command(command(live, request_id, "status", include_image=True))
    assert fresh["image_valid"] and fresh["result"]["jpeg_base64"]
    default = gateway.command(command(live, request_id, "status"))
    assert not default["image_requested"] and not default["image_valid"]
    assert "jpeg_base64" not in default["result"]
    if ending == "expired":
        with runtime.lock:
            output = runtime.outputs[row["id"]]
            runtime.outputs[row["id"]] = type(output)(
                InputFrame(output.frame.jpeg, 1, time.monotonic() - 9),
                output.data,
            )
    else:
        live[0].finish(row["id"], ending)
    result = gateway.command(command(live, request_id, "status", include_image=True))
    assert result["image_requested"] and not result["image_valid"]
    assert result["image_remaining_ms"] == 0
    if ending == "stopped":
        assert result["valid"] and result["judgment"]["scope"] == "final"
        assert "jpeg_base64" not in result["result"]
    else:
        assert not result["valid"] and result["result"] is None


def test_station_image_reply_limits_identity_and_rpc_elapsed_lifetime(
    field, live, bridge, monkeypatch
):
    request_id = uuid4()
    initial = field[0].command(command(live, request_id))
    with live[0].db.connect() as connection:
        row = live[0].require_session(connection, initial["session_id"])
    live[1].prepare(row)
    assert publish(live, row) and live[1].evaluate(row)
    query = command(live, request_id, "status", include_image=True)
    original = field[0].command(query)
    parsed = FieldCommand.model_validate_json(query.command_json)
    payload, delay = original, 0

    def rpc(*args, **kwargs):
        if delay:
            time.sleep(delay)
        return SimpleNamespace(payload_json=json.dumps(payload))

    monkeypatch.setattr(bridge, "stub", SimpleNamespace(FieldCommand=rpc))
    for change in ("session", "station", "lifetime", "oversize"):
        payload = copy.deepcopy(original)
        if change == "session":
            payload["result"]["session_id"] = "wrong"
        elif change == "station":
            payload["station_id"] = "wrong"
        elif change == "lifetime":
            payload["image_remaining_ms"] = True
        else:
            payload["result"]["jpeg_base64"] = "x" * MAX_IMAGE_REPLY
        assert bridge.invoke(parsed, bridge.desired)["code"] == 503
    payload = copy.deepcopy(original)
    payload["image_remaining_ms"] = 1
    delay = 0.02
    expired = bridge.invoke(parsed, bridge.desired)
    assert not expired["valid"] and not expired["image_valid"]
    assert expired["result"] is None and expired["image_remaining_ms"] == 0
    assert expired["judgment"]["scope"] == "none"


def test_controller_example_real_tcp_retries_original_request(field, live, bridge, root):
    request_id = uuid4()
    base = [sys.executable, str(root / "station/examples/controller_client.py")]
    args = [
        "--station-id",
        live[3].identity.station_id,
        "--port",
        str(field[2].tcp_port),
        "--request-id",
        str(request_id),
    ]
    replies = []
    for action in ("start", "start", "status", "subscribe", "stop"):
        extra = ["--code", "VALVE_A", "--product-id", "EXAMPLE"] if action == "start" else []
        process = subprocess.run(
            base + [action, *args, *extra, "--seconds", "3"],
            env=os.environ | {"IVISTEK_FIELD_TOKEN": TOKEN, "PYTHONUTF8": "1"},
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=15,
        )
        assert process.returncode == 0, process.stderr
        assert TOKEN not in process.stdout + process.stderr
        replies.extend(json.loads(line) for line in process.stdout.splitlines())
    assert len({reply["session_id"] for reply in replies}) == 1
    assert replies[-1]["state"] == "stopped"
    assert live[0].sessions(field[3]["id"], 1)["total"] == 1


def test_transport_invalid_input_lease_loss_rebind_and_client_limit(field, bridge):
    port = field[2].tcp_port
    with controller(port) as (client, stream, _):
        client.sendall(b'{"broken":true}\n')
        assert json.loads(stream.readline())["code"] == 422
        client.sendall(b"x" * (MAX_COMMAND + 20) + b"\n")
        assert stream.readline() == b""
    connections = []
    try:
        for _ in range(8):
            sock = socket.create_connection(("127.0.0.1", port), timeout=3)
            connections.append(sock)
            wait_until(lambda: len(bridge.clients) == len(connections))
        with controller(port) as (_, _, reply):
            assert reply["code"] == 429
    finally:
        for sock in connections:
            sock.close()
    wait_until(lambda: not bridge.clients)
    with controller(port) as (_, stream, _):
        bridge.pause()
        wait_until(lambda: bridge.status()[1] == "paused")
        assert stream.readline() == b""
    with pytest.raises(OSError):
        socket.create_connection(("127.0.0.1", port), timeout=0.3)
    bridge.apply(*bridge.desired, time.monotonic() + 60)
    wait_until(lambda: bridge.status()[1] == "listening")
    with controller(port) as (_, _, ready):
        assert ready["type"] == "ready"


def test_delayed_subscription_cannot_overtake_stop_response(field, live, bridge, monkeypatch):
    original = bridge.invoke
    entered, release, stopping = threading.Event(), threading.Event(), threading.Event()

    def delayed(command, version):
        value = original(command, version)
        if command.type == "status" and not entered.is_set():
            value["event_id"] = "delayed-observation"
            entered.set()
            assert release.wait(5)
        if command.type == "stop":
            stopping.set()
        return value

    monkeypatch.setattr(bridge, "invoke", delayed)
    request_id = uuid4()
    try:
        with controller(field[2].tcp_port) as (client, stream, _):
            client.sendall(encode(json.loads(command(live, request_id).command_json)))
            assert json.loads(stream.readline())["state"] == "loading"
            assert entered.wait(5)
            client.sendall(encode({"version": 1, "type": "stop", "request_id": str(request_id)}))
            stopping.wait(0.25)
            release.set()
            responses = [json.loads(stream.readline()), json.loads(stream.readline())]
            assert not responses[0]["terminal"]
            assert responses[1]["state"] == "stopped" and responses[1]["terminal"]
    finally:
        release.set()


def test_rpc_requires_credentials(field, live, gateway_node):
    node = gateway_node
    with serve(
        "platform",
        node,
        lambda server: add_StationGatewayServicer_to_server(Gateway(live[2], node), server),
    ):
        with connect(node.endpoint) as channel:
            with pytest.raises(grpc.RpcError) as error:
                StationGatewayStub(channel).FieldCommand(command(live, uuid4()), timeout=3)
            assert error.value.code() == grpc.StatusCode.UNAUTHENTICATED


def test_mutual_tls_rejects_missing_certificate_and_accepts_controller_and_twin(
    field, bridge, certificates
):
    bridge.node.endpoint.tls = certificates("field-station", True)
    config = FieldConfig.model_validate_json(bridge.desired[1])
    config.tcp_port, config.twin_port = free_port(), free_port()
    bridge.apply(2, config.model_dump_json(), time.monotonic() + 60)
    wait_until(lambda: bridge.status()[:2] == (2, "listening"))
    context = ssl.create_default_context(cafile=bridge.node.endpoint.tls.ca)
    with socket.create_connection(("127.0.0.1", config.tcp_port), timeout=4) as sock:
        try:
            with context.wrap_socket(sock, server_hostname="127.0.0.1") as secure:
                secure.sendall(encode({"version": 1, "type": "auth", "token": TOKEN}))
                assert secure.recv(1024) == b""
        except (ssl.SSLError, ConnectionError):
            pass
    certificate = certificates("controller")
    context.load_cert_chain(certificate.certificate, certificate.key)
    with socket.create_connection(("127.0.0.1", config.tcp_port), timeout=4) as sock:
        with context.wrap_socket(sock, server_hostname="127.0.0.1") as secure:
            secure.sendall(encode({"version": 1, "type": "auth", "token": TOKEN}))
            with secure.makefile("rb") as stream:
                assert json.loads(stream.readline())["type"] == "ready"
    with websocket_connect(f"wss://127.0.0.1:{config.twin_port}", ssl=context) as twin:
        twin.send(json.dumps({"version": 1, "type": "auth", "token": TOKEN}))
        assert json.loads(twin.recv(timeout=5))["readonly"]


def test_bind_failure_and_remote_without_tls_fail_closed(field, bridge):
    config = FieldConfig.model_validate_json(bridge.desired[1])
    with socket.socket() as occupied:
        occupied.bind(("127.0.0.1", 0))
        occupied.listen()
        config.tcp_port = occupied.getsockname()[1]
        bridge.apply(2, config.model_dump_json(), time.monotonic() + 60)
        wait_until(lambda: bridge.status() == (2, "error", "listen_failed"))
    config.host = "0.0.0.0"
    bridge.apply(3, config.model_dump_json(), time.monotonic() + 60)
    wait_until(lambda: bridge.status() == (3, "error", "tls_required"))
    config.host, config.tcp_port = "127.0.0.1", free_port()
    bridge.apply(4, config.model_dump_json(), time.monotonic() + 2)
    wait_until(lambda: bridge.status()[:2] == (4, "listening"))
    wait_until(lambda: bridge.status() == (4, "paused", "platform_unavailable"))
    with pytest.raises(OSError):
        socket.create_connection(("127.0.0.1", config.tcp_port), timeout=0.3)


def test_independent_station_applies_config_and_delivers_video_inference_to_controller(
    live, gateway_node, root, tmp_path
):
    repository, runtime, stations, _, values = live
    stations.field = FieldGateway(repository, runtime)
    binary = root / "station/.venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    video = tmp_path / "field.avi"
    subprocess.run(
        [
            str(binary),
            "-c",
            "import cv2,numpy as np,sys; w=cv2.VideoWriter(sys.argv[1],cv2.VideoWriter_fourcc(*'MJPG'),10,(80,60)); [w.write(np.full((60,80,3),i*3,np.uint8)) for i in range(80)]; w.release()",
            str(video),
        ],
        check=True,
        timeout=15,
    )
    config_path = tmp_path / "station.toml"
    station_root = tmp_path / "station"
    config_path.write_text(
        f'[nodes.station]\nservice_id="station-field-real"\ndata_dir="{station_root.as_posix()}"\n[nodes.station.endpoint]\naddress="127.0.0.1:{free_port()}"\n[remotes.platform]\nservice_id="{gateway_node.service_id}"\n[remotes.platform.endpoint]\naddress="{gateway_node.endpoint.address}"\n',
        encoding="utf-8",
    )
    runtime.start()
    with serve(
        "platform",
        gateway_node,
        lambda server: add_StationGatewayServicer_to_server(
            Gateway(stations, gateway_node), server
        ),
    ):
        process = subprocess.Popen(
            [str(binary), "-m", "ivistek_station", "--config", str(config_path)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        children = []
        try:
            wait_until(lambda: stations.list(1)["total"] == 2)
            source = SourceInput(id=uuid4(), name="field video", kind="file", address=str(video))
            stations.configure(
                "station-field-real",
                StationConfigInput(revision=0, request_id=uuid4(), name="field", sources=[source]),
            )
            communications = Communications(repository.db)
            settings = CommunicationInput(
                revision=0,
                request_id=uuid4(),
                enabled=True,
                token=TOKEN,
                tcp_port=free_port(),
                twin_port=free_port(),
            )
            communications.save("station-field-real", settings)
            wait_until(lambda: communications.get("station-field-real")["state"] == "listening")
            assert communications.get("station-field-real")["applied_revision"] == 1
            app = repository.save(
                values.model_copy(
                    update={
                        "station_id": "station-field-real",
                        "plans": [values.plans[0].model_copy(update={"source_id": source.id})],
                        "external_code": "REAL",
                    }
                )
            )
            request_id = uuid4().hex
            with controller(settings.tcp_port) as (client, stream, _):
                client.sendall(
                    encode(
                        {
                            "version": 1,
                            "type": "start",
                            "request_id": request_id,
                            "code": "REAL",
                            "product_id": "FIELD001",
                        }
                    )
                )
                initial = json.loads(stream.readline())
                assert initial["app_id"] == app["id"]
                deadline = time.monotonic() + 20
                while time.monotonic() < deadline:
                    observed = json.loads(stream.readline())
                    if observed.get("valid"):
                        break
                assert observed["valid"] and observed["result"]["detections"]
                assert (
                    observed["product_id"] == "FIELD001" and "jpeg_base64" not in observed["result"]
                )
                assert runtime.latest(initial["session_id"])["jpeg_base64"]
                children = [
                    child
                    for child in psutil.Process(process.pid).children(recursive=True)
                    if "ivistek_station.capture_worker" in child.cmdline()
                ]
                assert children
                client.sendall(encode({"version": 1, "type": "stop", "request_id": request_id}))
                for _ in range(5):
                    reply = json.loads(stream.readline())
                    if reply.get("terminal"):
                        break
                assert reply["state"] == "completed" and reply["valid"]
                assert reply["judgment"] == {"version": 1, "scope": "final", "outcome": "pass"}
            wait_until(lambda: not list((station_root / "capture").iterdir()))
            wait_until(lambda: all(not child.is_running() for child in children), seconds=5)
            # The same independent agent now receives a browser-issued task over
            # heartbeat RPC and loops through its actual TCP listener.
            diagnostic_request = uuid4()
            diagnostic = stations.diagnostics.create(
                "station-field-real",
                DiagnosticInput(
                    request_id=uuid4(),
                    command=FieldCommand(
                        version=1,
                        type="start",
                        request_id=diagnostic_request,
                        code="REAL",
                        product_id="COMMISSION001",
                    ),
                ),
            )

            def receipt():
                jobs = stations.diagnostics.snapshot("station-field-real")["jobs"]
                return next(
                    (
                        job
                        for job in jobs
                        if job["id"] == diagnostic["id"] and job["state"] != "pending"
                    ),
                    None,
                )

            received = wait_until(receipt)
            assert received["state"] == "succeeded", received
            commission_session = received["reply"]["session_id"]
            wait_until(lambda: runtime.latest(commission_session))
            diagnostic_state = stations.diagnostics.snapshot("station-field-real")
            assert diagnostic_state["detection"]["result"]["detections"]
            assert diagnostic_state["metrics"]["last_reply_code"] == 200
            assert diagnostic_state["metrics"]["last_command"] == "start"
            assert diagnostic_state["detection"]["product_id"] == "COMMISSION001"
            diagnostic = stations.diagnostics.create(
                "station-field-real",
                DiagnosticInput(
                    request_id=uuid4(),
                    command=FieldCommand(version=1, type="stop", request_id=diagnostic_request),
                ),
            )
            assert wait_until(receipt)["state"] == "succeeded"
            completed = repository.get_session(commission_session)
            assert completed["state"] == "completed" and completed["end_reason"] == "stopped"
            assert completed["judgment"] == {"version": 1, "scope": "final", "outcome": "pass"}
            wait_until(lambda: not list((station_root / "capture").iterdir()))
        finally:
            children.extend(psutil.Process(process.pid).children(recursive=True))
            process.terminate()
            process.wait(timeout=10)
            wait_until(lambda: all(not child.is_running() for child in children), seconds=10)
