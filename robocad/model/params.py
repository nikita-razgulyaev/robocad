"""Parameter evaluation: dependency order, cycle detection, values in mm / deg."""

from __future__ import annotations

from typing import Any

from robocad.errors import RoboCadError
from robocad.model.expressions import evaluate, referenced_names


def evaluate_params(params: list[dict[str, Any]]) -> dict[str, float]:
    """Evaluate every parameter expression. Raises E_PARAM_CYCLE or E_INVALID_PARAM."""
    exprs = {p["name"]: p["expr"] for p in params}
    deps = {name: referenced_names(expr) & exprs.keys() for name, expr in exprs.items()}
    values: dict[str, float] = {}
    visiting: list[str] = []

    def visit(name: str) -> None:
        if name in values:
            return
        if name in visiting:
            cycle = visiting[visiting.index(name) :] + [name]
            raise RoboCadError(
                "E_PARAM_CYCLE",
                "parameters depend on each other: " + " -> ".join(cycle),
                hint="break the cycle by replacing one expression with a constant",
            )
        visiting.append(name)
        for dep in sorted(deps[name]):
            visit(dep)
        visiting.pop()
        try:
            values[name] = evaluate(exprs[name], values)
        except RoboCadError as exc:
            raise RoboCadError(
                exc.code, f"parameter {name!r}: {exc.detail}", hint=exc.hint
            ) from exc

    for name in exprs:
        visit(name)
    return values


def format_number(value: float) -> str:
    """Compact number for text output: up to 3 decimals, no trailing zeros."""
    text = f"{value:.3f}".rstrip("0").rstrip(".")
    return "0" if text in ("-0", "") else text
