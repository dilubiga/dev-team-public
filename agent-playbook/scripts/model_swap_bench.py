"""Model-swap bench: same tasks, same hidden golden set, several models; cost per solved task.

Each run gets an empty folder with one stub (``pricing.py``) and a spec. The
model can read and edit files, not execute anything. A hidden grader
(``bench/check.py``) then compares its code with 50-digit references: the
bs-demo golden set plus far out-of-the-money cases (``bench/tails.json``),
where ``1 - cdf`` style formulas lose all their digits.

A task is solved when every case is within tolerance:
    price, delta, vega   relative 1e-8
    implied_vol          absolute 1e-6

Spending is bounded twice: ``--max-budget-usd`` on each call, and a total that
counts the cap of every run in flight before starting another one.

    python agent-playbook/scripts/model_swap_bench.py --models haiku sonnet opus --repeat 3 \\
        --budget-per-run 0.40 --total-budget 4.50
"""

from __future__ import annotations

import argparse
import json
import logging
import statistics
import subprocess
import sys
import tempfile
import threading
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from run_headless import RunConfig, RunRecord, run

LOG = logging.getLogger("model_swap_bench")
HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
GOLDEN = REPO / "examples" / "bs-demo" / "tests" / "golden" / "bs_reference.json"
TAILS = HERE / "bench" / "tails.json"

STUB = '''"""Black-Scholes-Merton pricing for European options (standard library only)."""

from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class OptionSpec:
    """European option. Rates are continuously compounded, maturity is in years."""

    spot: float
    strike: float
    rate: float
    vol: float
    maturity: float
    kind: str = "call"  # "call" or "put"
    dividend: float = 0.0  # continuous yield
'''
PRICE_STUB = '''

def price(spec: OptionSpec) -> float:
    """Black-Scholes-Merton premium."""
    raise NotImplementedError
'''
GREEKS_STUB = '''

def delta(spec: OptionSpec) -> float:
    """dV/dS."""
    raise NotImplementedError


def vega(spec: OptionSpec) -> float:
    """dV/dsigma, per unit of volatility (not per 1%)."""
    raise NotImplementedError
'''
VOL_STUB = '''

def implied_vol(target_price: float, spec: OptionSpec) -> float:
    """Volatility in [1e-6, 5] that reproduces target_price. spec.vol is a placeholder: ignore it."""
    raise NotImplementedError
'''
SATURATED = ("Tous les modèles réussissent tout : **le banc sature**. Il montre que ces tâches ne justifient pas un modèle "
             "plus cher, et il détecterait une régression nette. Il ne dit pas quel modèle est le meilleur sur un travail "
             "plus dur, et trois répétitions ne révèlent pas un échec rare.")
COMMON = ("Edit pricing.py in the current folder: replace every NotImplementedError with a complete implementation. "
          "Standard library only. Keep the signatures and OptionSpec unchanged; you may add private helpers. "
          "You cannot run code, so check your work by reasoning. Create no other file. ")
TASKS = {
    "price": (STUB + PRICE_STUB, COMMON + "Hidden tests require a relative accuracy of 1e-8 on every price, "
              "including far out-of-the-money options worth less than 1e-10."),
    "greeks": (STUB + GREEKS_STUB, COMMON + "Hidden tests require a relative accuracy of 1e-8 on delta and vega, for "
               "calls and puts, including far out-of-the-money options whose delta is below 1e-10."),
    "implied_vol": (STUB + PRICE_STUB + VOL_STUB, COMMON + "Hidden tests call implied_vol with accurate prices and "
                    "require an absolute accuracy of 1e-6 on the volatility, including far out-of-the-money options "
                    "worth less than 1e-10. It must always converge."),
}


@dataclass(frozen=True)
class Result:
    """One graded run."""

    model: str
    task: str
    record: RunRecord
    passed: int
    total: int
    failures: tuple[str, ...]

    @property
    def solved(self) -> bool:
        return self.total > 0 and self.passed == self.total


class Budget:
    """Reserve each run's cap before it starts, then replace it by the real cost."""

    def __init__(self, total: float) -> None:
        self.total, self.spent, self.reserved = total, 0.0, 0.0
        self._condition = threading.Condition()

    def reserve(self, cap: float) -> bool:
        """Wait for room; False when the remaining money can't cover one more run."""
        with self._condition:
            while self.spent + self.reserved + cap > self.total + 1e-9:
                if self.reserved < 1e-9:
                    return False
                self._condition.wait()
            self.reserved += cap
            return True

    def settle(self, cap: float, cost: float) -> None:
        with self._condition:
            self.reserved -= cap
            self.spent += cost
            self._condition.notify_all()


def grade(task: str, candidate: Path) -> dict:
    """Run the hidden grader in its own process."""
    cmd = [sys.executable, "-I", str(HERE / "bench" / "check.py"), task, str(candidate), str(GOLDEN), str(TAILS)]
    try:
        proc = subprocess.run(cmd, capture_output=True,
                              encoding="utf-8", errors="replace", timeout=60, check=False, cwd=candidate.parent)
        return json.loads(proc.stdout.strip().splitlines()[-1])
    except (subprocess.TimeoutExpired, ValueError, IndexError) as exc:
        return {"passed": 0, "total": 1, "failures": [f"grader: {type(exc).__name__}"]}


def solve(model: str, task: str, cap: float, budget: Budget, log: Path | None) -> Result | None:
    """One model, one task, one fresh folder. None when the total budget is exhausted."""
    if not budget.reserve(cap):
        LOG.warning("skipped %s/%s: total budget reached", model, task)
        return None
    cost = cap  # if the run dies without a cost, count the worst case
    try:
        with tempfile.TemporaryDirectory(prefix="swap-bench-") as tmp:
            stub, prompt = TASKS[task]
            candidate = Path(tmp) / "pricing.py"
            candidate.write_text(stub, encoding="utf-8")
            cfg = RunConfig(model=model, max_turns=12, max_budget_usd=cap, permission_mode="acceptEdits",
                            label=f"swap-bench:{task}", timeout_s=600,
                            extra=("--tools", "Read,Edit,Write", "--setting-sources", ""))
            record, _ = run(prompt, cfg, Path(tmp), log)
            cost = record.cost_usd or cap
            graded = grade(task, candidate)
    finally:
        budget.settle(cap, cost)
    result = Result(model, task, record, graded["passed"], graded["total"], tuple(graded["failures"]))
    LOG.info("%-7s %-12s %s %d/%d  %.4f $  %s", model, task, "solved" if result.solved else "FAILED", result.passed,
             result.total, record.cost_usd, record.status)
    return result


def render(results: Sequence[Result], models: Sequence[str], args: argparse.Namespace, cli: str, spent: float) -> str:
    """Markdown report. Models are named as asked (aliases); exact IDs are in the headless log."""
    lines = ["# Banc « model swap »", "",
             (f"Généré par `agent-playbook/scripts/model_swap_bench.py` le {date.today().isoformat()}, {cli}. "
              f"{len(results)} runs, {args.repeat} par tâche et par modèle, coût total **{spent:.2f} $** "
              f"(plafonds : {args.budget_per_run:.2f} $ par run, {args.total_budget:.2f} $ au total)."), "",
             "| Modèle | Tâches réussies | Cas dans la tolérance | Coût total | Coût par tâche réussie | Durée médiane |",
             "|---|---|---|---|---|---|"]
    for model in models:
        mine = [r for r in results if r.model == model]
        if not mine:
            continue
        solved, cost = sum(r.solved for r in mine), sum(r.record.cost_usd for r in mine)
        lines.append(f"| {model} | {solved}/{len(mine)} | {sum(r.passed for r in mine)}/{sum(r.total for r in mine)} | "
                     f"{cost:.3f} $ | {f'{cost / solved:.3f} $' if solved else '–'} | "
                     f"{statistics.median(r.record.duration_s for r in mine):.0f} s |")
    lines += ["", "## Par tâche (réussies / lancées)", "", "| Modèle | " + " | ".join(TASKS) + " |",
              "|---" * (len(TASKS) + 1) + "|"]
    for model in models:
        cells = []
        for task in TASKS:
            mine = [r for r in results if (r.model, r.task) == (model, task)]
            cells.append(f"{sum(r.solved for r in mine)}/{len(mine)}")
        lines.append(f"| {model} | " + " | ".join(cells) + " |")
    lines += ["", "## Échecs", ""]
    bad = [r for r in results if not r.solved]
    lines += [f"- {r.model} / {r.task} ({r.record.status}, {r.passed}/{r.total}) : `{'; '.join(r.failures[:3])}`"
              for r in bad] or ["Aucun."]
    if results and not bad:
        lines += ["", "## Lecture", "", SATURATED]
    lines += ["", "## Tolérances", "", "| Grandeur | Tolérance | Pourquoi |", "|---|---|---|",
              "| Prix | relative 1e-8 | Une erreur absolue masquerait tout sur un prix de 1e-12. |",
              "| Delta, vega | relative 1e-8 | Idem pour un delta de queue. |",
              "| Volatilité implicite | absolue 1e-6 | 0,0001 point de vol, bien sous tout écart bid-ask. |", "",
              ("Références : 9 cas du golden set de `bs-demo` et 3 cas à 7 et 10 écarts-types environ "
               "(`scripts/bench/tails.json`), calculés avec 50 chiffres par mpmath. Le modèle ne voit pas les tests "
               "et ne peut rien exécuter.")]
    return "\n".join(lines) + "\n"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--models", nargs="+", default=["haiku", "sonnet", "opus"])
    parser.add_argument("--repeat", type=int, default=3)
    parser.add_argument("--budget-per-run", type=float, default=0.40)
    parser.add_argument("--total-budget", type=float, required=True, help="hard stop, in dollars")
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--log", type=Path, default=Path("logs") / "headless.jsonl")
    parser.add_argument("--out", type=Path, default=REPO / "docs" / "model-swap-bench.md")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    budget = Budget(args.total_budget)
    jobs = [(m, t) for _ in range(args.repeat) for m in args.models for t in TASKS]
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        done = pool.map(lambda job: solve(*job, args.budget_per_run, budget, args.log.resolve()), jobs)
        results = [r for r in done if r is not None]
    cli = subprocess.run(["claude", "--version"], capture_output=True,
                         encoding="utf-8", errors="replace", check=False).stdout.strip()
    args.out.write_text(render(results, args.models, args, cli, budget.spent), encoding="utf-8")
    LOG.info("%.4f $ spent, report: %s", budget.spent, args.out)
    return 0 if len(results) == len(jobs) else 1


if __name__ == "__main__":
    sys.exit(main())
