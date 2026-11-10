"""Bounded latest-frame pipe delivery and decoder process lifetime."""

import importlib
import io
import os
import subprocess
import threading
import time
from pathlib import Path

import pytest
from ivistek_contracts.v1 import station_pb2 as pb
from ivistek_runtime.media import MAX_FRAGMENT_BYTES


@pytest.fixture
def capture_modules(root, monkeypatch):
    monkeypatch.syspath_prepend(str(root / "station/src"))
    return (
        importlib.import_module("ivistek_station.capture"),
        importlib.import_module("ivistek_station.capture_transport"),
        importlib.import_module("ivistek_station.agent"),
    )


def test_both_assignments_accept_30fps_2k_and_reject_excess(capture_modules):
    _, _, agent = capture_modules
    assignment = pb.StationAssignment(
        protocol_major=1,
        preview_lease_seconds=5,
        sources=[
            pb.VideoSource(
                id="a" * 32,
                name="camera",
                kind="rtsp",
                address="rtsp://camera/live",
                preview_fps=30,
                preview_width=2560,
            )
        ],
        detection_captures=[
            pb.DetectionCapture(session_id="b" * 32, source_id="a" * 32, fps=30, width=2560)
        ],
    )
    assert agent.valid_assignment(assignment)
    assignment.detection_captures[0].fps = 31
    assert not agent.valid_assignment(assignment)
    assignment.detection_captures[0].fps = 30
    assignment.sources[0].preview_width = 2561
    assert not agent.valid_assignment(assignment)


def test_pipe_partial_reads_keep_frame_pairing_and_drop_old_frames(capture_modules, tmp_path):
    capture_module, transport, _ = capture_modules
    stream = io.BytesIO()
    for sequence in range(1, 101):
        status = dict(
            state="live",
            error_code="",
            width=640,
            height=480,
            sequence=sequence,
            updated=time.monotonic(),
        )
        transport.write_packet(stream, status, str(sequence).encode())

    class Fragmented(io.BytesIO):
        def read(self, size=-1):
            return super().read(min(3, size) if size >= 0 else 3)

    ready = threading.Event()
    capture = capture_module.Capture(tmp_path, pb.VideoSource(), ready)
    capture.receive(Fragmented(stream.getvalue()))
    assert ready.is_set()
    capture.read_status()
    assert capture.latest["sequence"] == 100
    assert capture.current_frame == (100, b"100")
    assert capture.pending is None
    capture.close()
    assert capture.current_frame is None


def test_pipe_bounds_and_truncation_fail_closed(capture_modules):
    _, transport, _ = capture_modules
    for payload in (
        transport.HEADER.pack(4097, 0),
        transport.HEADER.pack(1, MAX_FRAGMENT_BYTES + 1),
    ):
        with pytest.raises(ValueError):
            transport.read_packet(io.BytesIO(payload))
    for payload in (b"x", transport.HEADER.pack(10, 0) + b"{}"):
        with pytest.raises(EOFError):
            transport.read_packet(io.BytesIO(payload))
    assert transport.read_packet(io.BytesIO()) is None


def test_real_decoder_uses_memory_after_consumer_pause(
    capture_modules, root, tmp_path, monkeypatch
):
    capture_module, _, _ = capture_modules
    binary = root / "station/.venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    # Only the decoder runs in the station environment; no station service is started.
    monkeypatch.setattr(capture_module.sys, "executable", str(binary))
    video = tmp_path / "sample.avi"
    subprocess.run(
        [
            str(binary),
            "-c",
            "import cv2,numpy as np,sys; "
            "writer=cv2.VideoWriter(sys.argv[1],cv2.VideoWriter_fourcc(*'MJPG'),30,(320,240)); "
            "assert writer.isOpened(); "
            "[writer.write(np.full((240,320,3),value*8,dtype=np.uint8)) for value in range(30)]; "
            "writer.release()",
            str(video),
        ],
        check=True,
        timeout=15,
    )
    capture = capture_module.Capture(
        tmp_path,
        pb.VideoSource(
            id="a" * 32,
            name="sample",
            kind="file",
            address=str(video),
            loop=True,
            preview_fps=30,
            preview_width=2560,
        ),
    )

    def wait_frame(after):
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            capture.tick()
            frame = capture.frame()
            if frame and frame[0] > after:
                return frame
            assert capture.latest["state"] not in {"error", "ended", "retrying"}
            time.sleep(0.01)
        pytest.fail("Decoder stopped delivering frames")

    try:
        first = wait_frame(0)
        process = capture.process
        sequence = capture.latest["sequence"]
        time.sleep(0.5)
        assert process.poll() is None
        assert wait_frame(first[0])[0] > first[0]
        assert capture.latest["sequence"] > sequence + 1
        assert not list(Path(capture.temporary.name).iterdir())
        assert capture.process is process
    finally:
        reader = capture.reader
        capture.close()
        assert not reader.is_alive()


def test_shared_decoder_keeps_position_when_detection_joins_and_leaves(
    capture_modules, root, tmp_path, monkeypatch
):
    import importlib

    import av

    capture_module, _, _ = capture_modules
    pipeline = importlib.import_module("ivistek_station.capture_pipeline")
    binary = root / "station/.venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    monkeypatch.setattr(capture_module.sys, "executable", str(binary))
    video = tmp_path / "shared.avi"
    subprocess.run(
        [
            str(binary),
            "-c",
            "import cv2,numpy as np,sys; w=cv2.VideoWriter(sys.argv[1],cv2.VideoWriter_fourcc(*'MJPG'),25,(640,480)); [w.write(np.full((480,640,3),i%255,np.uint8)) for i in range(150)]; w.release()",
            str(video),
        ],
        check=True,
        timeout=15,
    )
    capture = capture_module.Capture(
        tmp_path,
        pb.VideoSource(
            id="a" * 32,
            name="shared",
            kind="file",
            address=str(video),
            loop=True,
            preview_fps=25,
            preview_width=640,
        ),
    )
    capture.configure(pipeline.Consumers(video=True))

    def wait(predicate, seconds=8):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            capture.tick()
            if result := predicate():
                return result
            time.sleep(0.02)
        pytest.fail("Shared capture stopped delivering")

    try:
        fragments = wait(lambda: capture.video.read("", -1, 0))
        process = capture.process
        epoch = fragments[0].epoch
        capture.configure(
            pipeline.Consumers(
                video=True,
                detection=pipeline.DetectionSample(session_id="b" * 32, fps=5, width=320),
            )
        )
        first = wait(lambda: capture.packet("b" * 32))
        with av.open(io.BytesIO(first[1])) as image:
            assert image.streams.video[0].width == 320
        assert capture.process is process
        assert capture.video.header.epoch == epoch
        # Leave video unread for over two GOPs: detection and decoding continue.
        time.sleep(2.2)
        second = wait(lambda: capture.packet("b" * 32))
        assert second[0]["sequence"] > first[0]["sequence"]
        joined = capture.video.read("", -1, 0)
        with av.open(io.BytesIO(b"".join(p.data for p in joined))) as movie:
            assert list(movie.decode(video=0))
        capture.configure(pipeline.Consumers(video=True))
        assert capture.packet("b" * 32) is None
        assert capture.process is process and capture.video.header.epoch == epoch
    finally:
        capture.close()
        assert process.poll() is not None
