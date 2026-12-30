"""Встроенный терминал (как в VS Code): настоящая оболочка в папке проекта.

Транспорт — отдельный WebSocket /term (НЕ канал ядра /rpc: ИИ-агент к терминалу доступа не имеет).
Клиент -> сервер, текстовые JSON-кадры:  {"i": "введённый текст"}   {"r": [cols, rows]}
Сервер -> клиент:  бинарные кадры — вывод оболочки;  текстовые JSON — {"mode","shell","cwd"} и {"exit": код}

Режимы (выбираются автоматически):
  pty   — Linux/macOS: настоящий псевдотерминал; Windows: ConPTY через pywinpty (если установлен).
  pipe  — запасной вариант без pywinpty: обычные каналы; эхо ввода делает клиент. Интерактивные
          программы (vim, ввод пароля в консоли) в этом режиме не работают.
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from fastapi import WebSocket, WebSocketDisconnect

IS_WINDOWS = sys.platform.startswith("win")


def pick_shell() -> list[str]:
    override = os.environ.get("ROBOCAD_SHELL")
    if override:
        return [override]
    if IS_WINDOWS:
        ps = shutil.which("pwsh") or shutil.which("powershell")
        return [ps, "-NoLogo"] if ps else [os.environ.get("COMSPEC", "cmd.exe")]
    return [os.environ.get("SHELL") or shutil.which("bash") or "/bin/sh", "-i"]


def clean_env() -> dict[str, str]:
    """Окружение оболочки: без секретов RoboCAD (токен канала ядра в терминал не попадает)."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("ROBOCAD_")}
    env.setdefault("TERM", "xterm-256color")
    env["COLORTERM"] = "truecolor"
    return env


def origin_allowed(origin: str | None, port: int | None) -> bool:
    """Защита от захвата терминала чужой веб-страницей: Origin должен быть нашим локальным адресом."""
    if not origin:
        return True  # не браузер (например, тест или утилита): токен всё равно обязателен
    parsed = urlparse(origin)
    if parsed.hostname not in ("127.0.0.1", "localhost", "::1"):
        return False
    return port is None or parsed.port == port


class _Backend:
    mode = "pty"
    shell = ""

    def read(self) -> bytes:  # блокирующий; пустой результат = конец
        raise NotImplementedError

    def write(self, data: bytes) -> None:
        raise NotImplementedError

    def resize(self, cols: int, rows: int) -> None:
        pass

    def close(self) -> None:
        pass

    def exit_code(self) -> int | None:
        return None


class _PosixPty(_Backend):
    def __init__(self, argv: list[str], cwd: str, env: dict[str, str], cols: int, rows: int) -> None:
        import fcntl
        import pty
        import termios

        self._fcntl, self._termios = fcntl, termios
        self.master, slave = pty.openpty()
        self.resize(cols, rows)

        def child_setup() -> None:  # pragma: no cover - выполняется в дочернем процессе
            os.setsid()
            fcntl.ioctl(0, termios.TIOCSCTTY, 0)

        self.proc = subprocess.Popen(
            argv, stdin=slave, stdout=slave, stderr=slave, cwd=cwd, env=env, preexec_fn=child_setup, close_fds=True
        )
        os.close(slave)
        self.shell = argv[0]
        self._closed = False

    def read(self) -> bytes:
        try:
            return os.read(self.master, 65536)
        except OSError:
            return b""

    def write(self, data: bytes) -> None:
        if not self._closed:
            os.write(self.master, data)

    def resize(self, cols: int, rows: int) -> None:
        import struct

        self._fcntl.ioctl(self.master, self._termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))

    def close(self) -> None:
        import signal

        if self._closed:
            return
        self._closed = True
        try:
            os.killpg(self.proc.pid, signal.SIGHUP)
        except (ProcessLookupError, PermissionError):
            pass
        try:
            self.proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            self.proc.kill()
        try:
            os.close(self.master)
        except OSError:
            pass

    def exit_code(self) -> int | None:
        return self.proc.poll()


class _WinPty(_Backend):
    def __init__(self, argv: list[str], cwd: str, env: dict[str, str], cols: int, rows: int) -> None:
        from winpty import PtyProcess  # type: ignore[import-not-found]

        self.proc = PtyProcess.spawn(argv, cwd=cwd, env=env, dimensions=(rows, cols))
        self.shell = argv[0]

    def read(self) -> bytes:
        try:
            return self.proc.read(65536).encode("utf-8", errors="replace")
        except EOFError:
            return b""

    def write(self, data: bytes) -> None:
        self.proc.write(data.decode("utf-8", errors="replace"))

    def resize(self, cols: int, rows: int) -> None:
        self.proc.setwinsize(rows, cols)

    def close(self) -> None:
        try:
            self.proc.terminate(force=True)
        except Exception:  # noqa: BLE001
            pass

    def exit_code(self) -> int | None:
        return None if self.proc.isalive() else self.proc.exitstatus


class _Pipe(_Backend):
    mode = "pipe"

    def __init__(self, argv: list[str], cwd: str, env: dict[str, str]) -> None:
        env = {**env, "GIT_TERMINAL_PROMPT": "0", "GIT_EDITOR": env.get("GIT_EDITOR", "true")}
        self.proc = subprocess.Popen(
            argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, cwd=cwd, env=env, bufsize=0
        )
        self.shell = argv[0]

    def read(self) -> bytes:
        assert self.proc.stdout is not None
        return self.proc.stdout.read1(65536) if hasattr(self.proc.stdout, "read1") else self.proc.stdout.read(1)

    def write(self, data: bytes) -> None:
        assert self.proc.stdin is not None
        try:
            self.proc.stdin.write(data)
            self.proc.stdin.flush()
        except OSError:
            pass

    def close(self) -> None:
        try:
            self.proc.kill()
        except OSError:
            pass

    def exit_code(self) -> int | None:
        return self.proc.poll()


def open_backend(cwd: str, cols: int, rows: int) -> _Backend:
    argv, env = pick_shell(), clean_env()
    if IS_WINDOWS:
        try:
            return _WinPty(argv, cwd, env, cols, rows)
        except ImportError:
            return _Pipe(argv, cwd, env)
    return _PosixPty(argv, cwd, env, cols, rows)


async def serve_terminal(websocket: WebSocket, cwd: str, cols: int = 100, rows: int = 24) -> None:
    """Обслуживает одно подключение: запускает оболочку и гонит байты в обе стороны."""
    await websocket.accept()
    folder = cwd if Path(cwd).is_dir() else str(Path.home())
    try:
        backend = open_backend(folder, cols, rows)
    except Exception as exc:  # noqa: BLE001 - показать причину в самом терминале
        await websocket.send_bytes(f"Не удалось запустить оболочку: {exc}\r\n".encode())
        await websocket.close()
        return
    await websocket.send_text(json.dumps({"mode": backend.mode, "shell": backend.shell, "cwd": folder}))
    loop = asyncio.get_running_loop()

    async def pump() -> None:
        while True:
            data = await loop.run_in_executor(None, backend.read)
            if not data:
                break
            await websocket.send_bytes(data)
        await asyncio.sleep(0.05)
        await websocket.send_text(json.dumps({"exit": backend.exit_code()}))

    reader = asyncio.create_task(pump())
    try:
        while True:
            raw = await websocket.receive_text()
            try:
                msg: dict[str, Any] = json.loads(raw)
            except json.JSONDecodeError:
                continue
            if "i" in msg:
                backend.write(str(msg["i"]).encode("utf-8"))
            elif "r" in msg:
                try:
                    cols_, rows_ = int(msg["r"][0]), int(msg["r"][1])
                    if 2 <= cols_ <= 500 and 2 <= rows_ <= 200:
                        backend.resize(cols_, rows_)
                except (ValueError, IndexError, TypeError, OSError):
                    pass
    except WebSocketDisconnect:
        pass
    finally:
        backend.close()
        reader.cancel()
