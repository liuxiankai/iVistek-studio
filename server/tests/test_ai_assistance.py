"""Real SQLite/files/HTTP contracts; provider stub never sends customer images externally."""

import base64
import hashlib
import io
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from ivistek_platform.infrastructure.database import Database
from ivistek_platform.modules.ai.models import (
    JobInput,
    PredictionResult,
    ProfileInput,
    ReferenceInput,
    Region,
    ReviewInput,
    Settings,
    SettingsInput,
)
from ivistek_platform.modules.ai.provider import CompatibleProvider, image_bytes
from ivistek_platform.modules.ai.resources import Resources
from ivistek_platform.modules.ai.routes import ai_routes
from ivistek_platform.modules.ai.service import AIAssistance
from ivistek_platform.modules.annotations.service import AnnotationInput, Annotations, Box
from ivistek_platform.modules.data.storage import ImageFiles
from ivistek_platform.modules.projects.models import BusinessError, CategoryInput, ProjectInput, now
from ivistek_platform.modules.projects.repository import Projects
from PIL import Image
from pydantic import ValidationError


class FakeProvider:
    def __init__(self):
        self.calls = []
        self.outcome = "candidates"
        self.fail = False

    def predict(self, settings, key, categories, jpeg):
        self.calls.append((settings, key, categories, jpeg))
        if self.fail:
            raise RuntimeError("secret must never be logged or returned")
        return PredictionResult(
            outcome=self.outcome,
            boxes=[dict(category_id=categories[0]["id"], x=0.1, y=0.2, width=0.2, height=0.3)]
            if self.outcome == "candidates"
            else [],
            note="待人工确认",
        ), {"prompt_tokens": 20, "completion_tokens": 10}


@pytest.fixture
def ai(tmp_path):
    db = Database(tmp_path / "platform.sqlite3")
    db.migrate()
    files = ImageFiles(tmp_path / "images")
    files.prepare()
    projects = Projects(db)
    project = projects.create(ProjectInput(name="reference-guided-project"))
    category = projects.save_category(project.id, CategoryInput(name="part_a", color="#123456"))
    resources = Resources(db, files, tmp_path / "ai")
    resources.save_settings(
        SettingsInput(
            enabled=True,
            base_url="https://example.invalid/v1",
            model="vision-model",
            api_key="unit-test-key-not-a-real-credential",
        )
    )
    image_id, batch_id = uuid4().hex, uuid4().hex
    stream = io.BytesIO()
    Image.new("RGB", (240, 160), "white").save(stream, "PNG")
    raw = stream.getvalue()
    files.original(image_id).write_bytes(raw)
    with db.connect(write=True) as c:
        c.execute(
            "INSERT INTO imports VALUES (?,?,?,'completed',?,?)",
            (batch_id, project.id, "test", now(), now()),
        )
        c.execute(
            "INSERT INTO images VALUES (?,?,?,?,?,?,?,?,?,?,NULL)",
            (
                image_id,
                project.id,
                batch_id,
                "test.png",
                hashlib.sha256(raw).hexdigest(),
                len(raw),
                240,
                160,
                "image/png",
                now(),
            ),
        )
    resources.add_reference(
        project.id,
        category.id,
        ReferenceInput(
            revision=0,
            image_base64=base64.b64encode(raw).decode(),
            region=Region(x=0, y=0, width=1, height=1),
        ),
    )
    provider = FakeProvider()
    service = AIAssistance(resources, provider)
    service.set_policy(project.id, True)
    values = JobInput(
        request_id=uuid4(),
        image_ids=[UUID(image_id)],
        category_ids=[UUID(category.id)],
        settings_revision=1,
    )
    return service, project.id, category.id, image_id, values, provider, projects


def generate(ai):
    service, project, _, _, values, *_ = ai
    job = service.create(project, values)["id"]
    assert service.process_one()
    return job, service.detail(project, job)["items"][0]


def test_generation_persists_snapshot_without_changing_annotations(ai):
    service, project, category, image, values, provider, _ = ai
    before = Annotations(service.db).get(project, image)
    job = service.create(project, values)["id"]
    assert service.create(project, values)["id"] == job
    service.resources.save_profile(
        project, category, ProfileInput(revision=1, instructions="new instructions")
    )
    assert service.process_one()
    result = service.detail(project, job)
    assert result["state"] == "succeeded"
    assert result["stale_categories"] == ["part_a"]
    assert provider.calls[0][2][0]["instructions"] == ""
    assert Annotations(service.db).get(project, image) == before
    assert len(result["items"][0]["result"]["boxes"]) == 1
    with service.db.connect() as c:
        assert c.execute("SELECT count(*) FROM image_references").fetchone()[0] == 0
        assert "unit-test-key" not in c.execute("SELECT snapshot_json FROM ai_jobs").fetchone()[0]


def test_review_is_atomic_idempotent_preserves_manual_boxes_and_rejects_stale(ai):
    service, project, category, image, *_ = ai
    job, item = generate(ai)
    annotations = Annotations(service.db)
    manual = Box(id=uuid4(), category_id=UUID(category), x=0.7, y=0.7, width=0.1, height=0.1)
    annotations.save(
        project,
        image,
        AnnotationInput(revision=0, mutation_id=uuid4(), state="completed", objects=[manual]),
    )
    values = ReviewInput(
        mutation_id=uuid4(),
        revision=0,
        boxes=[Box.model_validate(b) for b in item["result"]["boxes"]],
    )
    with pytest.raises(BusinessError, match="标注已变化"):
        service.review(project, job, item["id"], values)
    values.revision = 1
    saved = service.review(project, job, item["id"], values)
    assert saved["revision"] == 2 and len(saved["objects"]) == 2
    assert saved == service.review(project, job, item["id"], values)
    assert saved["objects"][0]["id"] == manual.id.hex
    assert service.detail(project, job)["items"][0]["reviewed"]
    with pytest.raises(BusinessError, match="已经审核"):
        service.review(project, job, item["id"], values.model_copy(update={"boxes": []}))


@pytest.mark.parametrize("outcome", ["no_candidates", "uncertain"])
def test_no_candidates_never_marks_image_empty(ai, outcome):
    service, project, _, image, _, provider, _ = ai
    provider.outcome = outcome
    job, item = generate(ai)
    saved = service.review(
        project, job, item["id"], ReviewInput(mutation_id=uuid4(), revision=0, boxes=[])
    )
    assert saved["state"] == "unannotated" and saved["revision"] == 0
    assert Annotations(service.db).get(project, image)["state"] == "unannotated"


def test_unknown_candidate_and_deleted_category_cannot_be_accepted(ai):
    service, project, category, _, _, _, projects = ai
    job, item = generate(ai)
    box = Box.model_validate(item["result"]["boxes"][0])
    values = ReviewInput(
        mutation_id=uuid4(), revision=0, boxes=[box.model_copy(update={"id": uuid4()})]
    )
    with pytest.raises(BusinessError, match="未知候选"):
        service.review(project, job, item["id"], values)
    projects.delete_category(project, category)
    with pytest.raises(BusinessError, match="类别已删除"):
        service.review(project, job, item["id"], values.model_copy(update={"boxes": [box]}))
    service.review(project, job, item["id"], values.model_copy(update={"boxes": []}))


def test_policy_queue_cancellation_and_restart_do_not_resend_running_requests(ai):
    service, project, _, _, values, provider, _ = ai
    job = service.create(project, values)["id"]
    with service.db.connect(write=True) as c:
        c.execute("UPDATE ai_items SET state='running'")
        c.execute("UPDATE ai_jobs SET state='running'")
    service.recover()
    assert not service.process_one() and not provider.calls
    item = service.detail(project, job)["items"][0]
    assert item["state"] == "interrupted"
    service.retry(project, job, item["id"])
    service.set_policy(project, False)
    assert not service.process_one() and not provider.calls
    assert service.detail(project, job)["state"] == "cancelled"
    with pytest.raises(BusinessError, match="允许"):
        service.create(project, values.model_copy(update={"request_id": uuid4()}))


def test_errors_are_redacted_and_attempt_budget_includes_retries(ai):
    service, project, _, _, values, provider, _ = ai
    config = service.resources.public_settings()
    config.pop("has_key")
    service.resources.save_settings(SettingsInput(**(config | {"daily_requests": 1})))
    values.settings_revision = 2
    provider.fail = True
    job, item = generate(ai)
    assert item["state"] == "failed" and "secret" not in item["error"]
    service.retry(project, job, item["id"])
    service.process_one()
    assert len(provider.calls) == 1
    assert "每日" in service.detail(project, job)["items"][0]["error"]


def test_cancellation_during_provider_call_discards_returned_result(ai):
    service, project, _, image, values, provider, _ = ai
    job = service.create(project, values)["id"]
    original = provider.predict

    def predict(*args):
        service.cancel(project, job)
        return original(*args)

    provider.predict = predict
    service.process_one()
    item = service.detail(project, job)["items"][0]
    assert item["state"] == "cancelled" and item["result"] == {}
    assert Annotations(service.db).get(project, image)["revision"] == 0


def test_settings_refs_and_project_boundaries(ai):
    service, project, category, _, values, _, projects = ai
    assert service.resources.key() == "unit-test-key-not-a-real-credential"
    with pytest.raises(BusinessError, match="密钥无法读取"):
        service.resources.key("https://different.invalid/v1")
    assert "api_key" not in service.resources.public_settings()
    with pytest.raises(BusinessError, match="更换接口"):
        service.resources.save_settings(
            SettingsInput(revision=1, base_url="https://other.invalid/v1", model="vision")
        )
    with pytest.raises(BusinessError, match="参考资料已变化"):
        service.resources.save_profile(project, category, ProfileInput(revision=0))
    other = projects.create(ProjectInput(name="other"))
    with pytest.raises(BusinessError):
        service.resources.profile(other.id, category)
    service.create(project, values)
    with pytest.raises(BusinessError, match="取消标注任务"):
        service.resources.save_settings(SettingsInput(revision=1))
    projects.archive(project, True)
    service.process_one()
    assert not ai[5].calls


def test_routes_reject_cross_origin_settings_and_wrong_project(ai):
    service, project, _, _, values, *_ = ai
    app = FastAPI()
    app.include_router(ai_routes(service))
    app.add_exception_handler(
        BusinessError,
        lambda req, err: JSONResponse({"message": err.message}, status_code=err.status),
    )
    with TestClient(app) as client:
        assert "api_key" not in client.get("/api/system/ai").json()
        response = client.put(
            "/api/system/ai", json={"revision": 1}, headers={"Origin": "https://untrusted.invalid"}
        )
        assert response.status_code == 403
        response = client.post(
            f"/api/projects/{project}/ai/jobs", json=values.model_dump(mode="json")
        )
        assert response.status_code == 200
        job = response.json()["id"]
        assert client.get(f"/api/projects/{uuid4().hex}/ai/jobs/{job}").status_code == 404


@pytest.mark.parametrize(
    "url",
    [
        "http://example.com/v1",
        "https://user:secret@example.com/v1",
        "https://example.com/v1?key=secret",
        "file:///tmp/file",
    ],
)
def test_endpoint_validation(url):
    with pytest.raises(ValidationError):
        Settings(base_url=url)


def test_compatible_provider_real_http_contract_and_redaction():
    calls = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            calls.append((self.path, self.headers.get("Authorization"), body))
            response = {
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {
                            "content": json.dumps(
                                {"outcome": "no_candidates", "boxes": [], "note": "none"}
                            )
                        },
                    }
                ],
                "usage": {"prompt_tokens": 4, "completion_tokens": 2},
            }
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps(response).encode())

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        settings = Settings(base_url=f"http://127.0.0.1:{server.server_port}/v1", model="vision")
        output, usage = CompatibleProvider().predict(settings, "fake-token", [], b"jpeg")
        assert output.outcome == "no_candidates" and usage["prompt_tokens"] == 4
        path, auth, body = calls[0]
        assert path == "/v1/chat/completions" and auth == "Bearer fake-token"
        assert body["response_format"] == {"type": "json_object"}
        assert body["stream"] is True
        assert body["messages"][-1]["content"][-1]["image_url"]["detail"] == "high"
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


@pytest.mark.parametrize("failure", ["", "missing_done", "missing_finish", "length", "error"])
def test_stream_only_provider_requires_complete_output_and_never_retries(failure):
    calls = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            calls.append(body)
            if body.get("stream") is not True:
                self.send_response(400)
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.end_headers()
            text = json.dumps(
                {"outcome": "no_candidates", "boxes": [], "note": "没有可确认的目标"},
                ensure_ascii=False,
            )
            events = [
                {"choices": [{"index": 0, "delta": {"role": "assistant"}, "finish_reason": None}]}
            ]
            events.extend(
                {"choices": [{"index": 0, "delta": {"content": part}, "finish_reason": None}]}
                for part in (text[:30], text[30:])
            )
            if failure == "error":
                events.append({"error": {"message": "private-provider-response-and-credential"}})
            if failure != "missing_finish":
                events.append(
                    {
                        "choices": [
                            {
                                "index": 0,
                                "delta": {},
                                "finish_reason": "length" if failure == "length" else "stop",
                            }
                        ]
                    }
                )
            events.append({"choices": [], "usage": {"prompt_tokens": 4, "completion_tokens": 2}})
            raw = b": heartbeat\r\n\r\n" + b"".join(
                b"data: " + json.dumps(e, ensure_ascii=False).encode() + b"\r\n\r\n" for e in events
            )
            if failure != "missing_done":
                raw += b"data: [DONE]\r\n\r\n"
            # Split SSE lines and UTF-8 characters across writes.
            for i in range(0, len(raw), 7):
                self.wfile.write(raw[i : i + 7])
                self.wfile.flush()

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        settings = Settings(
            base_url=f"http://127.0.0.1:{server.server_port}/v1", model="stream-only"
        )
        if failure:
            with pytest.raises(BusinessError) as error:
                CompatibleProvider().predict(settings, "secret-test-token", [], b"jpeg")
            assert "private-provider" not in error.value.message
            assert "secret-test-token" not in error.value.message
        else:
            output, usage = CompatibleProvider().predict(settings, "secret-test-token", [], b"jpeg")
            assert output.note == "没有可确认的目标"
            assert usage == {"prompt_tokens": 4, "completion_tokens": 2}
        assert len(calls) == 1
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


def test_stream_bounds_deadline_and_safe_provider_diagnostics():
    import time

    from ivistek_platform.modules.ai.transport import error_hint, read_completion

    raw = json.dumps(
        {
            "error": {
                "message": "private secret: Synchronous (non-streaming) requests are disabled on this pool; please set stream=true"
            }
        }
    ).encode()
    assert error_hint(raw) == "该通道要求流式请求（stream=true）"
    assert error_hint(b'{"error":{"message":"private prompt and secret"}}') == ""
    assert error_hint(b"<html>private</html>") == ""
    with pytest.raises(ValueError, match="response size"):
        read_completion(io.BytesIO(b":" * 101), time.monotonic() + 60, limit=100)
    with pytest.raises(TimeoutError):
        read_completion(io.BytesIO(b": heartbeat\n\n"), time.monotonic() - 1)


@pytest.mark.parametrize(
    ("error", "hint"),
    [
        ({"code": "upstream_error"}, "上游服务内部错误"),
        ({"type": "server_error"}, "上游服务内部错误"),
        ({"code": "upstream_timeout"}, "超时"),
        ({"type": "overloaded_error"}, "繁忙"),
    ],
)
def test_stream_error_classification_does_not_expose_provider_text(error, hint):
    import time

    from ivistek_platform.modules.ai.transport import read_completion

    error["message"] = "SECRET echoed credential and prompt"
    raw = b"data: " + json.dumps({"error": error}).encode() + b"\n\n"
    with pytest.raises(BusinessError, match=hint) as caught:
        read_completion(io.BytesIO(raw), time.monotonic() + 60)
    assert "SECRET" not in caught.value.message


def test_optional_null_error_is_not_a_stream_failure():
    import time

    from ivistek_platform.modules.ai.transport import read_completion

    chunk = {
        "error": None,
        "choices": [{"index": 0, "delta": {"content": "ok"}, "finish_reason": "stop"}],
    }
    raw = b"data: " + json.dumps(chunk).encode() + b"\n\ndata: [DONE]\n\n"
    result = read_completion(io.BytesIO(raw), time.monotonic() + 60)
    assert result["choices"][0]["message"]["content"] == "ok"


def test_image_orientation_and_reference_crop_preserve_coordinate_contract():
    source = Image.new("RGB", (100, 60), "white")
    exif = Image.Exif()
    exif[274] = 6
    stream = io.BytesIO()
    source.save(stream, "JPEG", exif=exif)
    with Image.open(io.BytesIO(image_bytes(stream.getvalue()))) as normalized:
        assert normalized.size == (60, 100)
    with Image.open(
        io.BytesIO(image_bytes(stream.getvalue(), Region(x=0, y=0, width=0.5, height=0.5)))
    ) as crop:
        assert crop.size == (30, 50)


def test_project_deletion_cleans_ai_records_and_references(ai, tmp_path):
    from ivistek_platform.modules.projects.deletion import ProjectDeletion

    service, project, _, _, values, *_ = ai
    deletion = ProjectDeletion(service.db, tmp_path)
    job = service.create(project, values)["id"]
    with pytest.raises(BusinessError, match="AI 辅助标注"):
        deletion.delete(project, "reference-guided-project")
    service.cancel(project, job)
    deletion.delete(project, "reference-guided-project")
    with service.db.connect() as c:
        for table in (
            "ai_jobs",
            "ai_items",
            "ai_references",
            "ai_category_profiles",
            "image_references",
        ):
            assert c.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0


def test_cross_category_provider_result_is_rejected(ai):
    service, project, _, image, values, provider, _ = ai

    def predict(*args):
        return PredictionResult(
            outcome="candidates",
            boxes=[dict(category_id=uuid4(), x=0.1, y=0.2, width=0.1, height=0.1)],
        ), {}

    provider.predict = predict
    job = service.create(project, values)["id"]
    service.process_one()
    item = service.detail(project, job)["items"][0]
    assert item["state"] == "failed" and "范围以外" in item["error"]
    assert Annotations(service.db).get(project, image)["revision"] == 0


@pytest.mark.parametrize("mode", ["error", "redirect", "truncated"])
def test_provider_rejects_errors_redirects_and_truncated_results_without_leaking_body(mode):
    received = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            received.append(self.path)
            self.send_response(401 if mode == "error" else 302 if mode == "redirect" else 200)
            self.send_header("Location", "/must-not-follow")
            self.end_headers()
            if mode == "truncated":
                self.wfile.write(
                    json.dumps(
                        {
                            "choices": [
                                {
                                    "finish_reason": "length",
                                    "message": {
                                        "content": '{"outcome":"no_candidates","boxes":[]}'
                                    },
                                }
                            ]
                        }
                    ).encode()
                )
            else:
                self.wfile.write(b"private-provider-response-and-credential")

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        settings = Settings(base_url=f"http://127.0.0.1:{server.server_port}/v1", model="vision")
        with pytest.raises(BusinessError) as error:
            CompatibleProvider().predict(settings, "secret-test-token", [], b"jpeg")
        assert (
            "private-provider" not in error.value.message
            and "secret-test-token" not in error.value.message
        )
        assert received == ["/v1/chat/completions"]
    finally:
        server.shutdown()
        thread.join()
        server.server_close()
