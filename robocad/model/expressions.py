"""Safe expression evaluator with units. No eval, no Python AST: a small hand-written parser.

Grammar: expr := term (('+'|'-') term)* ; term := power (('*'|'/') power)* ;
power := unary ('^' power)? ; unary := ('-'|'+') unary | atom ;
atom := number [unit] | name | func '(' args ')' | '(' expr ')'.
Values are floats in mm / deg (unit-less numbers pass through). Units convert at the literal.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Mapping

from robocad.errors import RoboCadError

UNIT_FACTORS: dict[str, float] = {
    "mm": 1.0,
    "cm": 10.0,
    "m": 1000.0,
    "in": 25.4,
    "deg": 1.0,
    "rad": 180.0 / math.pi,
}

FUNCTIONS: dict[str, Callable[..., float]] = {
    "min": min,
    "max": max,
    "sqrt": math.sqrt,
    "sin": lambda x: math.sin(math.radians(x)),
    "cos": lambda x: math.cos(math.radians(x)),
    "tan": lambda x: math.tan(math.radians(x)),
    "atan2": lambda y, x: math.degrees(math.atan2(y, x)),
    "round": round,
}

_TOKEN_RE = re.compile(
    r"\s*(?:(?P<num>\d+\.?\d*(?:[eE][+-]?\d+)?|\.\d+)"
    r"|(?P<name>[A-Za-z_][A-Za-z_0-9]*)"
    r"|(?P<op>[-+*/^(),]))"
)


def _tokenize(text: str) -> list[tuple[str, str]]:
    tokens: list[tuple[str, str]] = []
    pos = 0
    text = text.rstrip()
    while pos < len(text):
        match = _TOKEN_RE.match(text, pos)
        if not match:
            raise RoboCadError("E_INVALID_PARAM", f"bad character in expression: {text[pos:]!r}")
        kind = match.lastgroup or ""
        tokens.append((kind, match.group(kind)))
        pos = match.end()
    return tokens


class _Parser:
    def __init__(self, text: str, names: Mapping[str, float]) -> None:
        self.text = text
        self.tokens = _tokenize(text)
        self.index = 0
        self.names = names
        self.used: set[str] = set()

    def _peek(self) -> tuple[str, str] | None:
        return self.tokens[self.index] if self.index < len(self.tokens) else None

    def _take(self) -> tuple[str, str]:
        token = self._peek()
        if token is None:
            raise RoboCadError("E_INVALID_PARAM", f"unexpected end of expression: {self.text!r}")
        self.index += 1
        return token

    def _accept(self, op: str) -> bool:
        token = self._peek()
        if token and token[0] == "op" and token[1] == op:
            self.index += 1
            return True
        return False

    def parse(self) -> float:
        if not self.tokens:
            raise RoboCadError("E_INVALID_PARAM", "empty expression")
        value = self._expr()
        leftover = self._peek()
        if leftover is not None:
            raise RoboCadError(
                "E_INVALID_PARAM", f"unexpected token {leftover[1]!r} in {self.text!r}"
            )
        return value

    def _expr(self) -> float:
        value = self._term()
        while True:
            if self._accept("+"):
                value += self._term()
            elif self._accept("-"):
                value -= self._term()
            else:
                return value

    def _term(self) -> float:
        value = self._power()
        while True:
            if self._accept("*"):
                value *= self._power()
            elif self._accept("/"):
                divisor = self._power()
                if divisor == 0:
                    raise RoboCadError("E_INVALID_PARAM", f"division by zero in {self.text!r}")
                value /= divisor
            else:
                return value

    def _power(self) -> float:
        base = self._unary()
        if self._accept("^"):
            return float(base ** self._power())
        return base

    def _unary(self) -> float:
        if self._accept("-"):
            return -self._unary()
        if self._accept("+"):
            return self._unary()
        return self._atom()

    def _atom(self) -> float:
        kind, text = self._take()
        if kind == "num":
            value = float(text)
            nxt = self._peek()
            if nxt and nxt[0] == "name" and nxt[1] in UNIT_FACTORS:
                self.index += 1
                value *= UNIT_FACTORS[nxt[1]]
            return value
        if kind == "name":
            if self._accept("("):
                return self._call(text)
            if text not in self.names:
                raise RoboCadError(
                    "E_INVALID_PARAM",
                    f"unknown parameter {text!r}",
                    hint="create it with param.create or check the spelling",
                )
            self.used.add(text)
            return self.names[text]
        if kind == "op" and text == "(":
            value = self._expr()
            if not self._accept(")"):
                raise RoboCadError("E_INVALID_PARAM", f"missing ')' in {self.text!r}")
            return value
        raise RoboCadError("E_INVALID_PARAM", f"unexpected token {text!r} in {self.text!r}")

    def _call(self, func: str) -> float:
        if func not in FUNCTIONS:
            raise RoboCadError("E_INVALID_PARAM", f"unknown function {func!r}")
        args: list[float] = []
        if not self._accept(")"):
            args.append(self._expr())
            while self._accept(","):
                args.append(self._expr())
            if not self._accept(")"):
                raise RoboCadError("E_INVALID_PARAM", f"missing ')' in {self.text!r}")
        try:
            return float(FUNCTIONS[func](*args))
        except (TypeError, ValueError) as exc:
            raise RoboCadError("E_INVALID_PARAM", f"bad call {func}(...): {exc}") from exc


def evaluate(expr: str | int | float, names: Mapping[str, float] | None = None) -> float:
    """Evaluate an expression to a float (mm / deg)."""
    if isinstance(expr, bool):
        raise RoboCadError("E_INVALID_PARAM", "boolean is not a number")
    if isinstance(expr, int | float):
        return float(expr)
    return _Parser(expr, names or {}).parse()


class _NameCollector(dict[str, float]):
    """Resolves every name to 0.0 and records which names were read."""

    def __init__(self) -> None:
        super().__init__()
        self.used: set[str] = set()

    def __contains__(self, key: object) -> bool:
        return True

    def __getitem__(self, key: str) -> float:
        self.used.add(key)
        return 1.0


def referenced_names(expr: str | int | float) -> set[str]:
    """Names a parameter expression reads (used for dependency order and cycle detection)."""
    if isinstance(expr, int | float):
        return set()
    collector = _NameCollector()
    # Evaluate with every name = 1.0. Non-expression strings (refs, labels) simply yield no names.
    try:
        _Parser(expr, collector).parse()
    except RoboCadError:
        pass
    return set(collector.used)
