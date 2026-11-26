"""Video ingestion exercises real codecs, cancellation, provenance and durable restart."""

import hashlib
import io
import time
from fractions import Fraction
from uuid import uuid4

import av
import pytest
from conftest import free_port
from fastapi.testclient import TestClient
from ivistek_platform.app import create_app
from ivistek_platform.modules.data.service import DataService
from ivistek_platform.modules.data.video import VideoOptions
from ivistek_platform.modules.projects.models import BusinessError, ProjectInput
from ivistek_runtime.config import Deployment, Endpoint, Node
from PIL import Image
from pydantic import ValidationError
from test_projects_data import add_file, drain, png
from test_projects_data import services as project_services

services = project_services


def video_bytes(timestamps=None):
    output = io.BytesIO()
    with av.open(output, mode="w", format="mp4") as container:
        stream = container.add_stream("mpeg4", rate=10)
        stream.width, stream.height, stream.pix_fmt = 160, 120, "yuv420p"
        for index in range(30) if timestamps is None else timestamps:
            with Image.new("RGB", (160, 120), ((index * 7) % 256, 50, 100)) as image:
                frame = av.VideoFrame.from_image(image)
            frame.pts = index
            frame.time_base = Fraction(1, 10)
            for packet in stream.encode(frame):
                container.mux(packet)
        for packet in stream.encode():
            container.mux(packet)
    return output.getvalue()


def accept_video(data, project_id, batch_id, content=None):
    content = video_bytes() if content is None else content
    temporary = data.files.staging / f"{uuid4().hex}.part"
    temporary.write_bytes(content)
    try:
        data.videos.accept(
            project_id,
            batch_id,
            "现场.mp4",
            hashlib.sha256(content).hexdigest(),
            len(content),
            temporary,
        )
    finally:
        temporary.unlink(missing_ok=True)


def test_real_video_range_provenance_dedup_and_cleanup(services):
    projects, project, data = services
    options = VideoOptions(interval_seconds=0.5, start_seconds=0.5, end_seconds=2)
    for attempt in range(2):
        batch = data.create_batch(project.id, f"视频 {attempt}", options)
        accept_video(data, project.id, batch["id"])
        accept_video(data, project.id, batch["id"])  # Identical upload replay.
        with pytest.raises(BusinessError):
            projects.archive(project.id, True)
        data.submit(project.id, batch["id"])
        drain(data)
        summary = data.batch(project.id, batch["id"])
        assert summary["state"] == "completed"
        assert summary["video"]["extracted"] == 3
        assert summary["succeeded"] == (3 if attempt == 0 else 0)
        assert summary["duplicate"] == (0 if attempt == 0 else 3)
        assert not data.videos.source(batch["id"]).exists()
    images = data.images(project.id, "", "", 1, 48)["items"]
    assert len(images) == 3
    assert [row["timestamp_seconds"] for row in images] == [0.5, 1, 1.5]
    assert all(row["source_video"] == "现场.mp4" for row in images)
    assert all(data.files.thumbnail(row["id"]).exists() for row in images)


def test_frame_order_across_batches_filters_pages_and_processing_times(services):
    _, project, data = services
    batches = []
    for start in (0, 1.5):
        batch = data.create_batch(
            project.id,
            f"video-{start}",
            VideoOptions(interval_seconds=0.5, start_seconds=start, end_seconds=start + 1.5),
        )
        accept_video(data, project.id, batch["id"])
        data.submit(project.id, batch["id"])
        drain(data)
        batches.append(batch["id"])
    ordinary = data.create_batch(project.id, "photos")
    photos = [
        add_file(data, project.id, ordinary["id"], png((i, 2, 3)), f"photo-{i}.png")
        for i in range(2)
    ]
    data.submit(project.id, ordinary["id"])
    drain(data)
    with data.db.connect(write=True) as connection:
        # Delayed/restarted processing must not move old video frames ahead of a new batch.
        connection.execute(
            "UPDATE images SET created_at='2099-01-01' WHERE batch_id=?", (batches[0],)
        )
        for index, identifier in enumerate(photos):
            connection.execute(
                "UPDATE images SET created_at=? WHERE id=?", (f"2026-01-0{index + 1}", identifier)
            )
    rows = data.images(project.id, "", "", 1, 48)["items"]
    assert [row["id"] for row in rows[:2]] == photos[::-1]
    assert [row["batch_id"] for row in rows[2:]] == [batches[1]] * 3 + [batches[0]] * 3
    assert [row["timestamp_seconds"] for row in rows[2:]] == [1.5, 2, 2.5, 0, 0.5, 1]
    paged = [
        row for page in range(1, 5) for row in data.images(project.id, "", "", page, 2)["items"]
    ]
    assert [row["id"] for row in paged] == [row["id"] for row in rows]
    filtered = data.images(project.id, "", batches[0], 1, 48, "unannotated")["items"]
    assert [row["timestamp_seconds"] for row in filtered] == [0, 0.5, 1]
    searched = data.images(project.id, "现场", "", 1, 48)["items"]
    assert [row["id"] for row in searched] == [row["id"] for row in rows[2:]]


@pytest.mark.parametrize(
    "content,options,detail",
    [
        (b"broken-video", VideoOptions(), "解码失败"),
        (None, VideoOptions(start_seconds=10), "超出视频时长"),
        (b"#EXTM3U\nhttp://127.0.0.1/private\n", VideoOptions(), "解码失败"),
    ],
)
def test_invalid_video_is_terminal_and_releases_source(services, content, options, detail):
    _, project, data = services
    batch = data.create_batch(project.id, "错误视频", options)
    accept_video(data, project.id, batch["id"], content)
    data.submit(project.id, batch["id"])
    drain(data)
    result = data.batch(project.id, batch["id"])
    assert result["state"] == "failed"
    assert detail in result["video"]["error"]
    assert not data.videos.source(batch["id"]).exists()
    assert not data.process_one()


def test_stop_and_restart_reuses_committed_frames(services, monkeypatch):
    _, project, data = services
    batch = data.create_batch(project.id, "断点恢复", VideoOptions(interval_seconds=0.5))
    accept_video(data, project.id, batch["id"])
    data.submit(project.id, batch["id"])
    active = data.videos.active

    def stop_after_frame(batch_id):
        if data.batch(project.id, batch_id)["total"] >= 2:
            data.stop.set()
        return active(batch_id)

    monkeypatch.setattr(data.videos, "active", stop_after_frame)
    data.process_one()
    assert data.batch(project.id, batch["id"])["total"] == 2
    assert data.videos.source(batch["id"]).exists()
    restarted = DataService(data.db, data.files)
    restarted.start()
    try:
        deadline = time.monotonic() + 5
        while (
            time.monotonic() < deadline
            and restarted.batch(project.id, batch["id"])["state"] != "completed"
        ):
            time.sleep(0.02)
        result = restarted.batch(project.id, batch["id"])
        assert (result["total"], result["succeeded"], result["duplicate"]) == (6, 6, 0)
        assert not restarted.videos.source(batch["id"]).exists()
    finally:
        restarted.close()


def test_cancel_during_extraction_does_not_publish_pending_frames(services, monkeypatch):
    _, project, data = services
    batch = data.create_batch(project.id, "取消抽帧", VideoOptions(interval_seconds=0.5))
    accept_video(data, project.id, batch["id"])
    data.submit(project.id, batch["id"])
    active = data.videos.active

    def cancel_after_frame(batch_id):
        if data.batch(project.id, batch_id)["total"]:
            data.cancel(project.id, batch_id)
        return active(batch_id)

    monkeypatch.setattr(data.videos, "active", cancel_after_frame)
    drain(data)
    data._clean_cancelled()
    assert data.batch(project.id, batch["id"])["state"] == "cancelled"
    assert data.images(project.id, "", "", 1, 48)["total"] == 0
    assert not list(data.files.staging.iterdir())


def test_video_batch_isolation_and_immutable_options(services):
    projects, project, data = services
    batch = data.create_batch(project.id, "视频", VideoOptions())
    other = projects.create(ProjectInput(name="另一项目"))
    with pytest.raises(BusinessError):
        accept_video(data, other.id, batch["id"])
    with pytest.raises(BusinessError):
        add_file(data, project.id, batch["id"], png())
    with pytest.raises(BusinessError):
        data.submit(project.id, batch["id"])
    accept_video(data, project.id, batch["id"])
    with pytest.raises(BusinessError):
        accept_video(data, project.id, batch["id"], b"different")
    data.cancel(project.id, batch["id"])
    data._clean_cancelled()
    with pytest.raises(BusinessError):
        accept_video(data, project.id, batch["id"])


def test_decode_progress_updates_before_first_requested_frame(services, monkeypatch):
    from ivistek_platform.modules.data import video

    _, project, data = services
    batch = data.create_batch(
        project.id, "late-start", VideoOptions(start_seconds=2, interval_seconds=0.5)
    )
    accept_video(data, project.id, batch["id"])
    data.submit(project.id, batch["id"])
    clock = iter(index * 0.6 for index in range(200))
    monkeypatch.setattr(video, "monotonic", lambda: next(clock))
    active = data.videos.active
    progress = []

    def observe(batch_id):
        summary = data.batch(project.id, batch_id)["video"]
        if summary["extracted"] == 0:
            progress.append(summary["position_seconds"])
        return active(batch_id)

    monkeypatch.setattr(data.videos, "active", observe)
    drain(data)
    assert any(0 < position < 2 for position in progress)
    result = data.batch(project.id, batch["id"])
    assert result["state"] == "completed"
    assert result["succeeded"] == 2


def test_timestamp_gaps_do_not_generate_catch_up_bursts(services):
    _, project, data = services
    batch = data.create_batch(project.id, "跳帧视频", VideoOptions(interval_seconds=0.5))
    accept_video(data, project.id, batch["id"], video_bytes([0, 1, 2, 20, 21, 22, 25, 26, 29]))
    data.submit(project.id, batch["id"])
    drain(data)
    assert data.batch(project.id, batch["id"])["state"] == "completed"
    images = data.images(project.id, "", batch["id"], 1, 48)["items"]
    assert [item["timestamp_seconds"] for item in images] == [0, 2, 2.5]


def test_late_range_seeks_without_decoding_the_whole_prefix(services, monkeypatch):
    from ivistek_platform.modules.data import video

    _, project, data = services
    content = video_bytes(range(240))
    batch = data.create_batch(
        project.id,
        "late-seek",
        VideoOptions(start_seconds=20.25, end_seconds=21.3, interval_seconds=0.5),
    )
    accept_video(data, project.id, batch["id"], content)
    data.submit(project.id, batch["id"])
    real_open = av.open
    decoded = []

    class CountingContainer:
        def __init__(self, *args, **kwargs):
            self.inner = real_open(*args, **kwargs)

        def __enter__(self):
            return self

        def __exit__(self, *args):
            self.inner.close()

        def __getattr__(self, name):
            return getattr(self.inner, name)

        def decode(self, stream):
            for frame in self.inner.decode(stream):
                decoded.append(frame.time)
                yield frame

    monkeypatch.setattr(video.av, "open", CountingContainer)
    drain(data)
    assert data.batch(project.id, batch["id"])["state"] == "completed"
    frames = data.images(project.id, "", batch["id"], 1, 48)["items"]
    assert [row["timestamp_seconds"] for row in frames] == [20.3, 20.8]
    assert len(decoded) < 40, "The 20-second prefix should not be decoded"


def test_unseekable_index_falls_back_to_clean_sequential_decode(services, monkeypatch):
    from ivistek_platform.modules.data import video

    _, project, data = services
    batch = data.create_batch(
        project.id, "no-index", VideoOptions(start_seconds=1, end_seconds=2, interval_seconds=0.5)
    )
    accept_video(data, project.id, batch["id"])
    data.submit(project.id, batch["id"])
    real_open = av.open
    opens = []

    class NoSeekContainer:
        def __init__(self, *args, **kwargs):
            self.inner = real_open(*args, **kwargs)
            opens.append(kwargs)

        def __enter__(self):
            return self

        def __exit__(self, *args):
            self.inner.close()

        def __getattr__(self, name):
            return getattr(self.inner, name)

        def seek(self, *args, **kwargs):
            raise av.error.InvalidDataError(1, "broken index")

    monkeypatch.setattr(video.av, "open", NoSeekContainer)
    drain(data)
    assert data.batch(project.id, batch["id"])["state"] == "completed"
    frames = data.images(project.id, "", batch["id"], 1, 48)["items"]
    assert [row["timestamp_seconds"] for row in frames] == [1, 1.5]
    assert len(opens) >= 2
    assert opens[0]["options"] == opens[1]["options"]


def test_output_limit_keeps_finished_frames_and_reports_failure(services, monkeypatch):
    from ivistek_platform.modules.data import video

    monkeypatch.setattr(video, "MAX_OUTPUT_BYTES", 1100)
    _, project, data = services
    batch = data.create_batch(project.id, "输出限额", VideoOptions())
    accept_video(data, project.id, batch["id"])
    data.submit(project.id, batch["id"])
    drain(data)
    result = data.batch(project.id, batch["id"])
    assert result["state"] == "failed"
    assert result["succeeded"] == 1
    assert "上限" in result["video"]["error"]
    assert not list(data.files.staging.iterdir())


def test_source_checksum_detects_modified_upload(services):
    _, project, data = services
    batch = data.create_batch(project.id, "校验视频", VideoOptions())
    accept_video(data, project.id, batch["id"])
    data.videos.source(batch["id"]).write_bytes(b"modified")
    data.submit(project.id, batch["id"])
    drain(data)
    result = data.batch(project.id, batch["id"])
    assert result["state"] == "failed"
    assert "校验失败" in result["video"]["error"]
    assert not data.videos.source(batch["id"]).exists()


@pytest.mark.parametrize(
    "values",
    [
        {"interval_seconds": 0},
        {"interval_seconds": float("nan")},
        {"start_seconds": 2, "end_seconds": 1},
        {"end_seconds": 7201},
        {"interval_seconds": 0.1, "end_seconds": 600},
        {"unknown": True},
    ],
)
def test_invalid_options_are_rejected(values):
    with pytest.raises(ValidationError):
        VideoOptions(**values)


def test_http_video_upload_validation_and_end_to_end(tmp_path, monkeypatch):
    monkeypatch.setenv("IVISTEK_RPC_TOKEN", "isolated-video-http-token-123456789012")
    config = Deployment(
        nodes={
            role: Node(
                service_id=role,
                data_dir=tmp_path / role,
                endpoint=Endpoint(address=f"127.0.0.1:{free_port()}"),
            )
            for role in ("platform", "trainer", "inference")
        },
    )
    with TestClient(create_app(config)) as client:
        project = client.post("/api/projects", json={"name": "视频 HTTP"}).json()["id"]
        base = f"/api/projects/{project}"
        assert (
            client.post(
                f"{base}/imports", json={"name": "错误", "video": {"interval_seconds": 0}}
            ).status_code
            == 422
        )
        batch = client.post(
            f"{base}/imports", json={"name": "视频", "video": {"interval_seconds": 1}}
        ).json()["id"]
        url = f"{base}/imports/{batch}/video?filename=sample.mp4"
        assert (
            client.put(
                url, content=b"", headers={"content-length": str(2 * 1024**3 + 1)}
            ).status_code
            == 413
        )
        assert client.put(url, content=b"").status_code == 422
        assert (
            client.put(
                f"{base}/imports/{batch}/files/{uuid4()}?filename=a.png", content=png()
            ).status_code
            == 409
        )
        assert client.put(url, content=video_bytes()).status_code == 204
        assert client.post(f"{base}/imports/{batch}/submit").status_code == 200
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            summary = client.get(f"{base}/imports/{batch}").json()
            if summary["state"] in ("completed", "failed"):
                break
            time.sleep(0.02)
        assert summary["state"] == "completed", summary
        assert summary["succeeded"] == 3
        images = client.get(f"{base}/images?batch_id={batch}").json()["items"]
        assert len(images) == 3
        assert images[0]["source_video"] == "sample.mp4"
        assert client.get(f"{base}/images/{images[0]['id']}/original").status_code == 200
        assert not list((tmp_path / "platform/images/staging").iterdir())
