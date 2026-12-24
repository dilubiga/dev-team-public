"""The bench's budget and hidden grader, without calling Claude."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import model_swap_bench as bench


def test_budget_never_starts_a_run_it_cannot_pay() -> None:
    budget = bench.Budget(1.0)
    assert budget.reserve(0.4) and budget.reserve(0.4)
    budget.settle(0.4, 0.3)
    budget.settle(0.4, 0.4)
    assert budget.reserve(0.3) and not (budget.settle(0.3, 0.3) or budget.reserve(0.4))


GOOD_PRICE = '''

def _cdf(x: float) -> float:
    return 0.5 * CDF


def price(spec: OptionSpec) -> float:
    root = spec.vol * math.sqrt(spec.maturity)
    d1 = (math.log(spec.spot / spec.strike) + (spec.rate - spec.dividend + spec.vol**2 / 2) * spec.maturity) / root
    s = spec.spot * math.exp(-spec.dividend * spec.maturity)
    k = spec.strike * math.exp(-spec.rate * spec.maturity)
    w = 1 if spec.kind == "call" else -1
    return w * (s * _cdf(w * d1) - k * _cdf(w * (d1 - root)))
'''


@pytest.mark.parametrize(("cdf", "passed"), [("math.erfc(-x / math.sqrt(2))", 12), ("(1 + math.erf(x / math.sqrt(2)))", 9)])
def test_grader_separates_a_stable_formula_from_a_naive_one(tmp_path: Path, cdf: str, passed: int) -> None:
    candidate = tmp_path / "pricing.py"
    candidate.write_text(bench.STUB + GOOD_PRICE.replace("CDF", cdf), encoding="utf-8")
    graded = bench.grade("price", candidate)
    assert (graded["passed"], graded["total"]) == (passed, 12)


def test_untouched_stub_fails_every_task(tmp_path: Path) -> None:
    for task, (stub, _) in bench.TASKS.items():
        (tmp_path / "pricing.py").write_text(stub, encoding="utf-8")
        assert bench.grade(task, tmp_path / "pricing.py")["passed"] == 0
