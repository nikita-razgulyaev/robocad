"""JSON-RPC 2.0 dispatcher. Transport-agnostic: stdio, WebSocket and tests all call `handle`."""

from __future__ import annotations

from typing import Any

import robocad.commands  # noqa: F401  (registers commands)
from robocad.commands.base import MethodNotFoundError, execute
from robocad.errors import RoboCadError
from robocad.session.session import Session

APP_ERROR = -32000


def _error(
    request_id: Any, code: int, message: str, data: dict[str, Any] | None = None
) -> dict[str, Any]:
    error: dict[str, Any] = {"code": code, "message": message}
    if data is not None:
        error["data"] = data
    return {"jsonrpc": "2.0", "id": request_id, "error": error}


def handle(session: Session, request: Any) -> dict[str, Any]:
    """Handle one JSON-RPC request object and return the response object (frames dropped)."""
    return handle_ex(session, request)[0]


def handle_ex(session: Session, request: Any) -> tuple[dict[str, Any], bytes | None]:
    """Like `handle`, but also returns the binary side-channel frame (scene.mesh) if any."""
    if not isinstance(request, dict) or request.get("jsonrpc") != "2.0" or "method" not in request:
        return _error(None, -32600, "Invalid Request"), None
    request_id = request.get("id")
    params = request.get("params") or {}
    if not isinstance(params, dict):
        return _error(request_id, -32602, "params must be an object"), None
    meta = params.pop("_meta", None)
    try:
        outcome = execute(
            session, str(request["method"]), params, meta if isinstance(meta, dict) else None
        )
    except MethodNotFoundError:
        missing = _error(
            request_id,
            -32601,
            f"Method not found: {request['method']}",
            {"hint": "api.describe lists methods"},
        )
        return missing, None
    except RoboCadError as exc:
        response = _error(request_id, APP_ERROR, _MESSAGES.get(exc.code, exc.code), exc.to_data())
        response["error"]["_hdr"] = session.header()
        return response, None
    except Exception as exc:  # noqa: BLE001 - never crash the server; surface as data
        detail = {
            "code": "E_RECOMPUTE_FAILED",
            "detail": f"{type(exc).__name__}: {exc}",
            "retry_ok": False,
        }
        return _error(request_id, -32603, "Internal error", detail), None
    result: dict[str, Any] = {"text": outcome.text, "_hdr": outcome.header}
    if outcome.data is not None:
        result["data"] = outcome.data
    return {"jsonrpc": "2.0", "id": request_id, "result": result}, outcome.binary


_MESSAGES = {
    "E_REF_AMBIGUOUS": "Reference is ambiguous",
    "E_REF_UNRESOLVED": "Reference did not resolve",
    "E_INVALID_PARAM": "Invalid parameter",
    "E_UNKNOWN_ID": "Unknown id",
    "E_LOCKED": "Element is locked",
    "E_STOPPED": "Stopped by the owner",
    "E_STALE": "Model changed",
    "E_NOT_SUPPORTED": "Not supported yet",
}
