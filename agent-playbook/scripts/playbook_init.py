"""Run init-project.sh from Python, with the right bash on Windows."""

from __future__ import annotations

import os
import re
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


def redact(text: str, root: Path, label: str = "<demo>") -> str:
    """Hide the demo folder and the user's home: the reports are committed to a public repository.

    Windows output mixes ``C:\\Users\\me``, its JSON-escaped form, ``C:/Users/me`` and Git Bash's ``/c/Users/me``.
    """
    for path, name in ((root.resolve(), label), (root, label), (Path.home(), "~")):
        text = redact_path(text, str(path), name)
    return text


def redact_path(text: str, path: str, name: str) -> str:
    """Replace every spelling of ``path``, whatever the separators and the case."""
    parts = [re.escape(p) for p in re.split(r"[\\/]+", path) if p]
    if not parts:
        return text
    drive = re.fullmatch(r"([A-Za-z]):", path[:2])
    start = rf"(?:{drive[1]}:|/{drive[1]}(?=/))" if drive else r"(?<![\w.~>-])"
    separator = r"[\\/]+"
    body = separator + separator.join(parts[1:] if drive else parts)
    return re.sub(start + body + r"(?![\w-])", lambda _: name, text, flags=re.IGNORECASE)
