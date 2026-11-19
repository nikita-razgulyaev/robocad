"""param.* commands."""

from __future__ import annotations

from robocad.commands.base import DEFAULT_LIMIT, CommandResult, Params, command
from robocad.commands.common import Expr, require_name
from robocad.errors import RoboCadError
from robocad.model.expressions import UNIT_FACTORS
from robocad.model.params import evaluate_params, format_number
from robocad.session.session import Session


class ParamCreate(Params):
    name: str
    expr: Expr
    unit: str | None = None
    comment: str = ""


class ParamSet(Params):
    name: str
    expr: Expr


class ParamList(Params):
    limit: int = DEFAULT_LIMIT


class ParamDelete(Params):
    name: str


def _shown(session: Session, name: str) -> str:
    return format_number(evaluate_params(session.model.params)[name])


@command("param.create", ParamCreate, summary="Create a named parameter (expression with units)")
def param_create(session: Session, p: ParamCreate, actor: str) -> CommandResult:
    require_name(p.name, "parameter")
    if p.name in UNIT_FACTORS:
        raise RoboCadError(
            "E_INVALID_PARAM", f"{p.name!r} is a unit name and cannot be a parameter"
        )
    if session.model.find_param(p.name):
        raise RoboCadError("E_INVALID_PARAM", f"parameter {p.name!r} exists", hint="use param.set")
    session.model.params.append(
        {
            "name": p.name,
            "expr": str(p.expr),
            "unit": p.unit or "",
            "comment": p.comment,
            "locked": False,
        }
    )
    value = _shown(session, p.name)
    line = f"+param {p.name}={p.expr}"
    return CommandResult(f"{line} (= {value})", {"name": p.name, "value": float(value)}, [line])


@command(
    "param.set", ParamSet, summary="Change a parameter expression; dependent features recompute"
)
def param_set(session: Session, p: ParamSet, actor: str) -> CommandResult:
    param = session.model.require_param(p.name)
    session.ensure_unlocked(actor, p.name)
    old = param["expr"]
    param["expr"] = str(p.expr)
    value = _shown(session, p.name)
    line = f"~param {p.name} {old}->{p.expr}"
    return CommandResult(f"{line} (= {value})", {"name": p.name, "value": float(value)}, [line])


@command("param.list", ParamList, kind="read", summary="List parameters with values")
def param_list(session: Session, p: ParamList, actor: str) -> CommandResult:
    values = session.result.values
    rows = [
        f"{x['name']}={format_number(values[x['name']])}  [{x['expr']}]"
        if x["name"] in values
        else f"{x['name']}  [{x['expr']}]"
        for x in session.model.params
    ]
    text = "\n".join(rows[: p.limit]) or "no parameters"
    if len(rows) > p.limit:
        text += f"\n... +{len(rows) - p.limit} more"
    return CommandResult(
        text, {"params": [{"name": x["name"], "expr": x["expr"]} for x in session.model.params]}
    )


@command("param.delete", ParamDelete, summary="Delete an unused parameter")
def param_delete(session: Session, p: ParamDelete, actor: str) -> CommandResult:
    param = session.model.require_param(p.name)
    session.ensure_unlocked(actor, p.name)
    session.model.params.remove(param)
    line = f"-param {p.name}"
    return CommandResult(line, None, [line])
