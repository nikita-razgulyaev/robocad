"""Phase 1 acceptance: every tests/spec/*.json scenario passes."""

from pathlib import Path

import pytest

from tests.spec_runner import SPEC_DIR, run_scenario

SCENARIOS = sorted(SPEC_DIR.glob("*.json"))


@pytest.mark.parametrize("path", SCENARIOS, ids=lambda p: p.stem)
def test_scenario(path: Path, tmp_path: Path) -> None:
    problems = run_scenario(path, tmp_path)
    assert not problems, "\n".join(problems)
