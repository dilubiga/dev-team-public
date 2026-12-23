"""Tests for scripts/pin_actions.py with a fake resolver (no network)."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pin_actions import pin_text

SHA_A = "a" * 40
SHA_B = "b" * 40


def fake(repo: str, ref: str) -> str:
    return {"actions/checkout": SHA_A, "github/codeql-action": SHA_B}[repo]


def test_pins_tags_and_keeps_layout() -> None:
    text = ("steps:\n"
            "      - uses: actions/checkout@v4\n"
            "        with:\n"
            "          persist-credentials: false\n"
            "      - uses: github/codeql-action/init@v3  # scan\n"
            "      - uses: ./local-action\n"
            f"      - uses: actions/checkout@{SHA_B} # v4\n")
    new, changes = pin_text(text, fake)
    assert f"      - uses: actions/checkout@{SHA_A} # v4\n" in new
    assert f"      - uses: github/codeql-action/init@{SHA_B} # v3\n" in new
    assert "./local-action" in new and f"actions/checkout@{SHA_B} # v4" in new
    assert len(changes) == 2


def test_idempotent() -> None:
    once, _ = pin_text("  - uses: actions/checkout@v4\n", fake)
    twice, changes = pin_text(once, fake)
    assert once == twice and changes == []
