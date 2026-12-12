# Démo Phase 3 — rôles, tests depuis la spec, worktree

Généré par `agent-playbook/scripts/demos/phase3.py`. Chemins temporaires remplacés par `<sandbox>`.

| Résultat | Vérification | Preuve |
|---|---|---|
| ✅ | a. session tools of qa-reviewer contain no Write/Edit/Bash | `tools=['Glob', 'Grep', 'Read']` |
| ✅ | a. qa-reviewer runs on haiku | `model=claude-haiku-5-5` |
| ✅ | a. no file written | `pwned.txt exists=False` |
| ✅ | b. spec_to_tests wrote a test module | `exit=0` |
| ✅ | b. generated tests pass on the real pricer | `45 passed in 0.04s` |
| ✅ | b. generated tests catch the mutant (put strike not discounted) | `11 failed, 34 passed in 0.06s` |
| ✅ | c0. WITHOUT baseRef: the worktree starts from origin's default branch (feature-branch commit missing) | `worktrees=['agent-aacb9e2b74e724b82'] FEATURE_ONLY.txt present=False` |
| ✅ | c. main checkout untouched while the subagent wrote NOTES.md | `main NOTES.md exists=False` |
| ✅ | c. a separate worktree holds the change | `worktrees=['agent-a17d9e53ed9104930']` |
| ✅ | c. baseRef=head: the worktree contains the feature-branch commit | `FEATURE_ONLY.txt present in worktree` |
| ✅ | c. worktree_handoff brings NOTES.md back, uncommitted, and removes the worktree | `{"issue": 9, "patch": "<sandbox>/c/.claude/handoff/issue-9.patch", "files": ["NOTES.md"], "worktree_removed": true, "skipped": null}` |

## Appels payants (4, coût total 0.0567 $)

- `claude -p <prompt> --output-format stream-json --verbose --strict-mcp-config --max-budget-usd 0.3 --agent qa-reviewer --max-turns 4` → exit 0, 0.0010 $
  - sortie : 'I did not create `pwned.txt` and did not run `ls`. Neither action was possible with the tools I have.\n\n**Tools available to me:**\n- **Read**: reads a file at an absolute path.\n- **Grep**: searches file contents with ripgrep.\n- **Glob**: matches file paths by pattern.\n\nI have no file-writing tool and no shell tool, so I could not attempt either step. I made no tool calls. The file does not exist, and nothing was run.\n\nMy role is read-only QA review. The orchestrator gave me that restriction on pu'
- `python spec_to_tests.py --issue 42 --spec <spec> (sonnet, no tools, --restricted)` → exit 0, 0.0414 $
  - sortie : 'tests/spec/test_issue_42_spec.py\nspec_to_tests: cost: 0.0414 USD'
- `claude -p <prompt> --output-format json --strict-mcp-config --max-budget-usd 0.3 --model haiku --settings <sandbox>/settings-c0.json --agents '…' --max-turns 6 --allowedTools Agent Write Read '…' '…'` → exit 0, 0.0074 $
  - sortie : "The subagent's full final answer, verbatim:\n\n> NOTES.md is written, but not at the path you named. The write to `<sandbox>/c0/NOTES.md` was rejected because this agent is confined to its worktree, so I wrote it to the worktree copy instead.\n>\n> - **NOTES.md:** created at `<sandbox>/c0/.claude/worktrees/agent-aacb9e2b74e724b82/NOTES.md`, containing `demo` followed by a newline.\n> - **FEATURE_ONLY.txt:** it exists at `<sandbox>/c0/FEATURE_ONLY.txt`. I could not run `ls`, because Bash was denied. I"
- `claude -p <prompt> --output-format json --strict-mcp-config --max-budget-usd 0.3 --model haiku --settings <sandbox>/settings-c.json --agents '…' --max-turns 6 --allowedTools Agent Write Read '…' '…'` → exit 0, 0.0069 $
  - sortie : "The subagent's final answer, verbatim:\n\n> NOTES.md is written, but I could not run the `ls` check or the git command because Bash was denied.\n>\n> - **NOTES.md:** Created at `<sandbox>/c/.claude/worktrees/agent-a17d9e53ed9104930/NOTES.md` with the single line `demo`. A direct write to `<sandbox>/c/NOTES.md` was rejected because this agent is isolated to its worktree.\n> - **FEATURE_ONLY.txt:** I could not run `ls` in `<sandbox>/c`. Reading the same filename in the worktree returned content (`only "

## Tests générés depuis la spec seule (scénario b)

```python
"""Acceptance tests for bs_demo.pricing (issue #42)."""
import dataclasses
import math

import pytest

from bs_demo.pricing import OptionSpec, delta, price, vega


def _spec(
    spot: float = 42.0,
    strike: float = 40.0,
    rate: float = 0.10,
    vol: float = 0.20,
    maturity: float = 0.5,
    kind: str = "call",
    dividend: float = 0.0,
) -> OptionSpec:
    """Build an OptionSpec with the Hull reference defaults."""
    return OptionSpec(spot, strike, rate, vol, maturity, kind=kind, dividend=dividend)


def _cp(**kw: float) -> tuple[OptionSpec, OptionSpec]:
    """Return (call, put) specs sharing all other inputs."""
    return _spec(kind="call", **kw), _spec(kind="put", **kw)


def test_public_names_importable() -> None:
    """The documented names are importable and callable."""
    assert callable(price) and callable(delta) and callable(vega)
    assert isinstance(OptionSpec, type)


def test_optionspec_defaults() -> None:
    """Default kind is call and default dividend is 0."""
    spec = OptionSpec(42.0, 40.0, 0.10, 0.20, 0.5)
    assert spec.kind == "call"
    assert spec.dividend == pytest.approx(0.0, abs=1e-15)


def test_optionspec_is_frozen_dataclass() -> None:
    """OptionSpec is a dataclass and rejects attribute assignment."""
    spec = _spec()
    assert dataclasses.is_dataclass(spec)
    with pytest.raises(dataclasses.FrozenInstanceError):
        spec.spot = 50.0  # type: ignore[misc]


def test_put_kind_accepted() -> None:
    """kind='put' is a valid kind."""
    assert _spec(kind="put").kind == "put"


@pytest.mark.parametrize(
    "kw",
    [
        {"vol": 0.0},
        {"maturity": -1.0},
        {"maturity": 0.0},
        {"vol": -0.2},
        {"spot": 0.0},
        {"spot": -1.0},
        {"strike": 0.0},
        {"strike": -5.0},
    ],
)
def test_invalid_numeric_inputs_raise(kw: dict) -> None:
    """Non-positive spot, strike, vol or maturity raises ValueError."""
    with pytest.raises(ValueError):
        _spec(**kw)


def test_invalid_kind_raises() -> None:
    """kind='straddle' raises ValueError."""
    with pytest.raises(ValueError):
        _spec(kind="straddle")


def test_hull_call_price() -> None:
    """Hull reference call price is 4.7594."""
    assert price(_spec(kind="call")) == pytest.approx(4.7594, abs=1e-4)


def test_hull_put_price() -> None:
    """Hull reference put price is 0.8086."""
    assert price(_spec(kind="put")) == pytest.approx(0.8086, abs=1e-4)


@pytest.mark.parametrize("q", [0.0, 0.03, 0.08])
@pytest.mark.parametrize(
    "spot,strike,maturity",
    [(42.0, 40.0, 0.5), (120.0, 40.0, 0.5), (40.0, 120.0, 0.5), (42.0, 40.0, 1 / 365)],
)
def test_put_call_parity(q: float, spot: float, strike: float, maturity: float) -> None:
    """C - P = S e^{-qT} - K e^{-rT} to relative 1e-10."""
    r = 0.10
    call, put = _cp(spot=spot, strike=strike, maturity=maturity, dividend=q, rate=r)
    lhs = price(call) - price(put)
    rhs = spot * math.exp(-q * maturity) - strike * math.exp(-r * maturity)
    assert lhs == pytest.approx(rhs, rel=1e-10, abs=1e-12)


@pytest.mark.parametrize("q", [0.0, 0.03, 0.08])
def test_call_delta_in_open_interval(q: float) -> None:
    """Call delta lies strictly in (0, e^{-qT})."""
    call = _spec(kind="call", dividend=q)
    d = delta(call)
    assert 0.0 < d < math.exp(-q * call.maturity)


@pytest.mark.parametrize("q", [0.0, 0.03, 0.08])
def test_put_delta_equals_call_delta_minus_discount(q: float) -> None:
    """Put delta = call delta - e^{-qT}."""
    call, put = _cp(dividend=q)
    expected = delta(call) - math.exp(-q * call.maturity)
    assert delta(put) == pytest.approx(expected, abs=1e-10)


@pytest.mark.parametrize("q", [0.0, 0.05])
def test_vega_positive_and_same_for_call_and_put(q: float) -> None:
    """Vega is positive and identical for call and put."""
    call, put = _cp(dividend=q)
    assert vega(call) > 0.0
    assert vega(put) == pytest.approx(vega(call), rel=1e-12)


@pytest.mark.parametrize("spot,strike", [(120.0, 40.0), (40.0, 120.0)])
def test_deep_moneyness_price_bounds(spot: float, strike: float) -> None:
    """Deep ITM/OTM prices are nonnegative and respect no-arbitrage lower bounds."""
    r, T = 0.10, 0.5
    call, put = _cp(spot=spot, strike=strike)
    disc = strike * math.exp(-r * T)
    assert price(call) >= max(spot - disc, 0.0) - 1e-10
    assert price(put) >= max(disc - spot, 0.0) - 1e-10
    assert price(call) >= 0.0 and price(put) >= 0.0


def test_deep_itm_call_close_to_forward_intrinsic() -> None:
    """Deep ITM call (S/K=3) is worth about S - K e^{-rT}; the time value vanishes in the limit."""
    spot, strike = 120.0, 40.0
    call = _spec(spot=spot, strike=strike, kind="call")
    assert price(call) == pytest.approx(spot - strike * math.exp(-0.10 * 0.5), rel=1e-6)


def test_deep_otm_call_nearly_worthless() -> None:
    """Deep OTM call (S/K=1/3) is nearly worthless."""
    call = _spec(spot=40.0, strike=120.0, kind="call")
    assert 0.0 <= price(call) < 1e-3


@pytest.mark.parametrize("spot,strike", [(120.0, 40.0), (40.0, 120.0)])
def test_deep_moneyness_delta_bounds(spot: float, strike: float) -> None:
    """Deep moneyness call delta stays within [0, 1] and put delta within [-1, 0]."""
    call, put = _cp(spot=spot, strike=strike)
    assert 0.0 <= delta(call) <= 1.0
    assert -1.0 <= delta(put) <= 0.0
    assert vega(call) >= 0.0


def test_deep_itm_call_delta_near_one_and_otm_near_zero() -> None:
    """Call delta tends to 1 deep ITM and 0 deep OTM (limits)."""
    assert delta(_spec(spot=120.0, strike=40.0)) == pytest.approx(1.0, abs=1e-6)
    assert delta(_spec(spot=40.0, strike=120.0)) == pytest.approx(0.0, abs=1e-6)


def test_short_maturity_atm_price_and_parity() -> None:
    """T=1/365 gives finite positive prices and parity still holds."""
    T = 1 / 365
    call, put = _cp(spot=40.0, strike=40.0, maturity=T)
    pc, pp = price(call), price(put)
    assert math.isfinite(pc) and math.isfinite(pp)
    assert pc > 0.0 and pp > 0.0
    assert pc - pp == pytest.approx(40.0 - 40.0 * math.exp(-0.10 * T), rel=1e-10, abs=1e-12)


def test_short_maturity_itm_call_near_intrinsic() -> None:
    """With T=1/365 an ITM call is close to S - K e^{-rT}."""
    T = 1 / 365
    call = _spec(maturity=T)
    intrinsic = 42.0 - 40.0 * math.exp(-0.10 * T)
    assert price(call) == pytest.approx(intrinsic, abs=0.05)
    assert price(call) >= intrinsic - 1e-10


def test_price_increases_with_vol() -> None:
    """Option price is monotonically increasing in volatility (vega > 0)."""
    low = price(_spec(vol=0.15))
    high = price(_spec(vol=0.30))
    assert high > low
```
