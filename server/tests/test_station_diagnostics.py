"""Real field commissioning, expiring dispatch, telemetry freshness and receipt isolation."""

import importlib
import json
import time
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from ivistek_contracts.v1 import station_pb2 as pb
from ivistek_platform.modules.projects.models import BusinessError
from ivistek_platform.modules.stations.diagnostic_live import LiveInput
from ivistek_platform.modules.stations.diagnostics import DiagnosticInput
from ivistek_runtime.field import FieldCommand
from pydantic import ValidationError
from test_field_communication import bridge as bridge_fixture
from test_field_communication import certificates as certificates_fixture
from test_field_communication import command, controller, publish
from test_field_communication import dataset as dataset
from test_field_communication import evaluation as evaluation
from test_field_communication import field as field_fixture
from test_field_communication import gateway_node as gateway_node
from test_field_communication import inference as inference
from test_field_communication import live as live_fixture
from test_field_communication import services as services
from test_field_communication import trainer as trainer
from test_field_communication import training as training
from test_stations import wait_until

live, field, bridge = live_fixture, field_fixture, bridge_fixture
certificates = certificates_fixture


@pytest.mark.parametrize("transport", ["controller", "twin"])
def test_persistent_field_connection_receives_updates_and_disconnect_does_not_stop(
    diagnostics, field, live, bridge, transport
):
    module = importlib.import_module("ivistek_station.diagnostics")
    station_id = live[3].identity.station_id
    live[3].diagnostic_protocol = 2
    live[2].heartbeat(live[3])
    worker = module.Commissioning(bridge.node.model_copy(update={"service_id": station_id}))
    owner = LiveInput(connection_id=uuid4(), action="connect", transport=transport)
    diagnostics.connection(station_id, owner)

    def pump():
        report = worker.report()
        if report:
            live[3].diagnostic_report.CopyFrom(report)
        live[3].diagnostic_live_json = worker.live.json()
        assignment = live[2].heartbeat(live[3])
        worker.live.apply(assignment.diagnostic_live_json, 1, bridge.desired[1])
        worker.apply(assignment.diagnostic_task, 1, bridge.desired[1])
        return diagnostics.snapshot(station_id)

    try:
        wait_until(lambda: pump()["live"]["state"] == "connected")
        with pytest.raises(BusinessError, match="另一个联调窗口"):
            diagnostics.connection(station_id, owner.model_copy(update={"connection_id": uuid4()}))
        request_id = uuid4()
        if transport == "twin":
            field[0].command(command(live, request_id))
        values = operation(
            request_id, "start" if transport == "controller" else "subscribe", transport
        )
        values.connection_id = owner.connection_id
        values.command.include_image = transport == "twin"
        job = diagnostics.create(station_id, values)
        receipt = wait_until(lambda: (s := pump())["jobs"][0]["state"] == "succeeded" and s)
        session_id = receipt["jobs"][0]["reply"]["session_id"]
        assert receipt["jobs"][0]["id"] == job["id"]
        with live[0].db.connect() as connection:
            row = live[0].require_session(connection, session_id)
        live[1].prepare(row)
        assert publish(live, row) and live[1].evaluate(row)
        wait_until(lambda: pump()["live"]["reply"].get("valid"))
        assert publish(live, row, sequence=2) and live[1].evaluate(row)
        snapshot = wait_until(
            lambda: (s := pump())["live"]["reply"].get("result", {}).get("sequence") == 2 and s
        )
        assert snapshot["live"]["received"] >= 3
        assert snapshot["live"]["sent"] == 1  # updates came from the same subscription
        assert snapshot["live"]["request_id"] == request_id.hex
        assert snapshot["live"]["reply"]["station_id"] == station_id
        if transport == "twin":
            assert snapshot["live"]["reply"]["image_receipt"]["received"]
        assert "jpeg_base64" not in json.dumps(snapshot["live"])
        assert field[2].token not in json.dumps(snapshot)
        # Another client replaces the product. This subscription stays on the old request.
        newer = field[0].command(command(live, uuid4()))
        ended = wait_until(lambda: (s := pump())["live"]["reply"].get("terminal") and s)
        assert ended["live"]["request_id"] == request_id.hex
        assert ended["live"]["reply"]["session_id"] == session_id
        diagnostics.connection(station_id, owner.model_copy(update={"action": "disconnect"}))
        pump()
        wait_until(lambda: json.loads(worker.live.json())["state"] == "disconnected")
        assert live[0].get_session(newer["session_id"])["state"] == "loading"
        with pytest.raises(BusinessError):
            diagnostics.connection(station_id, owner.model_copy(update={"action": "renew"}))
        with pytest.raises(BusinessError):
            diagnostics.create(
                station_id,
                operation(request_id).model_copy(update={"connection_id": owner.connection_id}),
            )
    finally:
        worker.close()


def test_live_lease_expiry_and_late_report_cannot_reopen_connection(diagnostics, field, live):
    from ivistek_runtime.diagnostics import LiveReport

    station_id = live[3].identity.station_id
    live[3].diagnostic_protocol = 2
    live[2].heartbeat(live[3])
    owner = LiveInput(connection_id=uuid4(), action="connect")
    diagnostics.connection(station_id, owner)
    lease = diagnostics.live.leases[station_id]
    live[3].diagnostic_live_json = LiveReport(
        connection_id=owner.connection_id, transport="controller", state="connected"
    ).model_dump_json()
    live[2].heartbeat(live[3])
    pending = diagnostics.create(
        station_id, operation().model_copy(update={"connection_id": owner.connection_id})
    )
    diagnostics.connection(station_id, owner.model_copy(update={"action": "disconnect"}))
    assert diagnostics.snapshot(station_id)["jobs"][0]["id"] == pending["id"]
    assert diagnostics.snapshot(station_id)["jobs"][0]["state"] == "failed"
    assert not live[2].heartbeat(live[3]).diagnostic_live_json
    assert diagnostics.snapshot(station_id)["live"]["state"] == "disconnected"
    # A closed id cannot silently reconnect, even if the browser retries.
    with pytest.raises(BusinessError):
        diagnostics.connection(station_id, owner)
    new_owner = owner.model_copy(update={"connection_id": uuid4()})
    diagnostics.connection(station_id, new_owner)
    lease = diagnostics.live.leases[station_id]
    lease.deadline = 0
    assert not live[2].heartbeat(live[3]).diagnostic_live_json
    assert diagnostics.snapshot(station_id)["live"]["state"] == "disconnected"


@pytest.fixture
def diagnostics(field, live):
    live[3].diagnostic_protocol = 1
    live[2].heartbeat(live[3])
    return live[2].diagnostics


def operation(request_id=None, kind="start", transport="controller"):
    payload = {"version": 1, "type": kind, "request_id": str(request_id or uuid4())}
    if kind == "start":
        payload |= {"code": "VALVE_A", "product_id": "TEST001"}
    return DiagnosticInput(
        request_id=uuid4(), transport=transport, command=FieldCommand.model_validate(payload)
    )


def test_dispatch_is_idempotent_exclusive_and_app_revision_is_frozen(diagnostics, field, live):
    values = operation()
    station_id = live[3].identity.station_id
    with ThreadPoolExecutor(3) as pool:
        jobs = list(pool.map(lambda _: diagnostics.create(station_id, values), range(3)))
    assert len({job["id"] for job in jobs}) == 1
    with pytest.raises(BusinessError):
        diagnostics.create(station_id, operation())
    with pytest.raises(BusinessError):
        diagnostics.create(station_id, values.model_copy(update={"transport": "twin"}))
    task = live[2].heartbeat(live[3]).diagnostic_task
    assert task.id == jobs[0]["id"] and task.expires_at > time.time()
    repository = live[0]
    repository.save(
        live[4].model_copy(
            update={
                "external_code": "VALVE_A",
                "revision": 1,
                "request_id": uuid4(),
                "confidence": 0.3,
            }
        ),
        field[3]["id"],
    )
    with pytest.raises(BusinessError, match="应用已更新"):
        field[0].command(
            pb.FieldCommandRequest(
                identity=live[3].identity, field_revision=1, command_json=task.command_json
            )
        )
    assert repository.sessions(field[3]["id"], 1)["total"] == 0


@pytest.mark.parametrize(
    "change", ["deadline", "boot", "field_revision", "station_revision", "disable", "restart"]
)
def test_pending_tasks_fail_closed_after_lifecycle_change(diagnostics, field, live, change):
    station_id = live[3].identity.station_id
    job = diagnostics.create(station_id, operation())
    task = live[2].heartbeat(live[3]).diagnostic_task
    with live[0].db.connect(write=True) as connection:
        if change == "deadline":
            connection.execute("UPDATE station_diagnostics SET expires_at=0")
        elif change == "boot":
            connection.execute("UPDATE stations SET boot_id=?", (uuid4().hex,))
        elif change == "field_revision":
            connection.execute("UPDATE stations SET field_revision=field_revision+1")
        elif change == "station_revision":
            connection.execute("UPDATE stations SET revision=revision+1")
        elif change == "disable":
            connection.execute("UPDATE stations SET enabled=0")
    if change == "restart":
        live[2].start()
    snapshot = diagnostics.snapshot(station_id)
    assert snapshot["jobs"][0]["id"] == job["id"]
    assert snapshot["jobs"][0]["state"] == "failed"
    with pytest.raises(BusinessError):
        field[0].command(
            pb.FieldCommandRequest(
                identity=live[3].identity, field_revision=1, command_json=task.command_json
            )
        )
    assert live[0].sessions(field[3]["id"], 1)["total"] == 0


def test_real_tcp_and_websocket_commissioning_reports_and_deduplicates(
    diagnostics, field, live, bridge, root, monkeypatch
):
    monkeypatch.syspath_prepend(str(root / "station/src"))
    module = importlib.import_module("ivistek_station.diagnostics")
    commissioning = module.Commissioning(
        bridge.node.model_copy(update={"service_id": live[3].identity.station_id})
    )
    station_id = live[3].identity.station_id
    original = operation()
    session_id = ""
    try:
        for values in (
            original,
            operation(original.command.request_id, "subscribe", "twin"),
            operation(original.command.request_id, "stop"),
        ):
            diagnostics.create(station_id, values)
            task = live[2].heartbeat(live[3]).diagnostic_task
            commissioning.apply(task, 1, bridge.desired[1])
            report = wait_until(
                lambda task=task: (value := commissioning.report())
                and value.id == task.id
                and value
            )
            assert not report.error_code
            live[3].diagnostic_report.CopyFrom(report)
            assert not live[2].heartbeat(live[3]).diagnostic_task.id
            snapshot = diagnostics.snapshot(station_id)
            job = snapshot["jobs"][0]
            assert job["state"] == "succeeded"
            if not session_id:
                session_id = job["reply"]["session_id"]
            assert job["reply"]["session_id"] == session_id
            commissioning.apply(task, 1, bridge.desired[1])
            assert commissioning.report() == report and commissioning.future is None
        assert live[0].sessions(field[3]["id"], 1)["total"] == 1
        assert (
            live[0].get_session(session_id)["context"]["external_trigger"]["origin"] == "diagnostic"
        )
        assert live[0].get_session(session_id)["state"] == "stopped"
        assert diagnostics.create(station_id, original)["state"] == "succeeded"
        assert "token" not in json.dumps(snapshot)
    finally:
        commissioning.close()


def test_image_commissioning_decodes_but_persists_only_receipt(diagnostics, field, live, bridge):
    module = importlib.import_module("ivistek_station.diagnostics")
    station_id = live[3].identity.station_id
    commissioning = module.Commissioning(bridge.node.model_copy(update={"service_id": station_id}))
    request_id = uuid4()
    initial = field[0].command(command(live, request_id))
    with live[0].db.connect() as connection:
        row = live[0].require_session(connection, initial["session_id"])
    live[1].prepare(row)
    assert publish(live, row) and live[1].evaluate(row)
    values = operation(request_id, "subscribe", "twin")
    values.command.include_image = True
    try:
        diagnostics.create(station_id, values)
        task = live[2].heartbeat(live[3]).diagnostic_task
        report = commissioning.execute(task, 1, bridge.desired[1])
        assert not report.error_code
        receipt = json.loads(report.reply_json)
        assert receipt["image_receipt"] == {
            "received": True,
            "bytes": len(live[1].outputs[row["id"]].frame.jpeg),
            "sequence": 1,
        }
        assert "jpeg_base64" not in report.reply_json
        live[3].diagnostic_report.CopyFrom(report)
        live[2].heartbeat(live[3])
        stored = diagnostics.snapshot(station_id)["jobs"][0]
        assert stored["state"] == "succeeded"
        assert stored["reply"]["image_receipt"] == receipt["image_receipt"]
        assert "jpeg_base64" not in json.dumps(stored)
    finally:
        commissioning.close()


def test_controller_diagnostic_rejects_image_opt_in():
    with pytest.raises(ValidationError):
        DiagnosticInput(
            request_id=uuid4(),
            transport="controller",
            command=FieldCommand(version=1, type="status", request_id=uuid4(), include_image=True),
        )


def test_forged_receipt_and_invalid_metrics_do_not_replace_a_pending_job(diagnostics, live):
    job = diagnostics.create(live[3].identity.station_id, operation())
    live[3].diagnostic_report.CopyFrom(
        pb.DiagnosticReport(
            id=job["id"],
            reply_json=json.dumps(
                {
                    "version": 1,
                    "type": "snapshot",
                    "session_id": uuid4().hex,
                    "station_id": live[3].identity.station_id,
                    "request_id": uuid4().hex,
                }
            ),
        )
    )
    with pytest.raises(BusinessError):
        live[2].heartbeat(live[3])
    live[3].ClearField("diagnostic_report")
    for raw in (
        '{"controller_clients":9}',
        '{"last_elapsed_ms":NaN}',
        '{"token":"secret"}',
        '{"controller_clients":5,"twin_clients":4}',
    ):
        live[3].field_metrics_json = raw
        with pytest.raises(BusinessError):
            live[2].heartbeat(live[3])
    assert diagnostics.snapshot(live[3].identity.station_id)["jobs"][0]["state"] == "pending"


def test_telemetry_counts_only_authenticated_clients_and_clears_offline(
    diagnostics, field, live, bridge
):
    with controller(field[2].tcp_port) as (_, _, ready):
        assert ready["type"] == "ready"
        wait_until(lambda: json.loads(bridge.metrics_json())["controller_clients"] == 1)
        live[3].field_metrics_json = bridge.metrics_json()
        live[2].heartbeat(live[3])
        assert (
            diagnostics.snapshot(live[3].identity.station_id)["metrics"]["controller_clients"] == 1
        )
    wait_until(lambda: json.loads(bridge.metrics_json())["controller_clients"] == 0)
    with live[0].db.connect(write=True) as connection:
        connection.execute("UPDATE stations SET last_seen=0")
    snapshot = diagnostics.snapshot(live[3].identity.station_id)
    assert not snapshot["online"] and snapshot["metrics"] is None and snapshot["captures"] == []


def test_readonly_and_reserved_identifier_cannot_be_submitted_by_browser():
    with pytest.raises(ValidationError):
        operation(transport="twin")
    values = operation().model_dump()
    values["command"]["diagnostic_id"] = uuid4()
    with pytest.raises(ValidationError):
        DiagnosticInput.model_validate(values)


def test_commissioning_uses_mutual_tls_and_reports_auth_failure(
    diagnostics, field, live, bridge, certificates, root, monkeypatch
):
    monkeypatch.syspath_prepend(str(root / "station/src"))
    from ivistek_station.diagnostics import Commissioning

    # Gateway keeps its own RPC endpoint; only the field listener gets TLS here.
    bridge.node = bridge.node.model_copy(deep=True)
    bridge.node.service_id = live[3].identity.station_id
    bridge.node.endpoint.tls = certificates("station-field", True, True)
    settings = field[2].model_copy(update={"request_id": uuid4(), "revision": 1})
    field[1].save(live[3].identity.station_id, settings)
    live[3].field_revision = 2
    assignment = live[2].heartbeat(live[3])
    bridge.apply(2, assignment.field_config_json, time.monotonic() + 60)
    wait_until(lambda: bridge.status()[:2] == (2, "listening"))
    runner = Commissioning(bridge.node)
    try:
        for transport in ("controller", "twin"):
            values = operation(kind="status", transport=transport)
            diagnostics.create(live[3].identity.station_id, values)
            task = live[2].heartbeat(live[3]).diagnostic_task
            report = runner.execute(task, 2, assignment.field_config_json)
            assert report.error_code == "", report
            assert (
                json.loads(report.reply_json)["code"] == 404
            )  # Unknown request, real platform reply.
            live[3].diagnostic_report.CopyFrom(report)
            live[2].heartbeat(live[3])
        diagnostics.create(live[3].identity.station_id, operation(kind="status"))
        task = live[2].heartbeat(live[3]).diagnostic_task
        raw = json.loads(assignment.field_config_json)
        raw["token"] = "wrong" * 10
        report = runner.execute(task, 2, json.dumps(raw))
        assert report.error_code == "auth_failed" and report.reply_json == "{}"
        expired = pb.DiagnosticTask()
        expired.CopyFrom(task)
        expired.expires_at = 0
        assert runner.execute(expired, 2, assignment.field_config_json).error_code == "expired"
    finally:
        runner.close()


def test_completed_receipt_is_immutable_and_history_is_bounded(diagnostics, live):
    station_id = live[3].identity.station_id
    for _ in range(102):
        job = diagnostics.create(station_id, operation(kind="status"))
        live[3].diagnostic_report.CopyFrom(pb.DiagnosticReport(id=job["id"], error_code="timeout"))
        live[2].heartbeat(live[3])
    assert len(diagnostics.snapshot(station_id)["jobs"]) == 20
    with live[0].db.connect() as connection:
        assert connection.execute("SELECT count(*) FROM station_diagnostics").fetchone()[0] == 100
    live[3].diagnostic_report.error_code = "auth_failed"
    live[2].heartbeat(live[3])
    assert "超时" in diagnostics.snapshot(station_id)["jobs"][0]["error"]
