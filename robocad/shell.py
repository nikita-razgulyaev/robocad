"""`robocad gui`: start the core on a loopback port with a fresh token and open the UI.

Window: pywebview (WebView2 on Windows) if installed, otherwise the default browser.
The UI bundle must be built first (`cd ui && npm install && npm run build`).
"""

from __future__ import annotations

import os
import secrets
import socket
import threading
import time
import webbrowser

import uvicorn

from robocad.server.app import create_app, default_ui_dir


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def run_gui(no_window: bool = False) -> None:
    if not (default_ui_dir() / "index.html").exists():
        raise SystemExit("UI is not built: run `cd ui && npm install && npm run build` first")
    token = os.environ.get("ROBOCAD_TOKEN") or secrets.token_urlsafe(24)
    port = int(os.environ.get("ROBOCAD_PORT") or _free_port())
    server = uvicorn.Server(
        uvicorn.Config(create_app(token=token), host="127.0.0.1", port=port, log_level="warning")
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        if not thread.is_alive():
            raise SystemExit("core failed to start")
        time.sleep(0.05)
    url = f"http://127.0.0.1:{port}/?token={token}"
    print(f"RoboCAD core ready: {url}", flush=True)
    try:
        if no_window:
            thread.join()
            return
        try:
            import webview  # type: ignore[import-not-found,unused-ignore]
        except ImportError:
            webbrowser.open(url)
            thread.join()
            return
        webview.create_window("RoboCAD", url, width=1500, height=900)
        webview.start()
    except KeyboardInterrupt:
        pass
    finally:
        server.should_exit = True
        thread.join(timeout=5)
