import pytest

from robocad.kernel.sketch_solver import CircleSpec, RectSpec, SketchSolver


def test_rect_with_fixed_origin_is_fully_constrained() -> None:
    result = SketchSolver().solve([RectSpec("R1", (0, 0), 40, 30, True)])
    assert (result.state, result.dof) == ("fully-constrained", 0)
    assert result.rects["R1"][2] == pytest.approx((40, 30))


def test_rect_without_fixed_origin_reports_two_dof() -> None:
    result = SketchSolver().solve([RectSpec("R1", (0, 0), 40, 30, False)])
    assert (result.state, result.dof) == ("under-constrained", 2)


def test_circle_dof_and_radius() -> None:
    fixed = SketchSolver().solve([CircleSpec("C1", (20, 15), 3.2, True)])
    free = SketchSolver().solve([CircleSpec("C1", (20, 15), 3.2, False)])
    assert fixed.dof == 0 and fixed.circles["C1"][1] == pytest.approx(1.6)
    assert free.dof == 2
