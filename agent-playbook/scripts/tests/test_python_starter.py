"""The commands of docs/demarrer-un-projet.md, on an empty project: green before the first ticket."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))

from playbook_init import PLAYBOOK, run_init
from run_headless import ROLE_LIMITS, role_budgets

GUIDE = PLAYBOOK.parent / "docs" / "demarrer-un-projet.md"


@pytest.fixture(scope="module")
def project(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """What the guide builds: the team, the starter files, one package and one test."""
    root = tmp_path_factory.mktemp("starter") / "my-project"
    root.mkdir()
    run_init(root)
    starter = PLAYBOOK / "templates" / "python-starter"
    shutil.copy(starter / "pyproject.toml", root / "pyproject.toml")
    shutil.copy(starter / "gitignore", root / ".gitignore")
    blocks = re.findall(r"<!-- file: (\S+) -->\n```python\n(.*?)```", GUIDE.read_text(encoding="utf-8"), re.DOTALL)
    assert {name for name, _ in blocks} == {"src/mon_projet/__init__.py", "tests/test_depart.py"}
    for name, text in blocks:
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    return root


def test_verify_is_green_before_the_first_ticket(project: Path) -> None:
    done = subprocess.run([sys.executable, ".claude/scripts/verify.py"], cwd=project, capture_output=True, text=True, check=False)
    verdict = json.loads(done.stdout)
    assert (done.returncode, verdict["verdict"]) == (0, "OK"), done.stdout
    assert {c["name"] for c in verdict["checks"] if c["status"] == "ok"} >= {"ruff", "pytest"}


def test_the_teams_files_are_not_linted_as_yours(project: Path) -> None:
    done = subprocess.run([sys.executable, "-m", "ruff", "check", "--show-files", "."], cwd=project, capture_output=True, text=True, check=True)
    assert "test_depart.py" in done.stdout and ".claude" not in done.stdout


def test_the_guides_budget_lets_every_role_start(tmp_path: Path) -> None:
    text = GUIDE.read_text(encoding="utf-8")
    (tmp_path / "CLAUDE.md").write_text(text, encoding="utf-8")
    total = float(re.search(r"^execute_budget_usd: ([\d.]+)", text, re.MULTILINE)[1])
    own = role_budgets(tmp_path)
    assert own and all(own.get(role, limit.max_budget_usd) <= total for role, limit in ROLE_LIMITS.items())


def test_the_guides_local_links_exist() -> None:
    for page in (GUIDE, PLAYBOOK.parent / "README.md"):
        links = [x for x in re.findall(r"\]\(([^)#\s]+)", page.read_text(encoding="utf-8")) if "://" not in x]
        assert links and not [x for x in links if not (page.parent / x).exists()]
