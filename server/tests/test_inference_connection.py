"""A shared inference transport is bounded under concurrent access and closed once."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager

import pytest
from ivistek_platform.modules.validation.client import InferenceClient
from ivistek_runtime.config import Endpoint


def test_concurrent_calls_share_transport_and_shutdown_prevents_reopening(monkeypatch):
    channel = object()
    opened, closed = [], []

    @contextmanager
    def connection(endpoint):
        opened.append(endpoint)
        try:
            yield channel
        finally:
            closed.append(channel)

    monkeypatch.setattr("ivistek_platform.modules.validation.client.connect", connection)
    client = InferenceClient(Endpoint(address="127.0.0.1:45103"))

    def use(_):
        with client.connection() as current:
            return current

    with ThreadPoolExecutor(8) as pool:
        assert all(current is channel for current in pool.map(use, range(32)))
    assert len(opened) == 1 and not closed
    client.close()
    client.close()
    assert closed == [channel]
    with pytest.raises(InterruptedError):
        use(None)
    assert len(opened) == 1
