"""The /execute trial must fit its budget: a role whose ceiling does not fit is never started."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(SCRIPTS), str(SCRIPTS / "demos")]

import execute_trial as trial
from run_headless import ROLE_LIMITS, role_budgets


def test_the_ceilings_are_what_the_launcher_reads(tmp_path: Path) -> None:
    guide = tmp_path / "CLAUDE.md"
    guide.write_text("max_parallel: 1\nexecute_budget_usd: 3.75\ntracker: file\n", encoding="utf-8")
    trial.set_ceilings(guide)
    trial.set_ceilings(guide)  # refresh runs it again
    assert guide.read_text(encoding="utf-8").count("role_budget_usd:") == 1
    assert role_budgets(tmp_path) == trial.CAPS_USD and set(trial.CAPS_USD) == set(ROLE_LIMITS)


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
