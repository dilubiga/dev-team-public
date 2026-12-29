"""Tests for bs_demo.pricing against the independent 50-digit oracle."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from bs_demo.pricing import OptionSpec, delta, implied_vol, price, vega

GOLDEN = json.loads((Path(__file__).parent / "golden" / "bs_reference.json").read_text())["cases"]

# Tolerances: double-precision closed form vs. 50-digit reference.
PRICE_REL_TOL = 1e-10
GREEK_ABS_TOL = 1e-10
IMPLIED_VOL_ABS_TOL = 1e-8


def _spec(case: dict) -> OptionSpec:
    return OptionSpec(**case["inputs"])


CASES = [pytest.param(c, id=c["id"]) for c in GOLDEN]


@pytest.mark.parametrize("case", CASES)
def test_price__golden_case__matches_reference(case: dict) -> None:
    # Arrange
    expected = float(case["price"])

    # Act
    actual = price(_spec(case))

    # Assert
    assert actual == pytest.approx(expected, rel=PRICE_REL_TOL)


@pytest.mark.parametrize("case", CASES)
def test_delta__golden_case__matches_reference(case: dict) -> None:
    # Arrange
    expected = float(case["delta"])

    # Act
    actual = delta(_spec(case))

    # Assert
    assert actual == pytest.approx(expected, abs=GREEK_ABS_TOL)


@pytest.mark.parametrize("case", CASES)
def test_vega__golden_case__matches_reference(case: dict) -> None:
    # Arrange
    expected = float(case["vega"])

    # Act
    actual = vega(_spec(case))

    # Assert
    assert actual == pytest.approx(expected, rel=PRICE_REL_TOL)


@pytest.mark.parametrize("case", CASES)
def test_implied_vol__golden_price__recovers_input_vol(case: dict) -> None:
    # Arrange
    expected = case["inputs"]["vol"]

    # Act
    actual = implied_vol(float(case["price"]), _spec(case))

    # Assert
    assert actual == pytest.approx(expected, abs=IMPLIED_VOL_ABS_TOL)


def test_price__hull_example_15_6__matches_textbook_to_cents() -> None:
    # Arrange
    spec = OptionSpec(spot=42, strike=40, rate=0.10, vol=0.20, maturity=0.5)

    # Act
    actual = (price(spec), price(OptionSpec(**{**spec.__dict__, "kind": "put"})))

    # Assert
    assert actual == pytest.approx((4.76, 0.81), abs=5e-3)


def test_option_spec__negative_vol__raises() -> None:
    with pytest.raises(ValueError, match="vol"):
        OptionSpec(spot=100, strike=100, rate=0.0, vol=-0.2, maturity=1)


@pytest.mark.parametrize("name", ["spot", "strike", "rate", "vol", "maturity", "dividend"])
@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
def test_option_spec__not_finite__raises(name: str, value: float) -> None:
    inputs = {"spot": 100.0, "strike": 100.0, "rate": 0.05, "vol": 0.2, "maturity": 1.0, "dividend": 0.02}
    with pytest.raises(ValueError, match=name):
        OptionSpec(**{**inputs, name: value})
