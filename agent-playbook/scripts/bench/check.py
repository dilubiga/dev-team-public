"""Hidden grader: run a candidate pricing.py on the golden set. Prints {"passed", "total", "failures"}.

    python -I check.py <task> <candidate.py> <golden.json> [more.json ...]
"""

from __future__ import annotations

import importlib.util
import json
import math
import sys
from pathlib import Path

# Relative for prices and Greeks: a tail price of 1e-12 needs the same quality as one of 10.
PRICE_REL_TOL = 1e-8
GREEK_REL_TOL = 1e-8
IMPLIED_VOL_ABS_TOL = 1e-6


def main() -> None:
    task, candidate, *golden = sys.argv[1:]
    spec = importlib.util.spec_from_file_location("candidate", candidate)
    module = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
    sys.modules["candidate"] = module
    failures: list[str] = []
    total = 0

    def check(name: str, func, expected: float, rel: float, abs_tol: float) -> None:
        nonlocal total
        total += 1
        try:
            actual = float(func())
        except Exception as exc:  # noqa: BLE001 (any crash of the candidate is a failed case)
            failures.append(f"{name}: {type(exc).__name__}: {exc}"[:160])
            return
        if not math.isclose(actual, expected, rel_tol=rel, abs_tol=abs_tol):
            failures.append(f"{name}: got {actual!r}, expected {expected!r}")

    try:
        spec.loader.exec_module(module)  # type: ignore[union-attr]
    except Exception as exc:  # noqa: BLE001
        print(json.dumps({"passed": 0, "total": 1, "failures": [f"import: {type(exc).__name__}: {exc}"[:160]]}))
        return
    for file in golden:
        for case in json.loads(Path(file).read_text(encoding="utf-8"))["cases"]:
            option = module.OptionSpec(**case["inputs"])
            if task == "price":
                check(case["id"], lambda: module.price(option), float(case["price"]), PRICE_REL_TOL, 0.0)  # noqa: B023
            elif task == "greeks":
                for greek in ("delta", "vega"):
                    check(f"{case['id']}.{greek}", lambda: getattr(module, greek)(option),  # noqa: B023
                          float(case[greek]), GREEK_REL_TOL, 0.0)
            else:
                target = float(case["price"])
                option = module.OptionSpec(**{**case["inputs"], "vol": 0.5})  # never hand over the answer
                check(case["id"], lambda: module.implied_vol(target, option),  # noqa: B023
                      case["inputs"]["vol"], 0.0, IMPLIED_VOL_ABS_TOL)
    print(json.dumps({"passed": total - len(failures), "total": total, "failures": failures}))


if __name__ == "__main__":
    main()
