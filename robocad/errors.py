"""Structured errors. Errors are data: code, detail, candidates, hint, retry_ok."""

from __future__ import annotations

from typing import Any

ERROR_CODES = (
    "E_INVALID_PARAM",
    "E_UNKNOWN_ID",
    "E_REF_UNRESOLVED",
    "E_REF_AMBIGUOUS",
    "E_SKETCH_OVER",
    "E_SKETCH_FAILED",
    "E_RECOMPUTE_FAILED",
    "E_PARAM_CYCLE",
    "E_LOCKED",
    "E_STOPPED",
    "E_STALE",
    "E_MECH_UNSOLVABLE",
    "E_LIMIT_EXCEEDED",
    "E_NOT_SUPPORTED",
)

MAX_CANDIDATES = 5


class RoboCadError(Exception):
    """Raised by any layer; the server turns it into a JSON-RPC error."""

    def __init__(
        self,
        code: str,
        detail: str,
        *,
        candidates: list[dict[str, str]] | None = None,
        hint: str | None = None,
        retry_ok: bool = True,
    ) -> None:
        if code not in ERROR_CODES:
            raise ValueError(f"unknown error code {code}")
        super().__init__(f"{code}: {detail}")
        self.code = code
        self.detail = detail
        self.candidates = (candidates or [])[:MAX_CANDIDATES]
        self.hint = hint
        self.retry_ok = retry_ok

    def to_data(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "code": self.code,
            "detail": self.detail,
            "retry_ok": self.retry_ok,
        }
        if self.candidates:
            data["candidates"] = self.candidates
        if self.hint:
            data["hint"] = self.hint
        return data
