import sys
import threading
import time
import types
import urllib.request

import pytest
from fastapi import FastAPI

from robocad.gui_launcher import CoreServer, Lifecycle, find_free_port, run_gui, run_headless


def make_app() -> FastAPI:
    app = FastAPI()

    @app.get("/ping")
    def ping() -> dict[str, str]:
        return {"ok": "yes"}

    return app


def test_server_starts_and_stops() -> None:
    server = CoreServer(make_app(), "127.0.0.1", find_free_port())
    server.start()
    with urllib.request.urlopen(f"{server.url}/ping", timeout=3) as resp:
        assert resp.status == 200
    server.stop()
    assert not server.is_running


def test_request_stop_is_idempotent() -> None:
    server = CoreServer(make_app(), "127.0.0.1", find_free_port())
    life = Lifecycle(server)
    calls: list[int] = []
    life.add_closer(lambda: calls.append(1))
    life.request_stop()
    life.request_stop()
    assert calls == [1]


def test_shutdown_runs_hook_once_and_stops_server() -> None:
    server = CoreServer(make_app(), "127.0.0.1", find_free_port())
    hook_calls: list[int] = []
    life = Lifecycle(server, lambda: hook_calls.append(1))
    server.start()
    life.shutdown()
    life.shutdown()
    assert hook_calls == [1]
    assert not server.is_running


def test_wait_returns_when_stop_requested_from_other_thread() -> None:
    server = CoreServer(make_app(), "127.0.0.1", find_free_port())
    life = Lifecycle(server)
    threading.Timer(0.2, life.request_stop).start()
    started = time.monotonic()
    life.wait()
    assert time.monotonic() - started < 3


class _FakeEvent:
    def __init__(self) -> None:
        self.handlers: list = []

    def __iadd__(self, handler):
        self.handlers.append(handler)
        return self

    def fire(self) -> None:
        for handler in self.handlers:
            handler()


class _FakeWindow:
    def __init__(self) -> None:
        self.events = types.SimpleNamespace(closed=_FakeEvent())
        self.destroyed = False

    def destroy(self) -> None:
        self.destroyed = True


def test_run_gui_closes_cleanly_when_window_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    window = _FakeWindow()
    fake = types.ModuleType("webview")
    fake.create_window = lambda *a, **k: window  # type: ignore[attr-defined]

    def fake_start(**kwargs: object) -> None:
        time.sleep(0.2)
        window.events.closed.fire()  # user closes the window

    fake.start = fake_start  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "webview", fake)

    hook_calls: list[int] = []
    code = run_gui(make_app(), token="t", on_shutdown=lambda: hook_calls.append(1))
    assert code == 0
    assert hook_calls == [1]
    assert window.destroyed


def test_run_headless_stops_on_sigint() -> None:
    import os
    import signal

    previous = signal.getsignal(signal.SIGINT)
    timer = threading.Timer(0.7, lambda: os.kill(os.getpid(), signal.SIGINT))
    timer.start()
    try:
        started = time.monotonic()
        assert run_headless(make_app(), port=find_free_port()) == 0
        assert time.monotonic() - started < 5
    finally:
        timer.cancel()
        signal.signal(signal.SIGINT, previous)
