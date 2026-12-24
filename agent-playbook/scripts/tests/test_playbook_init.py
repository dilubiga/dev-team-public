"""Reports are public: no spelling of the user's folders may survive redaction."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from playbook_init import redact, redact_path

HOME = r"C:\Users\someone"


@pytest.mark.parametrize("text", [
    r"C:\Users\someone\AppData\Lo",
    r"C:\\Users\\someone\\AppData",
    "C:/Users/someone/AppData",
    "/c/Users/someone/AppData",
    "c:/users/SOMEONE",
])
def test_every_windows_spelling_is_hidden(text: str) -> None:
    out = redact_path(f"in '{text}' here", HOME, "~")
    assert "someone" not in out.lower()
    assert out.startswith("in '~")


def test_other_paths_stay() -> None:
    text = "C:/Users/someone2/x D:/Users/someone /src/Users/someone"
    assert redact_path(text, HOME, "~") == text


def test_posix_demo_folder_and_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    root = tmp_path / "demo"
    assert redact(f"{root}/a.txt {tmp_path}/b.txt", root) == "<demo>/a.txt ~/b.txt"
    assert redact(f"/mnt{tmp_path}/b.txt", root) == f"/mnt{tmp_path}/b.txt"
