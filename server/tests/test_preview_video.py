"""Real station encoding, keyframe recovery, relay admission and cancellation."""

import asyncio
import importlib
import io
import threading
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock

import av
import numpy as np
import pytest
from ivistek_platform.modules.projects.models import BusinessError
from ivistek_platform.modules.stations.video import PreviewResponse, PreviewVideos
from ivistek_platform.modules.stations.video_relay import VideoRelay, validate_fragment
from ivistek_runtime.media import MAX_FRAGMENT_BYTES, Fragment, VideoBuffer


@pytest.fixture
def encoder_module(root, monkeypatch):
    monkeypatch.syspath_prepend(str(root / "station/src"))
    return importlib.import_module("ivistek_station.video_encoder")


def packets(module, fps=25, count=51):
    encoder = module.VideoEncoder(960, 540, fps)
    try:
        return [
            encoder.encode(np.full((540, 960, 3), index, dtype=np.uint8), index / fps)
            for index in range(count)
        ]
    finally:
        encoder.close()


def test_station_fragments_relay_unchanged_and_decode_with_media_time(encoder_module):
    chunks = packets(encoder_module)
    for packet in chunks:
        validate_fragment(packet)
    with av.open(io.BytesIO(b"".join(p.data for p in chunks))) as container:
        assert container.streams.video[0].codec_context.extradata[1:4].hex().upper() == "42C033"
        frames = list(container.decode(video=0))
    assert len(frames) == 50
    assert {(f.width, f.height) for f in frames} == {(960, 540)}
    assert [float(f.time) for f in frames] == pytest.approx([i / 25 for i in range(50)])


@pytest.mark.parametrize("fps", [1, 5, 25, 30])
def test_new_viewer_can_decode_latest_gop_at_every_supported_rate(encoder_module, fps):
    buffer = VideoBuffer()
    for packet in packets(encoder_module, fps, fps * 3 + 2):
        buffer.publish(packet)
    joined = buffer.read("", -1, 0)
    assert joined[0].init and joined[1].keyframe
    with av.open(io.BytesIO(b"".join(p.data for p in joined))) as container:
        frames = list(container.decode(video=0))
    assert frames and float(frames[0].time) >= 2


def test_gap_drops_interframes_until_keyframe_and_overflow_is_bounded():
    b = VideoBuffer()
    init = Fragment("a" * 32, 0, False, True, b"init")
    b.publish(init)
    assert b.publish(replace(init, sequence=1, init=False, keyframe=True))
    assert not b.publish(replace(init, sequence=3, init=False))
    assert b.read(init.epoch, 1, 0) == []
    assert b.publish(replace(init, sequence=4, init=False, keyframe=True))
    assert b.read(init.epoch, 1, 0)[0] == init
    for sequence in range(5, 70):
        b.publish(replace(init, sequence=sequence, init=False, data=b"x" * MAX_FRAGMENT_BYTES))
    assert b.size <= 8 * 1024 * 1024
    assert not b.frames
    with pytest.raises(ValueError):
        b.publish(replace(init, data=b"x" * (MAX_FRAGMENT_BYTES + 1)))


def test_relay_revision_scope_expiry_and_rpc_rotation(encoder_module):
    relay = VideoRelay()
    chunks = packets(encoder_module)
    assert not relay.publish("s", "v", 1, "boot", chunks[0])
    buffer = relay.request("s", "v", 1, "boot")
    for packet in chunks:
        assert relay.publish("s", "v", 1, "boot", packet)
    last = buffer.last_sequence
    assert relay.publish("s", "v", 1, "boot", chunks[0])
    assert buffer.last_sequence == last
    assert not relay.publish("s", "v", 2, "boot", chunks[-1])
    replacement = relay.request("s", "v", 2, "boot")
    assert replacement is not buffer and buffer.header is None
    relay.demands[("s", "v")].expires = 0
    assert relay.wanted("s") == []


def test_bad_mp4_boxes_fail_without_codec():
    for data in (b"x", b"\x00\x00\x00\x09moof", b"\x00\x00\x00\x08free"):
        with pytest.raises(ValueError):
            validate_fragment(Fragment("a" * 32, 1, True, False, data))


def test_keyframe_boundary_does_not_interrupt_existing_reader(encoder_module):
    buffer = VideoBuffer()
    chunks = packets(encoder_module, count=81)
    for packet in chunks[:25]:
        buffer.publish(packet)
    # The reader has seen frame 23; next keyframe arrives before its next read.
    for packet in chunks[25:28]:
        buffer.publish(packet)
    continuation = buffer.read(chunks[0].epoch, 23, 0)
    assert [p.sequence for p in continuation] == [24, 25, 26, 27]
    assert not any(p.init for p in continuation)


def test_noisy_2k_keyframes_respect_transport_bound(encoder_module):
    encoder = encoder_module.VideoEncoder(2560, 1440)
    random = np.random.default_rng(123)
    chunks = []
    try:
        for index in range(8):
            chunks.append(
                encoder.encode(random.integers(0, 255, (1440, 2560, 3), dtype=np.uint8), index / 25)
            )
    finally:
        encoder.close()
    assert all(len(chunk.data) <= MAX_FRAGMENT_BYTES for chunk in chunks)
    with av.open(io.BytesIO(b"".join(p.data for p in chunks))) as stream:
        assert len(list(stream.decode(video=0))) == 7


def test_stream_limit_disconnect_and_source_disabled_release_resources(encoder_module):
    async def check():
        buffer = VideoBuffer()
        for packet in packets(encoder_module):
            buffer.publish(packet)
        service = SimpleNamespace(video_preview=Mock(return_value=buffer))
        videos = PreviewVideos(service)
        videos.slots = threading.BoundedSemaphore(1)
        stream = videos.stream("s", "v")
        assert await anext(stream) == buffer.header.data
        with pytest.raises(BusinessError) as error:
            await anext(videos.stream("s", "v"))
        assert error.value.status == 429
        await stream.aclose()
        assert videos.slots.acquire(blocking=False)
        videos.slots.release()
        service.video_preview.side_effect = BusinessError(409, "disabled")
        with pytest.raises(BusinessError):
            await anext(videos.stream("s", "v"))
        assert videos.slots.acquire(blocking=False)

    asyncio.run(check())


def test_broken_response_headers_close_prefetched_iterator():
    async def check():
        closed = False

        async def stream():
            nonlocal closed
            try:
                yield b"init"
            finally:
                closed = True

        iterator = stream()
        response = PreviewResponse(iterator, await anext(iterator))

        async def receive():
            return {"type": "http.disconnect"}

        async def send(message):
            raise RuntimeError("broken")

        with pytest.raises(RuntimeError, match="broken"):
            await response({"type": "http", "asgi": {"spec_version": "2.4"}}, receive, send)
        assert closed

    asyncio.run(check())
