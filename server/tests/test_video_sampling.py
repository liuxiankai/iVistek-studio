"""Media-clock sampling avoids dropping near-equal-rate frames due to wall-clock jitter."""

import importlib


def test_near_25fps_video_keeps_consecutive_frames_and_resets_at_loop(root, monkeypatch):
    monkeypatch.syspath_prepend(str(root / "station/src"))
    sampler_type = importlib.import_module("ivistek_station.sampling").FileSampler
    sampler = sampler_type(25.006919897086384, 25)
    selected = [index for index in range(1000) if sampler.take(index)]
    assert selected == list(range(1000))
    sampler.reset()
    assert all(sampler.take(index) for index in range(100))


def test_sampling_selects_even_media_intervals_and_never_duplicates_frames(root, monkeypatch):
    monkeypatch.syspath_prepend(str(root / "station/src"))
    sampler_type = importlib.import_module("ivistek_station.sampling").FileSampler
    sampler = sampler_type(30, 5)
    assert [i for i in range(300) if sampler.take(i)] == list(range(0, 300, 6))
    sampler = sampler_type(29.97, 25)
    selected = [i for i in range(2997) if sampler.take(i)]
    assert len(selected) == 2500
    assert all(b - a in {1, 2} for a, b in zip(selected, selected[1:], strict=False))
    sampler = sampler_type(15, 30)
    assert all(sampler.take(i) for i in range(150))
