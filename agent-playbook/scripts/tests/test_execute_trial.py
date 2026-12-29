"""The /execute trial must fit its budget: a role whose ceiling does not fit is never started."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(SCRIPTS), str(SCRIPTS / "demos")]

import execute_trial as trial


def test_lower_caps_changes_every_role_and_only_the_dollars() -> None:
    before = (SCRIPTS / "run_headless.py").read_text(encoding="utf-8")
    after = trial.lower_caps(before)
    for role, usd in trial.CAPS_USD.items():
        assert f'"{role}": RoleLimits(' in after
        assert f", {usd})," in after
    changed = [b for b, a in zip(before.splitlines(), after.splitlines(), strict=True) if a != b]
    assert changed and all("RoleLimits(" in line for line in changed)


def test_an_unknown_role_is_refused() -> None:
    with pytest.raises(ValueError, match="new-role"):
        trial.lower_caps('    "new-role": RoleLimits(40, 5.0),\n')


def test_one_pass_of_the_pipeline_fits_the_budget_without_rework() -> None:
    caps = trial.CAPS_USD
    last_run_needs = max(caps[r] for r in ("product-manager", "technical-writer"))
    assert max(caps.values()) + last_run_needs <= trial.ROLES_BUDGET_USD
    assert trial.ROLES_BUDGET_USD + trial.SESSION_RESERVE_USD == pytest.approx(5.0, abs=1e-9)


def test_an_existing_folder_is_never_touched(tmp_path: Path) -> None:
    (tmp_path / "mine.txt").write_text("keep", encoding="utf-8")
    assert trial.main(["prepare", "--folder", str(tmp_path)]) == 1
    assert [p.name for p in tmp_path.iterdir()] == ["mine.txt"]


def test_a_python_without_venv_is_refused_before_anything_is_created(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(trial.importlib.util, "find_spec", lambda _: None)
    assert trial.main(["prepare", "--folder", str(tmp_path / "trial")]) == 1
    assert not (tmp_path / "trial").exists()
