"""Native-window launcher and clean shutdown for the RoboCAD core.

- The core (uvicorn) runs in a daemon thread; the UI is shown in a native
  window (pywebview / WebView2) instead of a browser tab.
- Closing the window, Ctrl+C, Ctrl+Break or closing the console all lead to
  the same idempotent shutdown path.
- On Windows the console control handler runs on its own thread, so Ctrl+C
  works even while the main thread is blocked inside the GUI loop.
"""

from __future__ import annotations

import contextlib
import signal
import socket
import sys
import threading
import time
from collections.abc import Callable
from typing import Any

import uvicorn

STARTUP_TIMEOUT_S = 15.0
SHUTDOWN_TIMEOUT_S = 5.0
POLL_INTERVAL_S = 0.5

# Windows console control events: Ctrl+C, Ctrl+Break, close, logoff, shutdown.
_WIN_STOP_EVENTS = frozenset({0, 1, 2, 5, 6})


def find_free_port(host: str = "127.0.0.1") -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind((host, 0))
        return int(sock.getsockname()[1])


class CoreServer:
    """uvicorn running in a daemon thread with explicit start/stop."""

    def __init__(self, app: Any, host: str, port: int) -> None:
        self.host = host
        self.port = port
        config = uvicorn.Config(app, host=host, port=port, log_level="warning")
        self._server = uvicorn.Server(config)
        self._thread = threading.Thread(
            target=self._server.run, name="robocad-core", daemon=True
        )

    @property
    def url(self) -> str:
        return f"http://{self.host}:{self.port}"

    @property
    def is_running(self) -> bool:
        return self._thread.is_alive()

    def start(self, timeout: float = STARTUP_TIMEOUT_S) -> None:
        self._thread.start()
        deadline = time.monotonic() + timeout
        while not self._server.started:
            if not self._thread.is_alive():
                raise RuntimeError("Core server exited during startup")
            if time.monotonic() > deadline:
                self.stop()
                raise TimeoutError(f"Core server did not start within {timeout:.0f} s")
            time.sleep(0.05)

    def stop(self, timeout: float = SHUTDOWN_TIMEOUT_S) -> None:
        self._server.should_exit = True
        if self._thread.is_alive():
            self._thread.join(timeout)


class Lifecycle:
    """Idempotent stop request + one-time final cleanup."""

    def __init__(
        self, server: CoreServer, on_shutdown: Callable[[], None] | None = None
    ) -> None:
        self._server = server
        self._on_shutdown = on_shutdown
        self._lock = threading.Lock()
        self._stop_requested = False
        self._closed = False
        self._stopped = threading.Event()
        self._closers: list[Callable[[], None]] = []

    def add_closer(self, closer: Callable[[], None]) -> None:
        """Register something to close on stop (e.g. window.destroy)."""
        self._closers.append(closer)

    def request_stop(self, *_: Any) -> None:
        """Safe to call from any thread, any number of times."""
        with self._lock:
            if self._stop_requested:
                return
            self._stop_requested = True
        for closer in self._closers:
            with contextlib.suppress(Exception):
                closer()
        self._stopped.set()

    def wait(self) -> None:
        """Block until a stop is requested; wakes up regularly so signals are delivered."""
        try:
            while not self._stopped.wait(POLL_INTERVAL_S):
                pass
        except KeyboardInterrupt:
            self.request_stop()

    def shutdown(self) -> None:
        """Final cleanup. Call once from the main thread."""
        with self._lock:
            if self._closed:
                return
            self._closed = True
        self.request_stop()
        if self._on_shutdown is not None:
            try:
                self._on_shutdown()  # e.g. flush autosave
            except Exception as exc:  # shutdown must continue
                print(f"RoboCAD: shutdown hook failed: {exc}", file=sys.stderr)
        self._server.stop()


def install_stop_handlers(request_stop: Callable[[], None]) -> object:
    """Route Ctrl+C / Ctrl+Break / console close to request_stop.

    Returns an object that must be kept referenced for the process lifetime
    (the Windows callback is garbage-collected otherwise).
    """

    def _on_signal(*_: Any) -> None:
        request_stop()

    signal.signal(signal.SIGINT, _on_signal)
    if hasattr(signal, "SIGBREAK"):
        signal.signal(signal.SIGBREAK, _on_signal)

    if sys.platform != "win32":
        return None

    import ctypes

    handler_type = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_uint)

    def _console_handler(ctrl_type: int) -> int:
        if ctrl_type in _WIN_STOP_EVENTS:
            request_stop()
            return 1  # handled
        return 0

    callback = handler_type(_console_handler)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.SetConsoleCtrlHandler(callback, True)
    return callback


def run_gui(
    app: Any,
    *,
    token: str,
    host: str = "127.0.0.1",
    port: int = 0,
    title: str = "RoboCAD",
    size: tuple[int, int] = (1440, 900),
    min_size: tuple[int, int] = (960, 600),
    debug: bool = False,
    on_shutdown: Callable[[], None] | None = None,
) -> int:
    """Start the core and show the UI in a native window. Blocks until closed."""
    try:
        import webview  # pywebview
    except ImportError as exc:
        raise RuntimeError(
            "pywebview is not installed. Run: pip install \"pywebview>=5\""
        ) from exc

    server = CoreServer(app, host, port or find_free_port(host))
    life = Lifecycle(server, on_shutdown)
    server.start()
    url = f"{server.url}/?token={token}"

    window = webview.create_window(
        title, url, width=size[0], height=size[1], min_size=min_size
    )
    life.add_closer(window.destroy)
    window.events.closed += life.request_stop

    keep_alive = install_stop_handlers(life.request_stop)  # noqa: F841
    start_kwargs: dict[str, Any] = {"debug": debug, "private_mode": False}
    if sys.platform == "win32":
        start_kwargs["gui"] = "edgechromium"  # WebView2, never the old IE engine
    try:
        webview.start(**start_kwargs)  # returns after the window is closed
    finally:
        life.shutdown()
    return 0


def run_headless(
    app: Any,
    *,
    host: str = "127.0.0.1",
    port: int = 8765,
    on_shutdown: Callable[[], None] | None = None,
) -> int:
    """Run the core without a window (`robocad serve`). Stops on Ctrl+C."""
    server = CoreServer(app, host, port)
    life = Lifecycle(server, on_shutdown)
    server.start()
    keep_alive = install_stop_handlers(life.request_stop)  # noqa: F841
    print(f"RoboCAD core listening on {server.url} (Ctrl+C to stop)")
    try:
        life.wait()
    finally:
        life.shutdown()
    return 0
