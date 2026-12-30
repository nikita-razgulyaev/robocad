"""`robocad gui`: start the core on a loopback port with a fresh token and open the UI.

Default: a native window (pywebview / WebView2). Without pywebview this stops with a
clear message instead of silently opening a browser. `no_window=True` runs the core
only and prints the URL (open it in a browser yourself).
The UI bundle must be built first (`cd ui && npm install && npm run build`).

Ctrl+C, Ctrl+Break, closing the console and closing the window all stop the app
through one shutdown path (see robocad/gui_launcher.py).
"""

from __future__ import annotations

import os
import secrets
import sys
from typing import Any

from robocad.gui_launcher import (
    CoreServer,
    Lifecycle,
    find_free_port,
    install_stop_handlers,
)
from robocad.server.app import create_app, default_ui_dir

HOST = "127.0.0.1"


class _Api:
    """Методы для JS (window.pywebview.api.*): системные диалоги выбора папки/файла."""

    @staticmethod
    def _dlg(kind: str, **kwargs: Any) -> str | None:
        import webview

        enum = getattr(webview, "FileDialog", None)
        legacy = {"FOLDER": "FOLDER_DIALOG", "OPEN": "OPEN_DIALOG", "SAVE": "SAVE_DIALOG"}
        dialog = getattr(enum, kind) if enum is not None else getattr(webview, legacy[kind])
        result = webview.windows[0].create_file_dialog(dialog, **kwargs)
        if not result:
            return None
        return str(result if isinstance(result, str) else result[0])

    def pick_folder(self, title: str = "") -> str | None:
        return self._dlg("FOLDER")

    def pick_open(self, title: str = "") -> str | None:
        return self._dlg("OPEN", file_types=("Проект RoboCAD (*.rcad)", "Все файлы (*.*)"))

    def pick_stl(self, title: str = "") -> str | None:
        return self._dlg("OPEN", file_types=("Сетка STL (*.stl)", "Все файлы (*.*)"))

    def pick_step(self, title: str = "") -> str | None:
        return self._dlg("OPEN", file_types=("Модель STEP (*.step;*.stp)", "Все файлы (*.*)"))

    def pick_save(self, title: str = "") -> str | None:
        return self._dlg("SAVE", save_filename="project.rcad")


def run_gui(no_window: bool = False) -> None:
    if not (default_ui_dir() / "index.html").exists():
        raise SystemExit("UI is not built: run `cd ui && npm install && npm run build` first")

    webview: Any = None
    if not no_window:
        try:
            import webview  # type: ignore[import-not-found,unused-ignore]
        except ImportError:
            raise SystemExit(
                'pywebview is not installed: run `pip install "pywebview>=5"`.\n'
                "Or start with `robocad gui --no-window` and open the printed URL in a browser."
            ) from None

    token = os.environ.get("ROBOCAD_TOKEN") or secrets.token_urlsafe(24)
    port = int(os.environ.get("ROBOCAD_PORT") or find_free_port(HOST))

    server = CoreServer(create_app(token=token), HOST, port)
    life = Lifecycle(server)
    try:
        server.start()
    except (RuntimeError, TimeoutError) as exc:
        raise SystemExit(f"core failed to start: {exc}") from None

    url = f"{server.url}/?token={token}"
    print(f"RoboCAD core ready: {url}", flush=True)

    keep_alive = install_stop_handlers(life.request_stop)  # noqa: F841 - keep referenced
    try:
        if webview is None:
            life.wait()  # headless: wakes every 0.5 s, so Ctrl+C is delivered
        else:
            window = webview.create_window(
                "RoboCAD", url, width=1500, height=900, min_size=(960, 600), js_api=_Api()
            )
            life.add_closer(window.destroy)
            window.events.closed += life.request_stop
            start_kwargs: dict[str, Any] = {"private_mode": False}
            if sys.platform == "win32":
                start_kwargs["gui"] = "edgechromium"  # WebView2, never the old IE engine
            webview.start(**start_kwargs)  # returns after the window is closed
    finally:
        life.shutdown()
