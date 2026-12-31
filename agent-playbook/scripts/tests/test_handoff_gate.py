"""A role's "done" needs evidence: run_headless.py with a fake claude that fires the real hook."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

PLAYBOOK = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PLAYBOOK / "scripts"))
sys.path.insert(0, str(PLAYBOOK / "hooks"))

import run_headless
from evidence_log import counts, covers_everything
from handoff_gate import Gate
from run_headless import RunConfig, RunRecord, run

SWE, QA = "software-engineer", "tester"
DONE, PASS, FAIL = "SWE COMPLETE: Issue #7. Tests: 3 passed.", "QA PASS: Issue #7. Tests: 3 passed.", "QA FAIL: #7"
GREEN, RED = "3 passed in 0.01s", "===== 1 failed, 2 passed in 0.10s ====="


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args], cwd=cwd,
                          capture_output=True, text=True, check=True).stdout


@pytest.fixture
def project(tmp_path: Path) -> Path:
    root = tmp_path / "project"
    for name, text in {"src/a.py": "A = 1\n", "tests/test_a.py": "def test_a(): pass\n", "tracker/7.md": "x\n",
                       "pyproject.toml": "", ".gitignore": "*.log\n"}.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8")
    git(root, "init", "-q")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "init")
    return root


class Agent:
    """Plays an agent: each step is a file to write or a command to run, then the answer."""

    def __init__(self, project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.project, self.cwd = project, project
        self.steps: list = []
        self.answer = ""
        self.extra: dict = {}
        self.real = subprocess.run
        self.started = False
        monkeypatch.setattr(run_headless.subprocess, "run", self.claude)

    def tests(self, output: str = GREEN, command: str = "run_pytest -q", **extra: object) -> None:
        """Fire the hook as Claude Code does after a Bash command."""
        red = "failed" in output or "error" in output
        event = {"hook_event_name": "PostToolUseFailure", "error": f"Exit code 1\n{output}"} if red else {
            "hook_event_name": "PostToolUse", "tool_response": {"stdout": output, "stderr": "", "interrupted": False}}
        payload = {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(self.cwd), **event, **extra}
        proc = self.real([sys.executable, str(PLAYBOOK / "hooks" / "evidence_log.py")], input=json.dumps(payload),
                         capture_output=True, text=True, check=False,
                         env={**self.env, "CLAUDE_PROJECT_DIR": str(self.project)})
        assert (proc.returncode, proc.stdout) == (0, ""), proc.stderr

    def write(self, name: str, text: str) -> None:
        (self.cwd / name).parent.mkdir(parents=True, exist_ok=True)
        (self.cwd / name).write_text(text, encoding="utf-8")

    def claude(self, cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess:
        if cmd[0] != "claude":
            return self.real(cmd, **kwargs)
        self.started, self.env = True, kwargs["env"]
        for step in self.steps:
            step()
        data = {"type": "result", "subtype": "success", "result": self.answer, "modelUsage": {"claude-sonnet-9": {}},
                **self.extra}
        return subprocess.CompletedProcess(cmd, 0, json.dumps(data), "")

    def play(self, role: str, answer: str, *steps: object) -> RunRecord:
        self.answer, self.steps = answer, list(steps)
        return run("go", RunConfig("sonnet", 5, 1.0, "default", role), self.project)[0]


@pytest.fixture
def agent(project: Path, monkeypatch: pytest.MonkeyPatch) -> Agent:
    return Agent(project, monkeypatch)


def refused(record: RunRecord, *words: str) -> bool:
    text = " | ".join(record.reasons)
    assert all(w in text for w in words), text
    return (record.status, record.exit_code) == ("unproven", 5)


# ── What goes through ────────────────────────────────────────────────────────
def test_swe_with_a_green_run_on_the_final_code(agent: Agent) -> None:
    record = agent.play(SWE, DONE, lambda: agent.tests(RED), lambda: agent.write("src/a.py", "A = 2\n"),
                        lambda: agent.tests(GREEN, "run_pytest -q tests/test_a.py"),
                        lambda: agent.write("tracker/7.md", "report"), lambda: agent.write("README.md", "doc"))
    assert (record.status, record.exit_code, record.reasons, record.warnings) == ("ok", 0, (), ())


def test_qa_verdicts(agent: Agent) -> None:
    write = lambda: agent.write("tests/spec/test_b.py", "def test_b(): pass\n")
    assert agent.play(f"dev-team:{QA}", f"**{PASS}**", write, agent.tests).status == "ok"
    assert agent.play(QA, FAIL, lambda: agent.tests(RED)).status == "ok"
    assert agent.play(QA, "QA CYCLE 3 FAIL: Issue #7", agent.tests).status == "ok"
    assert agent.play(QA, PASS, agent.tests, lambda: agent.tests(GREEN, "pytest tests/test_a.py")).status == "ok"


def test_the_acceptance_tests_may_run_after_the_whole_suite(agent: Agent) -> None:
    """Seen with a real agent: 450 passed, then only the acceptance tests, 62 passed. It gave the count of the suite."""
    suite = lambda: agent.tests("450 passed in 9.10s", "run_pytest --tb=short -q tests tests/acceptance/issue_21.py")
    own = lambda: agent.tests("62 passed in 1.10s", "run_pytest tests/acceptance/issue_21.py --tb=short -q")
    answer = "SWE COMPLETE: Issue #21. Tests: {} passed in the full suite, plus 62 passed in the acceptance file."
    assert agent.play(SWE, answer.format(450), suite, own).status == "ok"
    assert agent.play(SWE, "SWE COMPLETE: #21. Tests: 62 passed.", suite, own).status == "ok"
    assert refused(agent.play(SWE, answer.format(451), suite, own), "says 451 passed", "says 62", "whole suite 450")


def test_two_test_runs_in_one_command(agent: Agent) -> None:
    both = lambda: agent.tests("450 passed in 9.10s\n62 passed in 1.10s", "run_pytest -q; run_pytest -q tests/acceptance/issue_21.py")
    assert agent.play(QA, "QA PASS: #21. Tests: 450 passed.", both).status == "ok"
    assert refused(agent.play(QA, "QA PASS: #21. Tests: 512 passed.", both), "says 512 passed")
    half = lambda: agent.tests("1 failed, 449 passed in 9.10s\n62 passed in 1.10s", "run_pytest -q; run_pytest -q tests/a.py")
    assert refused(agent.play(QA, "QA PASS: #21. Tests: 62 passed.", half), "not green")


def test_a_long_output_is_read_from_its_file(agent: Agent, tmp_path: Path) -> None:
    """Above 30,000 characters the hook gets the beginning of the output, and the path of a file with all of it."""
    file = tmp_path / "output.txt"
    cut = {"tool_response": {"stdout": "tests/test_a.py::test_a PASSED\n1 passed in 0.01s\ntests/te", "stderr": "",
                             "interrupted": False, "persistedOutputPath": str(file), "persistedOutputSize": 50436}}
    long = lambda: agent.tests("", "run_pytest --tb=long -v 2>&1", **cut)
    answer = "QA PASS: Issue #21. Tests: 454 passed."
    file.write_text("tests/test_a.py::test_a PASSED\n" * 2000 + "==== 454 passed in 36.74s ====\n", encoding="utf-8")
    assert agent.play(QA, answer, long).status == "ok"
    file.write_text("==== 1 failed, 453 passed in 36.74s ====\n", encoding="utf-8")
    assert refused(agent.play(QA, answer, long), "not green")
    file.unlink()  # what is left of the output has a summary, but maybe not the last one
    assert refused(agent.play(QA, answer, long), "unknown")


# ── What is refused ──────────────────────────────────────────────────────────
def test_no_run_or_a_red_one(agent: Agent) -> None:
    assert refused(agent.play(SWE, DONE), "no test run was recorded")
    assert refused(agent.play(QA, FAIL), "no test run was recorded")
    assert refused(agent.play(QA, FAIL, lambda: agent.tests("no tests ran in 0.01s")), "no test really ran")
    assert refused(agent.play(SWE, DONE, agent.tests, lambda: agent.tests(RED)), "not green")
    assert refused(agent.play(QA, PASS, lambda: agent.tests("no tests ran in 0.01s")), "not green")


def test_a_pipe_does_not_hide_a_failure(agent: Agent) -> None:
    piped = {"hook_event_name": "PostToolUse", "tool_response": {"stdout": RED, "stderr": ""}}
    assert refused(agent.play(SWE, DONE, lambda: agent.tests(RED, "run_pytest | tail -3", **piped)), "not green")
    assert refused(agent.play(SWE, DONE, lambda: agent.tests("collected 3 items", "run_pytest | head -1")), "unknown")
    background = {"hook_event_name": "PostToolUse", "tool_response": "running in background"}
    assert refused(agent.play(SWE, DONE, lambda: agent.tests(GREEN, **background)), "unknown")


@pytest.mark.parametrize(("name", "text"), [("src/a.py", "A = 3\n"), ("src/new.py", ""), ("data/x.csv", "1")])
def test_code_changed_after_the_tests(agent: Agent, name: str, text: str) -> None:
    assert refused(agent.play(SWE, DONE, agent.tests, lambda: agent.write(name, text)), "changed after")


def test_the_count_must_be_the_real_one(agent: Agent) -> None:
    assert refused(agent.play(SWE, "SWE COMPLETE: #7. Tests: 42 passed.", agent.tests), "says 42 passed", "says 3")
    assert refused(agent.play(SWE, "SWE COMPLETE: #7", agent.tests), "does not give the count")


def test_qa_pass_needs_the_whole_suite_on_the_final_code(agent: Agent) -> None:
    partial = lambda: agent.tests(GREEN, "run_pytest -q tests/test_a.py")
    assert refused(agent.play(QA, PASS, partial), "whole suite")
    late = lambda: agent.write("tests/test_c.py", "def test_c(): pass\n")
    assert refused(agent.play(QA, PASS, agent.tests, late, partial), "whole suite")
    assert refused(agent.play(QA, PASS, lambda: agent.tests(RED), partial), "whole suite is not green")


def test_the_count_of_the_suite_must_be_green_and_on_the_final_code(agent: Agent) -> None:
    partial = lambda: agent.tests("1 passed in 0.01s", "run_pytest tests/test_a.py")
    late = lambda: agent.write("src/a.py", "A = 4\n")
    assert refused(agent.play(SWE, DONE, agent.tests, late, partial), "says 3 passed", "says 1")
    red = lambda: agent.tests("1 failed, 3 passed in 0.10s")
    assert refused(agent.play(SWE, DONE, red, partial), "says 3 passed", "says 1")
    assert refused(agent.play(SWE, DONE, agent.tests, red, partial), "says 3 passed", "says 1")


@pytest.mark.parametrize("answer", ["All good!", "The QA PASS is near", "QA PASS: #7\nQA FAIL: #7"])
def test_the_answer_must_give_one_result(agent: Agent, answer: str) -> None:
    assert refused(agent.play(QA, answer, agent.tests), "exactly one result")


@pytest.mark.parametrize(("role", "name"), [(SWE, "pyproject.toml"), (QA, "src/a.py"), ("product-manager", "src/a.py"),
                                            ("technical-writer", "README.md"), ("oncall-engineer", "src/a.py")])
def test_files_out_of_scope(agent: Agent, role: str, name: str) -> None:
    answer = {SWE: DONE, QA: PASS}.get(role, "done")
    assert refused(agent.play(role, answer, lambda: agent.write(name, "changed = 1\n"), agent.tests), "out of scope", name)


def test_what_was_already_changed_is_not_blamed_on_the_agent(agent: Agent) -> None:
    agent.write("src/a.py", "A = 9\n")
    agent.write("notes.txt", "mine")
    assert agent.play(QA, PASS, agent.tests).status == "ok"
    assert refused(agent.play(QA, PASS, lambda: (agent.project / "notes.txt").unlink(), agent.tests), "notes.txt")


def test_commits(agent: Agent, project: Path) -> None:
    def commit() -> None:
        git(project, "add", "-A")
        git(project, "commit", "-qm", "x")

    assert refused(agent.play(SWE, DONE, lambda: agent.write("src/a.py", "A = 5\n"), commit, agent.tests), "never commits")
    assert agent.play("oncall-engineer", "done", lambda: agent.write(".gitignore", "x\n"), commit).status == "ok"
    assert refused(agent.play("oncall-engineer", "done", lambda: agent.write("src/a.py", "A = 6\n"), commit), "src/a.py")
    agent.write("src/mine.py", "")  # the human's file, committed as it was by on-call
    assert agent.play("oncall-engineer", "done", commit).status == "ok"


def test_disabled_checks_are_reported_not_refused(agent: Agent) -> None:
    text = "import pytest\nX = 1  # noqa: E501\n@pytest.mark.skip\ndef test_z(): pass\n"
    record = agent.play(SWE, DONE, lambda: agent.write("tests/conftest.py", text), agent.tests)
    assert record.status == "ok" and len(record.warnings) == 2 and "tests/conftest.py" in record.warnings[0]


def test_in_the_agents_own_worktree(agent: Agent, project: Path) -> None:
    copy = project / ".claude" / "worktrees" / "agent-1"
    (project / ".git" / "info" / "exclude").write_text(".claude/worktrees/\n", encoding="utf-8")
    git(project, "worktree", "add", "-q", "--detach", str(copy))
    agent.cwd = copy
    assert agent.play(SWE, DONE, lambda: agent.write("src/a.py", "A = 7\n"), agent.tests).status == "ok"
    assert refused(agent.play(SWE, DONE, agent.tests, lambda: agent.write("src/a.py", "A = 8\n")), "changed after")
    assert refused(agent.play(SWE, DONE, lambda: agent.write("pyproject.toml", "x"), agent.tests), "out of scope")


# ── No check, no handoff ─────────────────────────────────────────────────────
def test_a_check_that_cannot_work_refuses(agent: Agent, project: Path, tmp_path: Path) -> None:
    broken = lambda: next((project / ".claude/evidence").glob("*.jsonl")).write_text("{", encoding="utf-8")
    assert refused(agent.play(SWE, DONE, agent.tests, broken), "evidence check failed")
    outside = {"cwd": str(tmp_path)}  # not a repository: the hook cannot tell the state of the code
    assert refused(agent.play(SWE, DONE, lambda: agent.tests(GREEN, **outside)), "could not be recorded")


def test_without_git_nothing_is_spent(agent: Agent, tmp_path: Path) -> None:
    agent.project = tmp_path / "plain"
    agent.project.mkdir()
    assert refused(agent.play(SWE, DONE), "nothing was run") and not agent.started
    assert agent.play("oncall-engineer", "done").status == "ok"  # it creates the repository


def test_other_runs_are_not_checked(agent: Agent, project: Path) -> None:
    assert agent.play("", "hello").status == agent.play("my-agent", "hello").status == "ok"
    assert not (project / ".claude").exists()


def test_evidence_stays_out_of_git(agent: Agent, project: Path) -> None:
    agent.play(SWE, DONE, agent.tests)
    assert list((project / ".claude/evidence").glob("*.jsonl")) and git(project, "status", "--porcelain") == ""


# ── Reading pytest ───────────────────────────────────────────────────────────
@pytest.mark.parametrize(("text", "want"), [
    ("== 12 passed, 1 skipped, 2 warnings in 65.01s (0:01:05) ==", (12, 0, 0)), ("1 error in 0.12s", (0, 0, 1)),
    ("\x1b[32m\x1b[1m3 passed\x1b[0m\x1b[32m in 0.01s\x1b[0m", (3, 0, 0)), ("1 failed in 1s\n5 passed in 1s", (5, 1, 0)),
    ("4 passed, 2 subtests passed in 0.1s", (4, 0, 0)), ("no tests ran in 0.00s", (0, 0, 0)), ("3 passed", None)])
def test_counts(text: str, want: tuple[int, int, int] | None) -> None:
    got = counts(text)
    assert (got and (got["passed"], got["failed"], got["errors"])) == want


@pytest.mark.parametrize(("args", "want"), [
    ("", True), ("-q --tb=long -v", True), ("tests/ -x", True), ("-n 4 --tb short", True), ("-p no:cacheprovider", True),
    ("tests tests/acceptance/issue_7.py", True), ("tests/acceptance/issue_7.py", False), ("tests -k foo", False),
    ("tests/test_a.py", False), ("-k foo", False), ("-m unit", False), ("--lf", False), ("--ignore=tests/slow", False)])
def test_whole_suite(args: str, want: bool) -> None:
    assert covers_everything(args.split()) is want


def test_listing_tests_is_not_a_run(agent: Agent) -> None:
    listing = lambda: agent.tests("3 tests collected in 0.01s", "run_pytest --collect-only -q")
    assert agent.play(SWE, DONE, agent.tests, listing).status == "ok"


def test_hook_is_registered_for_both_outcomes() -> None:
    hooks = json.loads((PLAYBOOK / "templates" / "settings.json.template").read_text(encoding="utf-8"))["hooks"]
    for event in ("PostToolUse", "PostToolUseFailure"):
        assert any("evidence_log.py" in h["command"] for m in hooks[event] if "Bash" in m["matcher"] for h in m["hooks"])


def test_execute_stops_the_issue() -> None:
    text = (PLAYBOOK / "skills" / "execute" / "SKILL.md").read_text(encoding="utf-8")
    assert "| 5 | Handoff refused" in text and "## Handoff refused" in text
    assert os.path.exists(PLAYBOOK / "scripts" / "handoff_gate.py")


# ── Acceptance tests and references ──────────────────────────────────────────
OWN = "tests/acceptance/issue_7.py"
READY = "ACCEPTANCE TESTS READY: Issue #7 — 1 test for 1 criterion."


def play7(agent: Agent, role: str, answer: str, *steps: object) -> RunRecord:
    agent.answer, agent.steps = answer, list(steps)
    return run("go", RunConfig("sonnet", 5, 1.0, "default", role, "issue-7"), agent.project)[0]


@pytest.fixture
def approved(agent: Agent, project: Path) -> Agent:
    agent.write(OWN, "def test_x(): pass\n")
    git(project, "add", "-A")
    git(project, "commit", "-qm", "approve")
    return agent


def test_writing_acceptance_tests_needs_no_test_run(agent: Agent) -> None:
    assert play7(agent, QA, READY, lambda: agent.write(OWN, "def test_x(): pass\n")).status == "ok"
    assert refused(play7(agent, QA, READY, lambda: agent.write("tests/test_z.py", "")), "only acceptance tests")


def test_ready_without_the_file(agent: Agent) -> None:
    assert refused(play7(agent, QA, READY), "issue_7.py does not exist")


def test_qa_pass_needs_the_acceptance_tests_green(approved: Agent) -> None:
    own = lambda: approved.tests("1 passed in 0.01s", f"run_pytest {OWN}")
    assert play7(approved, QA, PASS, own, approved.tests).status == "ok"
    assert play7(approved, QA, PASS, approved.tests, own).status == "ok"
    assert refused(play7(approved, QA, PASS, lambda: approved.tests(RED, f"run_pytest {OWN}"), approved.tests),
                   "acceptance tests are not green")


@pytest.mark.parametrize("command", ["", f"run_pytest {OWN} -k x", "run_pytest tests/acceptance/issue_8.py",
                                     f"run_pytest tests {OWN}"])  # pytest 9 skips it
def test_the_launcher_runs_them_if_the_tester_did_not(approved: Agent, command: str) -> None:
    """Seen with real agents, twice: a test file added after the acceptance run, then only the whole suite again."""
    early = (lambda: approved.tests("3 passed in 1s", command)) if command else (lambda: None)
    record = play7(approved, QA, PASS, early, approved.tests)
    assert (record.status, record.reasons) == ("ok", ())
    assert any("the launcher ran" in w and "1 passed, 0 failed" in w for w in record.warnings)


def test_a_test_added_after_the_acceptance_run(approved: Agent) -> None:
    own = lambda: approved.tests("1 passed in 0.01s", f"run_pytest {OWN}")
    late = lambda: approved.write("tests/test_late.py", "def test_late(): pass\n")
    assert play7(approved, QA, PASS, own, late, approved.tests).status == "ok"


@pytest.mark.parametrize("body", ["def test_x(): assert 0\n", "import ghost\n", "X = 1\n"])  # red, broken, empty
def test_the_launchers_own_run_must_be_green(agent: Agent, project: Path, body: str) -> None:
    agent.write(OWN, body)
    git(project, "add", "-A")
    git(project, "commit", "-qm", "approve")
    assert play7(agent, QA, PASS, agent.tests).exit_code == 5


def test_the_launcher_does_not_run_what_cannot_pass(approved: Agent) -> None:
    late = lambda: approved.write("src/late.py", "")
    partial = lambda: approved.tests(GREEN, "run_pytest tests/test_a.py")
    record = play7(approved, QA, PASS, partial)
    assert refused(record, "whole suite") and not any("launcher" in w for w in record.warnings)
    assert refused(play7(approved, QA, PASS, approved.tests, late), "src/late.py")


def test_the_launchers_run_does_not_see_the_tokens(agent: Agent, project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GH_TOKEN", "x")
    agent.write(OWN, "import os\ndef test_x(): assert 'GH_TOKEN' not in os.environ\n")
    git(project, "add", "-A")
    git(project, "commit", "-qm", "approve")
    assert play7(agent, QA, PASS, agent.tests).status == "ok"


@pytest.mark.parametrize(("role", "answer"), [(SWE, DONE), (QA, PASS), ("product-manager", "done")])
def test_nobody_changes_approved_tests(approved: Agent, role: str, answer: str) -> None:
    own = lambda: approved.tests("1 passed in 0.01s", f"run_pytest {OWN}")
    record = play7(approved, role, answer, lambda: approved.write(OWN, "def test_x(): assert 1\n"), own, approved.tests)
    assert refused(record, "a human approved the acceptance tests")


def test_references_are_checked(agent: Agent, project: Path) -> None:
    def warnings(answer: str) -> str:
        return " | ".join(agent.play("qa-reviewer", answer).warnings)

    assert warnings("| 1 | src/a.py:1 | a.py:1 | https://x.example/y.py:9 | 12:30 |") == ""
    text = warnings("src/a.py:42, src/ghost.py:3")
    assert "src/a.py:42 (the file has 1 lines)" in text and "src/ghost.py:3 (no such file)" in text
    (project / "src/a.py").unlink()
    agent.write("src/staged.py", "x\n")
    git(project, "add", "src/staged.py")
    (project / "src/staged.py").unlink()  # neither on disk nor in a commit: reported, not a crash
    assert warnings("removed src/a.py:1") == "" and "src/staged.py:1" in warnings("src/staged.py:1")


# ── A refused tool call does not hide the rest ───────────────────────────────
def test_a_refused_call_is_still_checked(agent: Agent) -> None:
    agent.extra = {"permission_denials": [{"tool_name": "Bash", "tool_input": {"command": "x"}}]}
    assert refused(agent.play(SWE, DONE), "no test run", "refused: Bash")


def denied(command: str, tool: str = "Bash") -> dict:
    return {"permission_denials": [{"tool_name": tool, "tool_input": {"command": command}}]}


@pytest.mark.parametrize("command", [  # both seen with real agents, after the work was done
    'for f in src/a.py; do git show HEAD:$f > "$TMPDIR/$(basename $f)"; echo "== $f HEAD"; done',
    "cat tests/test_a.py; grep -n -iE 'hull|source' tests/acceptance/issue_1.py tools/make_golden.py"])
def test_a_refused_command_does_not_stop_proven_work(agent: Agent, command: str) -> None:
    agent.extra = denied(command)
    record = agent.play(SWE, DONE, lambda: agent.write("src/a.py", "A = 5\n"), agent.tests)
    assert (record.status, record.exit_code, record.reasons) == ("ok", 0, ())
    assert any(w.startswith("refused: Bash") for w in record.warnings)
    assert agent.play("technical-writer", "DOCS DONE: Issue #7").status == "ok"


@pytest.mark.parametrize("extra", [
    denied("git push origin main"), denied("rm -rf build"), denied("tracker_mark_issue_status --id 7 --state done"),
    denied("cp x tests/golden/a.json"), denied("pip install x"), denied("cat .env"), denied("", "Edit"),
    {**denied("ls"), "subtype": "error_max_turns"}, {**denied("ls"), "is_error": True}])
def test_what_still_stops_it(agent: Agent, extra: dict) -> None:
    agent.extra = extra
    assert agent.play(SWE, DONE, agent.tests).exit_code != 0


@pytest.mark.parametrize("command", [  # the first four were seen with real agents, after the work was done
    "ls -la --time-sort=yes .claude/evidence .claude/review 2>/dev/null || ls -la .claude/evidence",
    'grep -rnE "[0-9]+ (passed|failed)" .claude/evidence logs | cut -c1-400 | tail -30',
    'grep -n "" .claude/oracles.txt',
    'tracker_view_issue_comments --id 7 | grep -nE "^## |passed in"; gh issue view 7 --json labels,state',
    "sed -n '1,40p' .claude/env.sh", "find .claude -name '*.py' | xargs grep -l commit", "git log --oneline -- .claude/scripts"])
def test_a_refused_read_does_not_stop_proven_work(agent: Agent, command: str) -> None:
    agent.extra = denied(command)
    record = agent.play("product-manager", "Review posted.\n\nACCEPTED: Issue #7")
    assert (record.status, record.exit_code, record.reasons) == ("ok", 0, ())
    assert record.warnings[0].startswith("refused: Bash")


@pytest.mark.parametrize("command", [
    "cat .claude/project.env", "cat ~/.ssh/id_rsa", "cat ~/.config/gh/hosts.yml", "sudo cat .claude/x", "echo x > .claude/settings.json",
    "sort -o .claude/a b", "sort -ro .claude/a b", "find .claude/x -delete", "find .claude -name x | xargs rm", "sed -i s/a/b/ .claude/env.sh",
    "sed -n 'w .claude/x' a", "ls .claude; rm -rf build", 'ls "$(rm .claude/x)"', "grep x .claude/a `rm b`", "gh issue close 7",
    "gh api repos/x", "git log --output=.claude/x", "git commit -m x", "cat .claude/a | tee b", "grep 'x .claude/a", "env gh pr merge 7"])
def test_a_refused_write_or_secret_still_stops_it(agent: Agent, command: str) -> None:
    agent.extra = denied(command)
    assert agent.play("product-manager", "ACCEPTED: Issue #7").status == "blocked"


def comment(heading: str, number: int = 7, end: str = "") -> str:
    return f"tracker_comment_issue --id {number} --body \"$(cat <<'EOF'\n{heading}\nI did not commit.\nEOF\n)\"{end}"


def test_a_refused_report_that_was_posted_afterwards(agent: Agent) -> None:
    """Seen with real agents on most runs: Claude Code refuses the first heredoc, the same report then goes through."""
    def play(refusal: str, *commands: str, **extra: object) -> str:
        agent.extra = denied(refusal)
        return agent.play(SWE, DONE, agent.tests, *[lambda c=c: agent.tests("", c, **extra) for c in commands]).status

    report = comment("## Implementation Report (part 1 of 2)")
    assert play(report, comment("## Implementation Report")) == "ok"
    assert play(report) == "blocked"  # never posted
    assert play(report, comment("## Backlog Capture")) == play(report, comment("## Implementation Report", 8)) == "blocked"
    failed = {"hook_event_name": "PostToolUseFailure", "error": "Exit code 1"}
    assert play(report, comment("## Implementation Report"), **failed) == "blocked"
    for other in (comment("## Implementation Report", end="; git push"), report.replace("I did", "x\nEOF\n)$(rm y)\nI did")):
        assert play(other, comment("## Implementation Report")) == "blocked"


def test_a_posted_report_is_not_a_test_run(agent: Agent) -> None:
    posted = lambda: agent.tests("", comment("## Implementation Report"))
    assert refused(agent.play(SWE, DONE, posted), "no test run was recorded")
    assert agent.play(SWE, DONE, agent.tests, posted).status == "ok"


@pytest.mark.parametrize(("role", "answer"), [(QA, "QA FAIL: Issue #7"), (QA, "QA CYCLE 3 FAIL: Issue #7"),
                                              ("product-manager", "REJECTED: Issue #7")])
def test_a_negative_verdict_is_finished_work_too(agent: Agent, role: str, answer: str) -> None:
    agent.extra = denied("ls .claude/review")
    assert agent.play(role, answer, agent.tests).status == "ok"


def test_the_pms_answer_is_finished_work_too(agent: Agent) -> None:
    agent.extra = denied("ls .claude/review")
    assert agent.play("product-manager", "ANSWERED: Issue #7 — 2 question(s).").status == "ok"


def test_unfinished_work_is_still_stopped_and_the_model_still_checked(agent: Agent) -> None:
    agent.extra = denied("ls | wc")
    assert agent.play("technical-writer", "I could not finish.").status == "blocked"
    agent.extra["modelUsage"] = {"claude-haiku-9": {}}
    assert agent.play("technical-writer", "DOCS DONE: Issue #7").status == "wrong_model"


def test_a_question_needs_no_proof_but_the_files_are_checked(agent: Agent) -> None:
    assert agent.play(SWE, "SWE BLOCKED: which rate?").status == "blocked"
    assert refused(agent.play(QA, "QA BLOCKED: x", lambda: agent.write("src/a.py", "A = 9\n")), "src/a.py")


def test_compiled_files_are_not_code(agent: Agent) -> None:
    late = lambda: agent.write("src/__pycache__/a.cpython-312.pyc", "x")
    assert agent.play(SWE, DONE, lambda: agent.write("src/a.py", "A = 2\n"), agent.tests, late).status == "ok"


def test_the_file_trackers_number_is_the_same_task(project: Path) -> None:
    """Seen with real agents: with issue-001, the tests of issue_1.py were not found, so not required either."""
    assert Gate.start(QA, project, "issue-001").issue == Gate.start(QA, project, "issue-1").issue == "1"
    assert Gate.start(QA, project, "issue-100").issue == "100"
