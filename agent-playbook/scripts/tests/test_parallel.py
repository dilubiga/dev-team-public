"""Several tasks at once: separate files, a number of agents, a budget, and a checked way back."""

from __future__ import annotations

import json
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

PLAYBOOK = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(PLAYBOOK / "scripts"), str(PLAYBOOK / "hooks")]

import batch
import run_headless
import task_worktrees
from _hooklib import in_another_checkout
from batch import Budget, Held
from guard_bash import check_scope
from guard_write_scope import check_path, load_scope
from playbook_init import find_bash
from run_headless import RunConfig, run
from worktree_handoff import HandoffError

SWE, QA = "software-engineer", "tester"


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True).stdout


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    for who in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{who}_NAME", "t")
        monkeypatch.setenv(f"GIT_{who}_EMAIL", "t@example.invalid")
    root = tmp_path / "my project"
    for name, text in {"CLAUDE.md": "max_parallel: 2\nexecute_budget_usd: 5\n", ".claude/settings.json": "{}\n",
                       ".claude/.gitignore": "worktrees/\nbatch/\nmodel-log.jsonl\n", ".gitignore": ".env\n*.log\n",
                       ".worktreeinclude": ".env\n", "a.py": "A = 1\n", "b.py": "B = 1\n"}.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8")
    git(root, "init", "-q")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "init")
    monkeypatch.chdir(root)
    return root


class Claude:
    """A fake claude that says how many copies of itself run at once, and where."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.now, self.most, self.places, self.cost = 0, 0, [], 0.5
        self.env: dict[str, str] = {}
        self.guard, self.real = threading.Lock(), subprocess.run
        monkeypatch.setattr(run_headless.subprocess, "run", self.run)
        monkeypatch.setattr(run_headless, "open_gate", lambda _cfg, _cwd: None)
        monkeypatch.setattr(batch, "POLL_S", 0.01)

    def run(self, cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess:
        if cmd[0] != "claude":
            return self.real(cmd, **kwargs)
        with self.guard:
            self.now += 1
            self.most, self.env = max(self.most, self.now), kwargs["env"]
            self.places.append(kwargs["cwd"])
        time.sleep(0.15)
        with self.guard:
            self.now -= 1
        if self.cost is None:
            raise subprocess.TimeoutExpired(cmd, 1)
        return subprocess.CompletedProcess(cmd, 0, json.dumps(
            {"type": "result", "result": "done", "modelUsage": {"claude-sonnet-9": {}}, "total_cost_usd": self.cost}), "")


@pytest.fixture
def claude(monkeypatch: pytest.MonkeyPatch) -> Claude:
    return Claude(monkeypatch)


def play(root: Path, cwd: Path, issue: int = 7, usd: float = 1.0, role: str = SWE, wait: float = 30) -> run_headless.RunRecord:
    return run("go", RunConfig("sonnet", 5, usd, "default", role, f"issue-{issue}"), cwd, home=root, wait_s=wait)[0]


def together(*calls: object) -> None:
    threads = [threading.Thread(target=c) for c in calls]
    for t in threads:
        t.start()
    for t in threads:
        t.join()


# ── Places ───────────────────────────────────────────────────────────────────
def test_never_more_agents_than_max_parallel_nor_two_in_a_checkout(project: Path, claude: Claude) -> None:
    folders = [task_worktrees.open_task(project, n) for n in (1, 2, 3)]
    together(*(lambda f=f, n=n: play(project, f, n) for n, f in enumerate(folders, 1)))
    assert claude.most == 2 and sorted(claude.places) == sorted(folders)
    claude.most = 0
    together(lambda: play(project, folders[0], 1), lambda: play(project, folders[0], 1, role=QA))
    assert claude.most == 1


def test_one_at_a_time_by_default(project: Path, claude: Claude) -> None:
    folders = [task_worktrees.open_task(project, n) for n in (1, 2)]
    (project / "CLAUDE.md").write_text("", encoding="utf-8")
    together(*(lambda f=f: play(project, f) for f in folders))
    assert claude.most == 1


def test_no_place_in_time_is_not_a_failure_of_the_task(project: Path, claude: Claude) -> None:
    handle = batch.try_lock(batch.checkout_lock(project, project))
    record = play(project, project, wait=0.05)
    assert (record.status, record.exit_code, claude.places) == ("held", 7, [])
    assert not (project / ".claude" / "breaker").exists()
    handle.close()
    assert play(project, project).status == "ok"


@pytest.mark.parametrize("line", ["max_parallel: two", "max_parallel: 0", "execute_budget_usd: nan", "execute_budget_usd: -1"])
def test_a_typo_never_means_no_limit(project: Path, claude: Claude, line: str) -> None:
    (project / "CLAUDE.md").write_text(line + "\n", encoding="utf-8")
    assert play(project, project).status == "held" and not claude.places


# ── Budget ───────────────────────────────────────────────────────────────────
def test_a_run_that_does_not_fit_never_starts(project: Path, claude: Claude) -> None:
    Budget(project).start()  # 5 $
    assert play(project, project, usd=4).status == "ok"
    assert Budget(project).read() == (5.0, 0.5, 0.0)  # the real cost replaced the reservation
    record = play(project, project, usd=4.6)
    assert record.exit_code == 7 and "4.50 $ left of 5.00 $" in record.reasons[0] and len(claude.places) == 1


def test_an_unknown_cost_counts_in_full_and_runs_at_work_are_counted(project: Path, claude: Claude) -> None:
    Budget(project).start()
    claude.cost = None  # timeout
    play(project, project, usd=2)
    assert Budget(project).read() == (5.0, 0.0, 2.0)
    Budget(project).reserve(2, "issue-8", QA)
    with pytest.raises(Held):
        Budget(project).reserve(1.5, "issue-9", QA)


def test_a_late_run_does_not_weigh_on_the_next_budget(project: Path) -> None:
    budget = Budget(project)
    assert budget.reserve(100, "issue-7", SWE) == ""  # no budget started: no cap
    budget.start()
    late = budget.reserve(3, "issue-7", SWE)
    budget.start()
    budget.settle(late, 3)
    assert budget.read() == (5.0, 0.0, 0.0)
    budget.file.write_text("{broken\n", encoding="utf-8")
    with pytest.raises(Held):
        budget.reserve(1, "issue-7", SWE)


# ── Worktrees ────────────────────────────────────────────────────────────────
def test_the_task_has_its_files_and_the_main_checkout_keeps_the_history(project: Path, claude: Claude,
                                                                       monkeypatch: pytest.MonkeyPatch) -> None:
    (project / ".env").write_text("X=1\n", encoding="utf-8")
    (project / "x.log").write_text("", encoding="utf-8")
    monkeypatch.setenv("DEV_TEAM_PROJECT", str(project))
    assert task_worktrees.main(["open", "--issue", "7"]) == 0
    path = task_worktrees.worktree(project, 7)
    assert (path / ".env").is_file() and not (path / "x.log").exists()
    assert task_worktrees.open_task(project, 7) == path  # found again
    assert run_headless.main(["--agent", SWE, "--model", "sonnet", "--label", "issue-7", "--task-worktree", "go"]) == 0
    assert claude.places == [path] and "DEV_TEAM_PROJECT" not in claude.env
    assert (project / "logs" / "headless.jsonl").is_file() and (project / ".claude" / "breaker" / "issue-7.jsonl").is_file()
    assert git(project, "status", "--porcelain") == "?? logs/\n" or not git(project, "status", "--porcelain")
    with pytest.raises(SystemExit):
        run_headless.main(["--agent", SWE, "--model", "sonnet", "--label", "issue-8", "--task-worktree", "go"])


def test_open_refuses_when_the_worktree_would_miss_something(project: Path) -> None:
    (project / "a.py").write_text("A = 2\n", encoding="utf-8")
    with pytest.raises(HandoffError, match="work in progress"):
        task_worktrees.open_task(project, 7)
    git(project, "checkout", "--", "a.py")
    git(project, "rm", "-q", "--cached", ".claude/settings.json")
    with pytest.raises(HandoffError, match="not committed"):
        task_worktrees.open_task(project, 7)


def test_an_agent_cannot_write_in_another_checkout(project: Path) -> None:
    mine, other = (task_worktrees.open_task(project, n) for n in (1, 2))
    scope = load_scope(mine, SWE)
    for target in (project / "a.py", other / "a.py"):
        assert "another checkout" in (check_path(str(target), mine, mine, scope) or "")
        assert "another checkout" in (check_scope(f"cp a.py '{target.as_posix()}'", mine, mine, scope) or "")
    assert check_path("a.py", mine, mine, scope) is None and check_scope("cp a.py c.py", mine, mine, scope) is None
    assert not in_another_checkout(str(project / "a.py"), project, project)


def work(path: Path, name: str, text: str) -> None:
    (path / name).write_text(text, encoding="utf-8")
    assert task_worktrees.main(["commit", "--issue", path.name.split("-")[1], "-m", f"change {name}", name]) == 0


def test_commit_takes_only_the_named_files_and_review_sees_the_rest(project: Path) -> None:
    path = task_worktrees.open_task(project, 1)
    (path / "other.py").write_text("O = 1\n", encoding="utf-8")
    (path / "b.py").unlink()
    work(path, "a.py", "A = 2\n")
    assert git(path, "show", "--name-only", "--format=").split() == ["a.py"]
    assert task_worktrees.main(["commit", "--issue", "1", "-m", "gone", "b.py"]) == 0
    assert task_worktrees.main(["review", "--issue", "1"]) == 0
    diff = (path / ".claude" / "review" / "issue-1.diff").read_text(encoding="utf-8")
    assert "other.py" in diff and "a.py" not in diff
    assert task_worktrees.main(["run", "--issue", "1", "worktree_handoff.py", "clean", "--issue", "1"]) == 2


def test_two_tasks_come_back_together(project: Path) -> None:
    one, two = (task_worktrees.open_task(project, n) for n in (1, 2))
    work(one, "a.py", "A = 2\n")
    (two / "b.py").write_text("B = 2\n", encoding="utf-8")
    with pytest.raises(HandoffError, match="commit the task"):
        task_worktrees.integrate(project, 2)
    work(two, "b.py", "B = 2\n")
    for n in (1, 2):
        assert task_worktrees.main(["integrate", "--issue", str(n)]) == 0
    assert ((project / "a.py").read_text(), (project / "b.py").read_text()) == ("A = 2\n", "B = 2\n")
    assert not one.exists() and not two.exists() and "task/" not in git(project, "branch")


def test_a_conflict_or_a_red_check_moves_nothing(project: Path) -> None:
    one, two, three = (task_worktrees.open_task(project, n) for n in (1, 2, 3))
    work(one, "a.py", "A = 2\n")
    work(two, "a.py", "A = 3\n")
    work(three, "test_x.py", "from a import A\n\n\ndef test_a() -> None:\n    assert A == 1\n")  # red once task 1 is in
    assert task_worktrees.main(["integrate", "--issue", "1"]) == 0
    before = git(project, "rev-parse", "HEAD")
    assert task_worktrees.main(["integrate", "--issue", "2"]) == 4
    assert task_worktrees.main(["integrate", "--issue", "3"]) == 5
    assert git(project, "rev-parse", "HEAD") == before and (two / "a.py").read_text() == "A = 3\n"
    assert git(two, "status", "--porcelain") == ""


def test_integrate_waits_for_the_agent_to_finish(project: Path) -> None:
    path = task_worktrees.open_task(project, 1)
    work(path, "a.py", "A = 2\n")
    with batch.try_lock(batch.checkout_lock(project, path)):
        assert task_worktrees.main(["integrate", "--issue", "1"]) == 3
    assert task_worktrees.main(["integrate", "--issue", "1"]) == 0


def test_two_agents_never_get_the_same_task_number(tmp_path: Path) -> None:
    lib = (PLAYBOOK / "lib" / "tracker" / "tracker.sh").as_posix()
    # Some versions of mkdir (seen on Ubuntu 26.04) report success to both of two simultaneous calls.
    racy = ('mkdir() { [[ "$1" == -p ]] && { command mkdir "$@"; return; }; [[ -e "$1" ]] && return 1; '
            'sleep 0.05; command mkdir "$1" 2>/dev/null; return 0; }; ')
    script = (racy + f'export TRACKER_BACKEND=file TRACKER_FILE_ROOT="{tmp_path.as_posix()}"; source "{lib}"; '
              'for n in 1 2 3 4 5 6; do tracker_create_issue --title "T$n" --body B --type feature --priority low '
              '--role pm --state needs-grooming & done; wait')
    out = subprocess.run([find_bash(), "-c", script], capture_output=True, text=True, check=False)
    assert sorted(out.stdout.split()) == [f"#00{n}" for n in range(1, 7)], out
    assert not list(tmp_path.glob(".id-*"))


def test_only_a_human_opens_a_budget_or_integrates() -> None:
    ask = json.loads((PLAYBOOK / "templates" / "settings.json.template").read_text(encoding="utf-8"))["permissions"]["ask"]
    assert {"Bash(*batch.py*start*)", "Bash(*task_worktrees.py*commit*)", "Bash(*task_worktrees.py*integrate*)"} <= set(ask)
