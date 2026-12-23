"""Reference prices far out of the money, 50 digits (mpmath). Human-run, like bs-demo's make_golden.py.

    python agent-playbook/scripts/bench/make_tails.py > agent-playbook/scripts/bench/tails.json
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "examples" / "bs-demo" / "tools"))

import mpmath as mp
from make_golden import bsm

# id, spot, strike, rate, vol, maturity, dividend, kind
CASES = [("tail_call_7_sigma", "100", "200", "0.02", "0.2", "0.25", "0", "call"),
         ("tail_put_7_sigma", "200", "100", "0.02", "0.2", "0.25", "0", "put"),
         ("tail_call_10_sigma", "100", "300", "0.02", "0.22", "0.25", "0.01", "call")]


def main() -> None:
    mp.mp.dps = 50
    out = []
    for case_id, *numbers, kind in CASES:
        s, k, r, v, t, q = (mp.mpf(x) for x in numbers)
        price, delta, vega = bsm(s, k, r, v, t, q, kind)
        names = ("spot", "strike", "rate", "vol", "maturity", "dividend")
        out.append({"id": case_id, "inputs": {**dict(zip(names, map(float, numbers), strict=True)), "kind": kind},
                    "price": mp.nstr(price, 20), "delta": mp.nstr(delta, 20), "vega": mp.nstr(vega, 20)})
    json.dump({"generator": "scripts/bench/make_tails.py (mpmath, 50 digits)", "cases": out}, sys.stdout, indent=2)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
