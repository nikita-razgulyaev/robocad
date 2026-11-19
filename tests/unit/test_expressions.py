import math

import pytest

from robocad.errors import RoboCadError
from robocad.model.expressions import evaluate, referenced_names
from robocad.model.params import evaluate_params


def test_units_and_arithmetic() -> None:
    assert evaluate("40 mm") == 40
    assert evaluate("2 cm + 5") == 25
    assert evaluate("1 in") == pytest.approx(25.4)
    assert evaluate("2^3^2") == 512
    assert evaluate("-(3 + 4) * 2") == -14
    assert evaluate("sqrt(16) + max(1, 7)") == 11
    assert evaluate("sin(30)") == pytest.approx(0.5)
    assert evaluate("pi_like", {"pi_like": math.pi}) == pytest.approx(math.pi)


def test_param_names_and_dependency_order() -> None:
    params = [
        {"name": "b", "expr": "a*2"},
        {"name": "a", "expr": "5 mm"},
        {"name": "c", "expr": "b + a"},
    ]
    assert evaluate_params(params) == {"a": 5, "b": 10, "c": 15}


def test_cycle_is_reported() -> None:
    with pytest.raises(RoboCadError) as err:
        evaluate_params([{"name": "a", "expr": "b"}, {"name": "b", "expr": "a"}])
    assert err.value.code == "E_PARAM_CYCLE"


@pytest.mark.parametrize("text", ["1 +", "foo(1)", "1 / 0", "2 $ 3", "", "(1"])
def test_bad_expressions_are_structured_errors(text: str) -> None:
    with pytest.raises(RoboCadError) as err:
        evaluate(text)
    assert err.value.code == "E_INVALID_PARAM"


def test_unknown_param_has_hint() -> None:
    with pytest.raises(RoboCadError) as err:
        evaluate("missing + 1")
    assert err.value.hint


def test_referenced_names_ignores_non_expressions() -> None:
    assert referenced_names("plate_w/2 + wall") == {"plate_w", "wall"}
    assert referenced_names("Plate.face(top)") == set()
