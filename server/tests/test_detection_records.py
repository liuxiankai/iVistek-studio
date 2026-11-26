"""Generic record queries, paired frames, retention and fail-closed transactions."""

import json
import sqlite3
import time
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from ivistek_platform.modules.detection.models import StartInput
from ivistek_platform.modules.detection.records import RecordPolicy, RecordQuery
from ivistek_platform.modules.detection.routes import detection_routes
from ivistek_platform.modules.projects.models import BusinessError
from test_detection import create_session, publish
from test_detection import dataset as dataset
from test_detection import evaluation as evaluation
from test_detection import inference as inference
from test_detection import live as live_fixture
from test_detection import services as services
from test_detection import trainer as trainer
from test_detection import training as training

live = live_fixture


def packet(sequence, outcome="observed", terminal=False):
    return {
        "sequence": sequence,
        "evaluated_at": datetime.now(UTC).isoformat(),
        "scene": {
            "outcome": outcome,
            "terminal": terminal,
            "message": "test observation",
            "counts": {},
            "details": {"generic_value": sequence},
        },
        "plugin_result_version": 1,
    }


def policy(records, **changes):
    current = records.policy()
    return records.save_policy(
        RecordPolicy(**{key: current[key] for key in RecordPolicy.model_fields} | changes)
    )


def capture(repository, identifier, value, jpeg=b"frame"):
    with repository.db.connect(write=True) as connection:
        repository.records.capture(connection, identifier, value, jpeg)


def test_real_inference_pairs_frame_and_result_and_never_archives_stopped_late_output(
    live, monkeypatch
):
    repository, runtime, _, _, _ = live
    _, row = create_session(live)
    assert publish(live, row, 1)
    jpeg = runtime.inputs[row["id"]].jpeg
    assert runtime.evaluate(row)
    records = repository.records
    events = records.events(row["id"], 1)
    assert events["total"] == 1 and events["saved"] == 1
    first = records.event(row["id"], events["items"][0]["id"])["result"]
    import base64

    assert base64.b64decode(first["jpeg_base64"]) == jpeg
    assert first["sequence"] == 1 and first["judgment"]["scope"] == "historical"
    assert first["detections"] == runtime.latest(row["id"])["detections"]
    original = runtime.client.predict_bytes

    def late(*args):
        value = original(*args)
        repository.finish(row["id"], "stopped", "test stopped")
        return value

    monkeypatch.setattr(runtime.client, "predict_bytes", late)
    assert publish(live, row, 2)
    runtime.evaluate(row)
    assert records.events(row["id"], 1)["total"] == 1
    assert not runtime.latest(row["id"])
    ended = repository.get_session(row["id"])["ended_at"]
    assert ended
    runtime.monitor_once()
    assert repository.get_session(row["id"])["ended_at"] == ended


def test_capture_selection_and_per_session_limits_are_bounded(live):
    repository, _, _, _, _ = live
    _, row = create_session(live)
    records = repository.records
    policy(records, max_per_session=10, interval_seconds=60)
    capture(repository, row["id"], packet(1))
    capture(repository, row["id"], packet(2))  # detail-only change is sampled
    assert records.events(row["id"], 1)["saved"] == 1
    with repository.db.connect(write=True) as connection:
        connection.execute("UPDATE detection_sessions SET evidence_at=0 WHERE id=?", (row["id"],))
    capture(repository, row["id"], packet(3))
    assert records.events(row["id"], 1)["items"][0]["reason"] == "scene"
    for sequence in range(4, 20):
        capture(repository, row["id"], packet(sequence, "pass" if sequence % 2 else "incomplete"))
    events = records.events(row["id"], 1)
    assert events["total"] == 10 and events["saved"] == 18
    assert events["items"][0]["sequence"] == 19
    capture(repository, row["id"], packet(19, "fail"))  # replay cannot rewrite evidence
    assert records.events(row["id"], 1)["saved"] == 18
    with pytest.raises(BusinessError, match="清理"):
        records.event(row["id"], 1)


def test_final_always_saved_and_history_never_becomes_final(live):
    repository, _, _, _, _ = live
    _, row = create_session(live)
    capture(repository, row["id"], packet(1, "pass"))
    final = packet(2, "pass", True)
    with repository.db.connect(write=True) as connection:
        connection.execute(
            "UPDATE detection_sessions SET state='completed',result_json=?,updated_at=? WHERE id=?",
            (json.dumps(final), final["evaluated_at"], row["id"]),
        )
        repository.records.capture(connection, row["id"], final, b"final-frame")
    events = repository.records.events(row["id"], 1)["items"]
    assert events[0]["reason"] == "final"
    assert (
        repository.records.event(row["id"], events[0]["id"])["result"]["judgment"]["scope"]
        == "final"
    )
    assert (
        repository.records.event(row["id"], events[1]["id"])["result"]["judgment"]["scope"]
        == "historical"
    )


def test_budget_expiry_disable_images_and_policy_conflicts(live):
    repository, _, _, _, _ = live
    _, row = create_session(live)
    records = repository.records
    policy(records, max_storage_mb=8, max_per_session=100)
    for sequence in range(1, 25):
        capture(
            repository,
            row["id"],
            packet(sequence, "pass" if sequence % 2 else "fail"),
            b"x" * 512 * 1024,
        )
    status = records.policy()
    assert status["used_bytes"] <= 8 * 1024 * 1024
    assert 0 < status["event_count"] < 24
    with repository.db.connect(write=True) as connection:
        connection.execute(
            "UPDATE detection_evidence SET recorded_at=?", (time.time() - 31 * 86400,)
        )
    records.prune()
    assert records.policy()["event_count"] == records.policy()["used_bytes"] == 0
    policy(records, save_images=False)
    capture(repository, row["id"], packet(25, "pass"))
    event = records.events(row["id"], 1)["items"][0]
    assert (
        not event["has_image"]
        and "jpeg_base64" not in records.event(row["id"], event["id"])["result"]
    )
    before = records.policy()
    policy(records, enabled=False)
    capture(repository, row["id"], packet(26, "fail"))
    assert records.policy()["event_count"] == before["event_count"]
    with pytest.raises(BusinessError) as conflict:
        records.save_policy(RecordPolicy(**{key: before[key] for key in RecordPolicy.model_fields}))
    assert conflict.value.status == 409


def test_policy_reduction_prunes_existing_records_and_failed_transaction_leaves_no_orphans(live):
    repository, runtime, _, _, _ = live
    _, row = create_session(live)
    for sequence in range(1, 26):
        capture(repository, row["id"], packet(sequence, "pass" if sequence % 2 else "fail"))
    assert repository.records.events(row["id"], 2)["items"]
    policy(repository.records, max_per_session=10)
    assert repository.records.events(row["id"], 1)["total"] == 10
    before = repository.records.policy()
    with pytest.raises(RuntimeError):
        with repository.db.connect(write=True) as connection:
            repository.records.capture(connection, row["id"], packet(26, "fail"), b"new")
            raise RuntimeError("rollback")
    assert repository.records.policy() == before
    # An archive write failure must also roll back the accepted result and in-memory publication.
    with repository.db.connect(write=True) as connection:
        connection.execute(
            "UPDATE detection_sessions SET evidence_saved=0 WHERE id=?", (row["id"],)
        )
        connection.execute(
            "CREATE TRIGGER fail_archive BEFORE INSERT ON detection_evidence BEGIN SELECT RAISE(ABORT,'test archive failure'); END"
        )
    assert publish(live, row, 30)
    with pytest.raises(sqlite3.Error):
        runtime.evaluate(row)
    assert repository.get_session(row["id"])["processed"] == 0
    assert runtime.latest(row["id"]) is None


def test_global_queries_survive_app_deletion_and_filters_use_frozen_context(live):
    repository, _, _, _, _ = live
    app, row = create_session(live)
    with repository.db.connect(write=True) as connection:
        context = json.loads(row["context_json"])
        context.update(product_id="SN'_%", plan_name="Quality A", station_name="Line A")
        connection.execute(
            "UPDATE detection_sessions SET context_json=?,result_json=? WHERE id=?",
            (json.dumps(context), json.dumps(packet(1, "pass")), row["id"]),
        )
    repository.finish(row["id"], "stopped", "manual")
    repository.delete(app["id"], 1)
    records = repository.records
    assert (
        records.search(
            RecordQuery(product_id="SN'_%", station="Line", plan="Quality", verdict="unjudged")
        )["total"]
        == 1
    )
    assert records.search(RecordQuery(verdict="pass"))["total"] == 0
    assert records.search(RecordQuery(product_id="SN%"))["total"] == 0
    assert records.search(RecordQuery(since=datetime.now(UTC) + timedelta(days=1)))["total"] == 0
    assert records.search(RecordQuery(page=2))["items"] == []
    assert records.search(RecordQuery())["items"][0]["ended_at"]
    assert records.search(RecordQuery())["items"][0]["error"] == "manual"


def test_http_validation_scoped_evidence_and_missing_snapshots(live):
    repository, runtime, _, _, _ = live
    app, row = create_session(live)
    capture(repository, row["id"], packet(1))
    event_id = repository.records.events(row["id"], 1)["items"][0]["id"]
    repository.finish(row["id"], "stopped")
    second = repository.start_session(app["id"], StartInput(revision=1, request_id=uuid4()))
    server = FastAPI()
    server.include_router(detection_routes(repository, runtime))

    @server.exception_handler(BusinessError)
    async def business(request: Request, error: BusinessError):
        return JSONResponse({"message": error.message}, status_code=error.status)

    with TestClient(server) as client:
        assert client.get("/api/detection/records").json()["total"] == 2
        for query in (
            "page=0",
            "state=unknown",
            "since=2026-01-01",
            "since=2026-02-01T00:00:00Z&until=2026-01-01T00:00:00Z",
            "unexpected=1",
        ):
            assert client.get("/api/detection/records?" + query).status_code == 422
        assert (
            client.get(f"/api/detection/records/{second['id']}/evidence/{event_id}").status_code
            == 404
        )
        response = client.get(f"/api/detection/records/{row['id']}/evidence/{event_id}")
        assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
        values = {key: repository.records.policy()[key] for key in RecordPolicy.model_fields}
        assert (
            client.put(
                "/api/detection/record-policy", json=values | {"max_storage_mb": 0}
            ).status_code
            == 422
        )
        assert (
            client.put(
                "/api/detection/record-policy", json=values | {"enabled": "false"}
            ).status_code
            == 422
        )
        assert client.put("/api/detection/record-policy", json=values).status_code == 200
        assert client.put("/api/detection/record-policy", json=values).status_code == 409


def test_concurrent_writers_share_one_budget_and_global_count_cap(live):
    from concurrent.futures import ThreadPoolExecutor

    repository, _, _, _, _ = live
    _, row = create_session(live)
    with ThreadPoolExecutor(4) as pool:
        list(
            pool.map(
                lambda seq: capture(repository, row["id"], packet(seq, "pass", True)), range(1, 21)
            )
        )
    assert repository.records.events(row["id"], 1)["saved"] == 20
    with repository.db.connect() as connection:
        expected = connection.execute(
            "SELECT sum(size_bytes),count(*) FROM detection_evidence"
        ).fetchone()
    status = repository.records.policy()
    assert (status["used_bytes"], status["event_count"]) == tuple(expected)
    # Seed tiny records to exercise the independent global row cap without large images.
    with repository.db.connect(write=True) as connection:
        connection.executemany(
            "INSERT INTO detection_evidence(session_id,sequence,reason,outcome,message,created_at,recorded_at,result_json,size_bytes) VALUES (?,?,'scene','observed','',?,?,'{}',100)",
            [(row["id"], seq, row["created_at"], time.time()) for seq in range(21, 10022)],
        )
        repository.records.prune(connection)
    assert repository.records.policy()["event_count"] == 10000


def test_idempotent_migration_and_database_backup_keep_evidence(live, tmp_path):
    repository, _, _, _, _ = live
    _, row = create_session(live)
    capture(repository, row["id"], packet(1), b"paired-image")
    repository.db.migrate()  # idempotent migration on an existing database
    destination = tmp_path / "record-backup.sqlite3"
    from contextlib import closing

    with (
        closing(sqlite3.connect(repository.db.path)) as source,
        closing(sqlite3.connect(destination)) as backup,
    ):
        source.backup(backup)
    with closing(sqlite3.connect(destination)) as connection:
        saved = connection.execute(
            "SELECT jpeg,result_json FROM detection_evidence WHERE session_id=?", (row["id"],)
        ).fetchone()
        assert saved[0] == b"paired-image" and json.loads(saved[1])["sequence"] == 1
        assert (
            connection.execute(
                "SELECT count(*) FROM detection_sessions WHERE id=?", (row["id"],)
            ).fetchone()[0]
            == 1
        )


def test_schema_15_upgrade_preserves_original_result_without_inventing_past_images(
    tmp_path, monkeypatch
):
    from ivistek_platform.infrastructure import database
    from ivistek_platform.modules.detection.records import Records

    db = database.Database(tmp_path / "old.sqlite3")
    with monkeypatch.context() as patch:
        patch.setattr(
            database, "MIGRATIONS", tuple(item for item in database.MIGRATIONS if item[0] <= 15)
        )
        db.migrate()
    saved = json.dumps(packet(1, "pass"))
    stamp = datetime.now(UTC).isoformat()
    with db.connect(write=True) as connection:
        connection.execute(
            "INSERT INTO projects(id,name,name_key,description,task,created_at,updated_at) VALUES ('p','p','p','','detect',?,?)",
            (stamp, stamp),
        )
        connection.execute(
            "INSERT INTO stations(id,name,registration_hash,boot_id,hostname,os,agent_version,created_at,updated_at) VALUES ('s','s','hash','boot','host','test','test',?,?)",
            (stamp, stamp),
        )
        connection.execute(
            "INSERT INTO detection_apps(id,project_id,name,revision,config_json,created_at,updated_at) VALUES ('a','p','a',1,?,?,?)",
            (
                json.dumps(
                    {
                        "project_id": "p",
                        "project_name": "p",
                        "source_id": "source",
                        "source_name": "camera",
                        "plans": [{"id": "default"}],
                    }
                ),
                stamp,
                stamp,
            ),
        )
        connection.execute(
            "INSERT INTO detection_sessions(id,app_id,app_revision,station_id,source_id,station_revision,boot_id,request_id,context_json,state,expires_at,created_at,updated_at,result_json) VALUES ('r','a',1,'s','source',1,'boot','request','{}','stopped',0,?,?,?)",
            (stamp, stamp, saved),
        )
    db.migrate()
    with db.connect() as connection:
        row = connection.execute("SELECT * FROM detection_sessions WHERE id='r'").fetchone()
        assert row["result_json"] == saved and row["ended_at"] == ""
    records = Records(db)
    assert records.events("r", 1)["total"] == 0
    assert records.search(RecordQuery())["items"][0]["judgment"]["scope"] == "historical"
