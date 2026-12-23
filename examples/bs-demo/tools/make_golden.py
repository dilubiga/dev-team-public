"""Generate tests/golden/bs_reference.json — the demo project's oracle.

Independent of ``bs_demo``: closed-form Black-Scholes-Merton evaluated with
mpmath at 50 significant digits. Run only by a human when adding cases:

    python tools/make_golden.py > tests/golden/bs_reference.json

Agents must never run this to "fix" a failing test (see .claude/rules/tests.md).
"""

from __future__ import annotations

import json
import sys

import mpmath as mp

mp.mp.dps = 50

CASES = [
    # id, S, K, r, sigma, T, q, kind
    ("hull_15_6_call", 42, 40, "0.10", "0.20", "0.5", 0, "call"),
    ("hull_15_6_put", 42, 40, "0.10", "0.20", "0.5", 0, "put"),
    ("atm_1y_call", 100, 100, "0.05", "0.20", 1, 0, "call"),
    ("atm_1y_put", 100, 100, "0.05", "0.20", 1, 0, "put"),
    ("deep_itm_call", 150, 100, "0.03", "0.25", 2, 0, "call"),
    ("deep_otm_put", 150, 100, "0.03", "0.25", 2, 0, "put"),
    ("short_expiry_call", 100, 102, "0.01", "0.30", "0.02", 0, "call"),
    ("high_vol_put", 80, 100, "0.02", "0.90", "1.5", 0, "put"),
    ("dividend_call", 100, 95, "0.04", "0.18", "0.75", "0.03", "call"),
]


def bsm(s, k, r, v, t, q, kind):  # noqa: ANN001, ANN201 - mpmath scalars
    s, k, r, v, t, q = (mp.mpf(x) for x in (s, k, r, v, t, q))
    sqrt_t = mp.sqrt(t)
    d1 = (mp.log(s / k) + (r - q + v**2 / 2) * t) / (v * sqrt_t)
    d2 = d1 - v * sqrt_t
    dq, dr = mp.e ** (-q * t), mp.e ** (-r * t)
    if kind == "call":
        price = s * dq * mp.ncdf(d1) - k * dr * mp.ncdf(d2)
        delta = dq * mp.ncdf(d1)
    else:
        price = k * dr * mp.ncdf(-d2) - s * dq * mp.ncdf(-d1)
        delta = dq * (mp.ncdf(d1) - 1)
    vega = s * dq * mp.npdf(d1) * sqrt_t
    return price, delta, vega


def main() -> None:
    out = []
    for case_id, s, k, r, v, t, q, kind in CASES:
        p, d, vg = bsm(s, k, r, v, t, q, kind)
        out.append(
            {
                "id": case_id,
                "inputs": {"spot": float(s), "strike": float(k), "rate": float(r), "vol": float(v),
                           "maturity": float(t), "dividend": float(q), "kind": kind},
                "price": mp.nstr(p, 20),
                "delta": mp.nstr(d, 20),
                "vega": mp.nstr(vg, 20),
            }
        )
    json.dump({"generator": "tools/make_golden.py (mpmath, 50 digits)", "cases": out}, sys.stdout, indent=2)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
