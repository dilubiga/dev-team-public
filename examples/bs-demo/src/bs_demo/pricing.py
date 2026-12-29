"""Black-Scholes-Merton pricing for European options.

A deliberately small, dependency-free module used to exercise the agent team:
its golden values (``tests/golden/bs_reference.json``) come from an independent
50-digit implementation in ``tools/make_golden.py``, never from this code.
"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass
from typing import Literal

logger = logging.getLogger(__name__)

OptionKind = Literal["call", "put"]

_SQRT_2 = math.sqrt(2.0)
_INV_SQRT_2PI = 1.0 / math.sqrt(2.0 * math.pi)


@dataclass(frozen=True)
class OptionSpec:
    """Contract and market inputs for a European option.

    Attributes:
        spot: Underlying price S (> 0).
        strike: Strike K (> 0).
        rate: Continuously compounded risk-free rate r.
        vol: Annualised volatility sigma (> 0).
        maturity: Time to expiry T in years (> 0).
        kind: "call" or "put".
        dividend: Continuous dividend yield q.
    """

    spot: float
    strike: float
    rate: float
    vol: float
    maturity: float
    kind: OptionKind = "call"
    dividend: float = 0.0

    def __post_init__(self) -> None:
        for name in ("spot", "strike", "vol", "maturity", "rate", "dividend"):
            if not math.isfinite(getattr(self, name)):
                raise ValueError(f"{name} must be finite, got {getattr(self, name)}")
        for name in ("spot", "strike", "vol", "maturity"):
            if getattr(self, name) <= 0.0:
                raise ValueError(f"{name} must be > 0, got {getattr(self, name)}")
        if self.kind not in ("call", "put"):
            raise ValueError(f"kind must be 'call' or 'put', got {self.kind!r}")


def _norm_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / _SQRT_2))


def _norm_pdf(x: float) -> float:
    return _INV_SQRT_2PI * math.exp(-0.5 * x * x)


def _d1_d2(spec: OptionSpec) -> tuple[float, float]:
    vol_sqrt_t = spec.vol * math.sqrt(spec.maturity)
    d1 = (
        math.log(spec.spot / spec.strike) + (spec.rate - spec.dividend + 0.5 * spec.vol**2) * spec.maturity
    ) / vol_sqrt_t
    return d1, d1 - vol_sqrt_t


def price(spec: OptionSpec) -> float:
    """Return the Black-Scholes-Merton price.

    Args:
        spec: Option contract and market inputs.

    Returns:
        The option premium.
    """
    d1, d2 = _d1_d2(spec)
    disc_q = math.exp(-spec.dividend * spec.maturity)
    disc_r = math.exp(-spec.rate * spec.maturity)
    if spec.kind == "call":
        return spec.spot * disc_q * _norm_cdf(d1) - spec.strike * disc_r * _norm_cdf(d2)
    return spec.strike * disc_r * _norm_cdf(-d2) - spec.spot * disc_q * _norm_cdf(-d1)


def delta(spec: OptionSpec) -> float:
    """Return dV/dS.

    Args:
        spec: Option contract and market inputs.

    Returns:
        The option delta.
    """
    d1, _ = _d1_d2(spec)
    disc_q = math.exp(-spec.dividend * spec.maturity)
    if spec.kind == "call":
        return disc_q * _norm_cdf(d1)
    return disc_q * (_norm_cdf(d1) - 1.0)


def vega(spec: OptionSpec) -> float:
    """Return dV/dsigma (per unit of volatility, not per 1%).

    Args:
        spec: Option contract and market inputs.

    Returns:
        The option vega, identical for calls and puts.
    """
    d1, _ = _d1_d2(spec)
    return spec.spot * math.exp(-spec.dividend * spec.maturity) * _norm_pdf(d1) * math.sqrt(spec.maturity)


def implied_vol(target_price: float, spec: OptionSpec, tol: float = 1e-12, max_iter: int = 200) -> float:
    """Return the volatility that reproduces ``target_price`` (bisection, always converges).

    Args:
        target_price: Observed option premium.
        spec: Contract and market inputs; its ``vol`` is ignored.
        tol: Absolute tolerance on volatility.
        max_iter: Iteration cap.

    Returns:
        The implied volatility.

    Raises:
        ValueError: If no volatility in [1e-6, 5] reproduces the price.
    """
    low, high = 1e-6, 5.0

    def gap(vol: float) -> float:
        return price(OptionSpec(**{**spec.__dict__, "vol": vol})) - target_price

    if gap(low) > 0.0 or gap(high) < 0.0:
        raise ValueError(f"price {target_price} is outside the no-arbitrage range for this contract")
    for iteration in range(max_iter):
        mid = 0.5 * (low + high)
        if gap(mid) > 0.0:
            high = mid
        else:
            low = mid
        if high - low < tol:
            logger.debug("implied_vol converged in %d iterations", iteration + 1)
            break
    return 0.5 * (low + high)
