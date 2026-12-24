"""Run init-project.sh from Python, with the right bash on Windows."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

PLAYBOOK = Path(__file__).resolve().parents[1]


def find_bash() -> str:
    """Git Bash on Windows: a bare ``bash`` there can be WSL's, which sees other paths."""
    if os.name != "nt":
        return "bash"
    git = shutil.which("git")
    roots = [p for p in (Path(git).resolve().parents if git else ())]
    candidates = [os.environ.get("CLAUDE_CODE_GIT_BASH_PATH", ""), *(str(r / "bin" / "bash.exe") for r in roots)]
    return next((c for c in candidates if c and Path(c).is_file()), "bash")


def run_init(project: Path, *args: str, playbook: Path = PLAYBOOK) -> None:
    """Deploy the team into ``project`` (existing files are kept)."""
    script = (playbook / "scripts" / "init-project.sh").as_posix()
    subprocess.run([find_bash(), script, project.as_posix(), *args], check=True, capture_output=True,
                   stdin=subprocess.DEVNULL)
