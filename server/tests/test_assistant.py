"""Durable assistant orchestration against real project services; no external calls or GPU work."""

import json
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from ivistek_platform.modules.ai.models import FromAnnotation, SettingsInput
from ivistek_platform.modules.ai.resources import Resources
from ivistek_platform.modules.ai.service import AIAssistance
from ivistek_platform.modules.annotations.service import AnnotationInput
from ivistek_platform.modules.assistant.models import (
    Reply,
    ThreadInput,
    TurnInput,
)
from ivistek_platform.modules.assistant.provider import CompatibleChat
from ivistek_platform.modules.assistant.routes import assistant_routes
from ivistek_platform.modules.assistant.service import Assistant
from ivistek_platform.modules.assistant.tools import Query, Tools
from ivistek_platform.modules.projects.models import BusinessError, ProjectInput, now
from ivistek_platform.modules.training.service import TrainingService
from ivistek_platform.modules.validation.service import Validations
from test_datasets import create
from test_datasets import dataset as dataset_fixture
from test_datasets import services as services_fixture

dataset = dataset_fixture
services = services_fixture


class Scripted:
    def __init__(self):
        self.replies = []
        self.calls = []

    def reply(self, settings, key, messages, on_message=None):
        self.calls.append(messages.copy())
        value = self.replies.pop(0)
        if callable(value):
            value = value()
        if isinstance(value, Exception):
            raise value
        return Reply.model_validate(value), {"prompt_tokens": 15, "completion_tokens": 5}


@pytest.fixture
def assistant(dataset, tmp_path):
    projects, _, data, _, datasets, _, _, _ = dataset
    ai = AIAssistance(Resources(data.db, data.files, tmp_path / "ai"))
    trainer = Mock()
    trainer.info.return_value = {"installed": True}
    training = TrainingService(data.db, datasets, trainer, tmp_path / "training")
    validations = Validations(data.db, datasets, training, Mock())
    resources = ai.resources
    resources.save_settings(
        SettingsInput(enabled=True, model="chat-test", base_url="https://example.invalid/v1")
    )
    return Assistant(
        resources, Tools(projects, data, datasets, training, validations, ai), Scripted()
    )


def conversation(service, project):
    return service.create_thread(ThreadInput(request_id=uuid4()))["id"]


def send(service, project, thread, message="准备任务"):
    values = TurnInput(
        request_id=uuid4(), message=message, context_project_id=project, allow_project_context=True
    )
    for reply in service.provider.replies:
        if (
            isinstance(reply, dict)
            and reply.get("tool")
            and reply["tool"]["name"] != "list_projects"
        ):
            reply["tool"].setdefault("project_id", project)
    result = service.send(thread, values)
    service.process(result["id"])
    return service.detail(thread)


def propose(service, project, thread, name, arguments):
    service.provider.replies = [
        {"message": "建议参数如下", "tool": {"name": name, "arguments": arguments}}
    ]
    return send(service, project, thread)["actions"][-1]


def test_read_loop_and_confirmation_do_not_mutate_before_click(assistant, dataset):
    _, project, _, _, datasets, _, _, _ = dataset
    thread = conversation(assistant, project.id)
    assistant.provider.replies = [
        {"tool": {"name": "query", "arguments": {"resource": "overview"}}},
        {"tool": {"name": "create_dataset", "arguments": {"name": "Assistant V1"}}},
    ]
    detail = send(assistant, project.id, thread)
    assert detail["turns"][0]["state"] == "succeeded"
    assert detail["turns"][0]["usage"]["prompt_tokens"] == 30
    assert datasets.list(project.id)["total"] == 0
    action = detail["actions"][0]
    assert action["preview"]["report"]["splits"] == {"train": 8, "val": 2, "test": 0}
    result = assistant.decide(action["id"], "confirm")
    assert assistant.decide(action["id"], "confirm") == result
    assert datasets.list(project.id)["total"] == 1


def test_training_and_validation_submit_real_tasks_and_track_cancel(assistant, dataset):
    _, project, data, _, datasets, _, _, _ = dataset
    version, _ = create(datasets, project.id)
    thread = conversation(assistant, project.id)
    action = propose(
        assistant,
        project.id,
        thread,
        "create_training",
        {"name": "Trial", "dataset_id": version["id"], "image_size": 960},
    )
    assert assistant.tools.training.list(project.id, 1)["total"] == 0
    result = assistant.decide(action["id"], "confirm")
    task = assistant.tools.training.get(project.id, result["id"])
    assert task["options"]["image_size"] == 960
    assistant.cancel_task(action["id"])
    assert assistant.tools.training.get(project.id, result["id"])["cancel_requested"]
    with data.db.connect(write=True) as c:
        c.execute("UPDATE training_tasks SET state='succeeded' WHERE id=?", (result["id"],))
        c.execute(
            "INSERT INTO model_versions VALUES (?,?,?,?,?,?,?,?)",
            (result["id"], project.id, version["id"], "Model", "0" * 64, 1, "{}", now()),
        )
    action = propose(
        assistant,
        project.id,
        thread,
        "create_validation",
        {
            "name": "Verify",
            "dataset_id": version["id"],
            "model_id": result["id"],
            "image_size": 960,
        },
    )
    result = assistant.decide(action["id"], "confirm")
    assert assistant.tools.validations.get(project.id, result["id"])["total"] == 2
    assert assistant.detail(thread)["actions"][-1]["progress"]["state"] == "queued"
    assistant.cancel_task(action["id"])
    assert assistant.tools.validations.get(project.id, result["id"])["cancel_requested"]


def test_stale_dataset_and_rejected_or_superseded_actions_cannot_execute(assistant, dataset):
    _, project, _, annotations, datasets, _, images, _ = dataset
    thread = conversation(assistant, project.id)
    action = propose(assistant, project.id, thread, "create_dataset", {"name": "V1"})
    annotations.save(
        project.id,
        images[0],
        AnnotationInput(revision=1, mutation_id=uuid4(), state="empty", objects=[]),
    )
    with pytest.raises(BusinessError, match="数据或标注已变化"):
        assistant.decide(action["id"], "confirm")
    assert datasets.list(project.id)["total"] == 0
    second = propose(assistant, project.id, thread, "create_dataset", {"name": "V2"})
    third = propose(assistant, project.id, thread, "create_dataset", {"name": "V3"})
    with pytest.raises(BusinessError):
        assistant.decide(second["id"], "confirm")
    assistant.decide(third["id"], "reject")
    with pytest.raises(BusinessError):
        assistant.decide(third["id"], "confirm")


def test_cross_project_and_unknown_tools_are_rejected(assistant, dataset):
    projects, project, _, _, datasets, _, images, _ = dataset
    other = projects.create(ProjectInput(name="Other"))
    version, _ = create(datasets, project.id)
    thread = conversation(assistant, other.id)
    with pytest.raises(BusinessError):
        assistant.tools.query(other.id, Query(resource="dataset", id=version["id"]))
    with pytest.raises(BusinessError):
        assistant.send(
            thread,
            TurnInput(
                request_id=uuid4(),
                message="label",
                selected_images=images[:1],
                context_project_id=other.id,
                allow_project_context=True,
            ),
        )
    assistant.provider.replies = [
        {"tool": {"name": "delete_project", "arguments": {}}},
        {"message": "不支持删除操作"},
    ]
    detail = send(assistant, other.id, thread)
    assert detail["actions"] == []
    assert detail["turns"][0]["trace"][0]["state"] == "failed"
    assert assistant.detail(thread)["id"] == thread


def test_message_idempotency_budget_and_cancellation(assistant, dataset):
    project = dataset[1].id
    thread = conversation(assistant, project)
    values = TurnInput(request_id=uuid4(), message="查询", allow_project_context=True)
    assert assistant.send(thread, values) == assistant.send(thread, values)
    with pytest.raises(BusinessError):
        assistant.send(thread, values.model_copy(update={"message": "改变内容"}))
    with pytest.raises(BusinessError):
        assistant.send(thread, values.model_copy(update={"request_id": uuid4()}))
    assistant.cancel_turn(thread)
    assistant.process(values.request_id.hex)
    assert not assistant.provider.calls
    assistant.resources.save_settings(
        SettingsInput(
            revision=1,
            enabled=True,
            model="test",
            base_url="https://example.invalid/v1",
            daily_requests=1,
        )
    )
    assistant.provider.replies = [
        {"tool": {"name": "query", "arguments": {"resource": "overview"}}}
    ]
    detail = send(assistant, project, thread)
    assert detail["turns"][-1]["state"] == "failed"
    assert "上限" in detail["turns"][-1]["error"]
    assert len(assistant.provider.calls) == 1


def test_cancel_during_response_cannot_publish_proposal(assistant, dataset):
    project = dataset[1].id
    thread = conversation(assistant, project)

    def reply():
        assistant.cancel_turn(thread)
        return {"tool": {"name": "create_dataset", "arguments": {"name": "V1"}}}

    assistant.provider.replies = [reply]
    detail = send(assistant, project, thread)
    assert detail["actions"] == []
    assert detail["turns"][0]["state"] == "cancelled"


def test_concurrent_confirmation_and_restart_reconcile_existing_task(assistant, dataset):
    project, datasets = dataset[1].id, dataset[4]
    thread = conversation(assistant, project)
    action = propose(assistant, project, thread, "create_dataset", {"name": "One"})

    def confirm():
        try:
            return assistant.decide(action["id"], "confirm")
        except BusinessError:
            return None

    with ThreadPoolExecutor(2) as pool:
        list(pool.map(lambda _: confirm(), range(2)))
    assert datasets.list(project)["total"] == 1
    with assistant.db.connect(write=True) as c:
        c.execute(
            "UPDATE assistant_actions SET state='executing',result_json='{}' WHERE id=?",
            (action["id"],),
        )
    assistant.start()
    assistant.close()
    assert assistant.detail(thread)["actions"][0]["state"] == "interrupted"
    assistant.decide(action["id"], "confirm")
    assert datasets.list(project)["total"] == 1


def test_shared_settings_and_same_origin_api(assistant, dataset):
    assert assistant.tools.ai.resources is assistant.resources
    assert assistant.tools.ai.resources.public_settings()["enabled"]
    app = FastAPI()
    app.include_router(assistant_routes(assistant))
    from ivistek_platform.modules.ai.routes import ai_routes

    app.include_router(ai_routes(assistant.tools.ai))

    @app.exception_handler(BusinessError)
    async def business_error(request, error):
        return JSONResponse({"message": error.message}, status_code=error.status)

    with TestClient(app) as client:
        path = "/api/assistant/threads"
        assert (
            client.post(
                path, json={"request_id": uuid4().hex}, headers={"origin": "https://other.invalid"}
            ).status_code
            == 403
        )
        result = client.post(path, json={"request_id": uuid4().hex})
        assert result.status_code == 200
        thread = result.json()["id"]
        assert (
            client.post(
                f"{path}/{thread}/messages",
                json={
                    "request_id": uuid4().hex,
                    "message": "查项目",
                    "allow_project_context": False,
                },
            ).status_code
            == 422
        )
        assert "api_key" not in client.get("/api/system/ai").json()


def test_bad_provider_payload_and_exception_never_leak(assistant, dataset, monkeypatch):
    project = dataset[1].id
    thread = conversation(assistant, project)
    assistant.provider.replies = [RuntimeError("secret-token")]
    detail = send(assistant, project, thread)
    assert "secret-token" not in json.dumps(detail)
    monkeypatch.setattr(
        "ivistek_platform.modules.assistant.provider.CompatibleProvider.request",
        lambda *args, **kwargs: {
            "choices": [{"finish_reason": "length", "message": {"content": "{}"}}]
        },
    )
    with assistant.db.connect() as c:
        settings = assistant.resources.settings(c)
    with pytest.raises(BusinessError):
        CompatibleChat().reply(settings, "", [])


def test_annotation_proposal_uses_visual_policy_and_creates_candidates_only(assistant, dataset):
    _, project, _, annotations, _, category, images, _ = dataset
    thread = conversation(assistant, project.id)
    ai = assistant.tools.ai
    ai.resources.save_settings(
        SettingsInput(
            revision=1, enabled=True, model="vision", base_url="https://example.invalid/v1"
        )
    )
    doc = annotations.get(project.id, images[0])
    ai.resources.from_annotation(
        project.id,
        category.id,
        FromAnnotation(image_id=images[0], box_id=doc["objects"][0]["id"], annotation_revision=1),
    )
    args = {"image_ids": images[:2], "category_ids": [category.id]}
    with pytest.raises(BusinessError, match="允许"):
        assistant.tools.prepare(project.id, "create_annotations", args, uuid4().hex)
    ai.set_policy(project.id, True)
    action = propose(assistant, project.id, thread, "create_annotations", args)
    assert len(action["preview"]["images"]) == 2
    assert not ai.list_jobs(project.id)
    result = assistant.decide(action["id"], "confirm")
    assert ai.detail(project.id, result["id"])["state"] == "queued"
    assert annotations.get(project.id, images[0]) == doc
    assistant.cancel_task(action["id"])
    assert ai.detail(project.id, result["id"])["state"] == "cancelled"


def test_maximum_read_steps_and_archived_confirmation(assistant, dataset):
    projects, project = dataset[:2]
    thread = conversation(assistant, project.id)
    assistant.provider.replies = [
        {"tool": {"name": "query", "arguments": {"resource": "overview"}}}
    ] * 6
    detail = send(assistant, project.id, thread)
    assert len(assistant.provider.calls) == 6
    assert "上限" in detail["turns"][-1]["answer"]
    action = propose(assistant, project.id, thread, "create_dataset", {"name": "V1"})
    projects.archive(project.id, True)
    with pytest.raises(BusinessError):
        assistant.decide(action["id"], "confirm")


def test_global_discovery_cross_project_context_and_fixed_action_target(assistant, dataset):
    projects, project, _, _, datasets, _, _, _ = dataset
    other = projects.create(ProjectInput(name="Another project"))
    thread = conversation(assistant, None)
    assistant.provider.replies = [
        {"tool": {"name": "list_projects", "arguments": {}}},
        {"tool": {"name": "query", "project_id": other.id, "arguments": {"resource": "overview"}}},
        {
            "tool": {
                "name": "create_dataset",
                "project_id": project.id,
                "arguments": {"name": "Global V1"},
            }
        },
    ]
    result = assistant.send(
        thread,
        TurnInput(
            request_id=uuid4(), message="Find projects and prepare data", allow_project_context=True
        ),
    )
    assistant.process(result["id"])
    detail = assistant.detail(thread)
    assert detail["turns"][0]["state"] == "succeeded"
    assert detail["turns"][0]["input"]["context_project_id"] is None
    discovery = assistant.provider.calls[1][-1]["content"]
    assert project.id in discovery and other.id in discovery
    action = detail["actions"][0]
    assert action["project_id"] == project.id
    assistant.decide(action["id"], "confirm")
    assert datasets.list(project.id)["total"] == 1
    assert datasets.list(other.id)["total"] == 0
    # The same conversation can query another project without carrying old image/model IDs.
    assistant.provider.replies = [
        {"tool": {"name": "query", "project_id": other.id, "arguments": {"resource": "overview"}}},
        {"message": "Other project is empty"},
    ]
    send(assistant, project.id, thread)
    assert assistant.detail(thread)["turns"][-1]["trace"][0]["project_id"] == other.id
    assert len(assistant.threads()) == 1


def test_missing_target_is_not_inferred_from_context(assistant, dataset):
    project = dataset[1].id
    thread = conversation(assistant, project)
    assistant.provider.replies = [
        {"tool": {"name": "create_dataset", "arguments": {"name": "Wrong"}}},
        {"message": "Need target"},
    ]
    result = assistant.send(
        thread,
        TurnInput(
            request_id=uuid4(),
            context_project_id=project,
            message="Prepare",
            allow_project_context=True,
        ),
    )
    assistant.process(result["id"])
    detail = assistant.detail(thread)
    assert detail["actions"] == []
    assert "目标项目" in detail["turns"][0]["trace"][0]["error"]


def test_project_deletion_preserves_conversation_but_invalidates_actions(
    assistant, dataset, tmp_path
):
    from ivistek_platform.modules.projects.deletion import ProjectDeletion

    project = dataset[1]
    thread = conversation(assistant, project.id)
    action = propose(assistant, project.id, thread, "create_dataset", {"name": "V1"})
    deletion = ProjectDeletion(assistant.db, tmp_path)
    with assistant.db.connect(write=True) as c:
        c.execute("UPDATE assistant_actions SET state='executing' WHERE id=?", (action["id"],))
    with pytest.raises(BusinessError, match="提交操作"):
        deletion.delete(project.id, project.name)
    with assistant.db.connect(write=True) as c:
        c.execute("UPDATE assistant_actions SET state='pending' WHERE id=?", (action["id"],))
    deletion.delete(project.id, project.name)
    detail = assistant.detail(thread)
    assert detail["turns"] and detail["actions"][0]["project_id"] is None
    with pytest.raises(BusinessError, match="已删除"):
        assistant.decide(action["id"], "confirm")
    with assistant.db.connect() as c:
        assert not c.execute("PRAGMA foreign_key_check").fetchall()


def test_shared_config_is_locked_during_conversation_and_requests_share_budget(assistant, dataset):
    project = dataset[1].id
    thread = conversation(assistant, project)
    settings = SettingsInput(
        revision=1,
        enabled=True,
        model="multimodal",
        base_url="https://example.invalid/v1",
        daily_requests=1,
    )
    assistant.resources.save_settings(settings)
    assistant.send(
        thread, TurnInput(request_id=uuid4(), message="Hello", allow_project_context=True)
    )
    with pytest.raises(BusinessError, match="停止对话"):
        assistant.tools.ai.resources.save_settings(settings.model_copy(update={"revision": 2}))
    assistant.cancel_turn(thread)
    # A visual request already consumed the shared daily allowance.
    with assistant.db.connect(write=True) as c:
        c.execute("INSERT INTO ai_requests VALUES (?,?)", (uuid4().hex, now()))
    assistant.provider.replies = [{"message": "Should not call"}]
    detail = send(assistant, project, thread)
    assert not assistant.provider.calls
    assert "共享请求额度" in detail["turns"][-1]["error"]


def test_migration_preserves_old_threads_actions_and_combines_usage(tmp_path, monkeypatch):
    from ivistek_platform.infrastructure import database as module

    db = module.Database(tmp_path / "old.sqlite3")
    with monkeypatch.context() as patch:
        patch.setattr(module, "MIGRATIONS", tuple(m for m in module.MIGRATIONS if m[0] <= 25))
        db.migrate()
    project_id = uuid4().hex
    thread, turn, action = (uuid4().hex for _ in range(3))
    with db.connect(write=True) as c:
        c.execute(
            "INSERT INTO projects VALUES(?,'Legacy','legacy','','detect',0,?,?)",
            (project_id, now(), now()),
        )
        c.execute(
            "INSERT INTO assistant_threads VALUES (?,?,?,?)", (thread, project_id, "History", now())
        )
        c.execute(
            "INSERT INTO assistant_turns(id,thread_id,project_id,input_json,state,settings_revision,created_at) VALUES (?,?,?,?,'queued',1,?)",
            (turn, thread, project_id, '{"message":"Hello","selected_images":[]}', now()),
        )
        c.execute(
            "INSERT INTO assistant_actions(id,turn_id,project_id,tool,arguments_json,preview_json,created_at) VALUES (?,?,?,'create_dataset','{}','{}',?)",
            (action, turn, project_id, now()),
        )
        c.execute("INSERT INTO assistant_requests VALUES (?,?)", (uuid4().hex, now()))
        c.execute("INSERT INTO ai_requests VALUES (?,?)", (uuid4().hex, now()))
    db.migrate()
    db.migrate()
    with db.connect() as c:
        assert (
            c.execute("SELECT title FROM assistant_threads WHERE id=?", (thread,)).fetchone()[0]
            == "History"
        )
        migrated = c.execute("SELECT * FROM assistant_turns WHERE id=?", (turn,)).fetchone()
        assert migrated["state"] == "interrupted"
        assert json.loads(migrated["input_json"])["context_project_id"] == project_id
        assert (
            c.execute("SELECT project_id FROM assistant_actions WHERE id=?", (action,)).fetchone()[
                0
            ]
            == project_id
        )
        assert c.execute("SELECT count(*) FROM ai_requests").fetchone()[0] == 2
        assert not c.execute("PRAGMA foreign_key_check").fetchall()


def test_message_stream_handles_split_escapes_without_exposing_tool_json():
    from ivistek_platform.modules.assistant.provider import MessageStream

    message = '## 模型效果\n\n**已查询** "A03"\\A04\n\n| 类别 | 召回 |\n|---|---|\n|A03|0.8|'
    output = []
    decoder = MessageStream(output.append)
    raw = json.dumps({"tool": {"arguments": {"message": "PRIVATE-ARGUMENT"}}, "message": message})
    for char in raw:
        decoder.feed(char)
    assert output[-1] == message
    assert len(output) > 5
    assert all(message.startswith(part) and "PRIVATE-ARGUMENT" not in part for part in output)


def test_real_provider_publishes_before_response_finishes():
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    from ivistek_platform.modules.ai.models import Settings

    published, release = threading.Event(), threading.Event()
    chunks = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()

            def event(delta, finish=None):
                value = {
                    "choices": [{"index": 0, "delta": {"content": delta}, "finish_reason": finish}]
                }
                self.wfile.write(b"data: " + json.dumps(value).encode() + b"\n\n")
                self.wfile.flush()

            event('{"message":"## 已查询')
            release.wait(5)
            event('\\n\\n**模型正常**","tool":null}', "stop")
            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()

    def publish(value):
        chunks.append(value)
        published.set()

    try:
        with ThreadPoolExecutor(1) as pool:
            future = pool.submit(
                CompatibleChat().reply,
                Settings(base_url=f"http://127.0.0.1:{server.server_port}/v1", model="test"),
                "",
                [],
                publish,
            )
            try:
                assert published.wait(3), "partial text must arrive before provider finishes"
                assert chunks == ["## 已查询"]
                assert not future.done()
            finally:
                release.set()
            reply, _ = future.result(timeout=5)
            assert reply.message == "## 已查询\n\n**模型正常**"
            assert chunks[-1] == reply.message
    finally:
        release.set()
        server.shutdown()
        worker.join()
        server.server_close()


def test_partial_reply_persists_but_cannot_execute_and_stop_cuts_stream(assistant, dataset):
    project = dataset[1].id
    thread = conversation(assistant, project)

    class PartialProvider:
        def reply(self, settings, key, messages, on_message):
            on_message("**准备中**")
            detail = assistant.detail(thread)
            assert detail["turns"][0]["answer"] == "**准备中**"
            assert detail["turns"][0]["state"] == "running"
            assert not detail["actions"]
            assistant.cancel_turn(thread)
            on_message("必须拒绝此更新")
            pytest.fail("cancel should terminate the stream")

    assistant.provider = PartialProvider()
    result = assistant.send(
        thread, TurnInput(request_id=uuid4(), message="test", allow_project_context=True)
    )
    assistant.process(result["id"])
    detail = assistant.detail(thread)
    assert detail["turns"][0]["answer"] == "**准备中**"
    assert detail["turns"][0]["state"] == "cancelled"
    assert not detail["actions"]


def test_sse_returns_persisted_snapshot_and_terminal_event(assistant, dataset):
    thread = conversation(assistant, None)
    assistant.provider.replies = [{"message": "## 完成\n\n**结果**"}]
    send(assistant, None, thread)
    app = FastAPI()
    app.include_router(assistant_routes(assistant))
    with TestClient(app) as client:
        response = client.get(f"/api/assistant/threads/{thread}/events")
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        assert response.headers["x-accel-buffering"] == "no"
        assert "event: snapshot\n" in response.text
        assert "event: complete\n" in response.text
        payload = json.loads(response.text.split("data: ", 1)[1].split("\n\n", 1)[0])
        assert payload["turns"][0]["answer"] == "## 完成\n\n**结果**"
        assert payload["actions"] == []


def test_history_preserves_json_reply_protocol(assistant, dataset):
    thread = conversation(assistant, None)
    message = '## Result\n\n"quoted" text and a code block: ```json\n{}\n```'
    assistant.provider.replies = [{"message": message}]
    send(assistant, None, thread)
    assistant.provider.replies = [{"message": "next"}]
    send(assistant, None, thread)
    historical = [m for m in assistant.provider.calls[-1] if m["role"] == "assistant"]
    assert [json.loads(m["content"]) for m in historical] == [{"message": message, "tool": None}]


@pytest.mark.parametrize(
    ("payload", "hint"),
    [
        ({"choices": []}, "响应结构"),
        (
            {"choices": [{"finish_reason": "length", "message": {"content": "SECRET"}}]},
            "输出长度上限",
        ),
        (
            {"choices": [{"finish_reason": "content_filter", "message": {"content": "SECRET"}}]},
            "拦截",
        ),
        (
            {"choices": [{"finish_reason": "SECRET", "message": {"content": "SECRET"}}]},
            "未正常完成",
        ),
        ({"choices": [{"finish_reason": "stop", "message": {"content": ""}}]}, "空回复"),
        (
            {"choices": [{"finish_reason": "stop", "message": {"content": '{"message":"SECRET"'}}]},
            "合法的 JSON",
        ),
        (
            {
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {
                            "content": '{"message":"ok","tool":{"name":"query","project_id":"SECRET"}}'
                        },
                    }
                ]
            },
            "工具参数",
        ),
        (
            {"choices": [{"finish_reason": "stop", "message": {"content": '{"SECRET":"value"}'}}]},
            "字段",
        ),
        (
            {
                "choices": [{"finish_reason": "stop", "message": {"content": '{"message":"ok"}'}}],
                "usage": ["SECRET"],
            },
            "用量统计",
        ),
    ],
)
def test_provider_failures_are_specific_and_do_not_expose_response(monkeypatch, payload, hint):
    from ivistek_platform.modules.ai.models import Settings

    monkeypatch.setattr(
        "ivistek_platform.modules.assistant.provider.CompatibleProvider.request",
        lambda *args, **kwargs: payload,
    )
    with pytest.raises(BusinessError, match=hint) as error:
        CompatibleChat().reply(Settings(), "", [])
    assert "SECRET" not in error.value.message
