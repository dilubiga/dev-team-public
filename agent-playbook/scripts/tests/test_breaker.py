"""A task that goes round in circles is stopped, before anything is spent, and only that task."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

PLAYBOOK = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PLAYBOOK / "scripts"))

import breaker
import run_headless
from breaker import Breaker
from run_headless import RunConfig, RunRecord, run

SWE, QA, PM = "software-engineer", "tester", "product-manager"
ERROR = {"subtype": "error_max_turns"}


class Task:
    """Runs roles on a task with a fake claude; the evidence check is another test's subject."""

    def __init__(self, root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.root, self.launched = root, 0
        self.data: dict = {}
        self.stderr = ""
        monkeypatch.setattr(run_headless.subprocess, "run", self.claude)
        monkeypatch.setattr(run_headless, "open_gate", lambda _cfg, _cwd: None)
        monkeypatch.chdir(root)

    def claude(self, cmd: list[str], **_: object) -> subprocess.CompletedProcess:
        self.launched += 1
        data = {"type": "result", "subtype": "success", "result": "done", "modelUsage": {"claude-sonnet-9": {}}}
        return subprocess.CompletedProcess(cmd, 0, json.dumps({**data, **self.data}), self.stderr)

    def play(self, role: str, answer: str = "done", label: str = "issue-7", **data: object) -> RunRecord:
        self.data = {"result": answer, **data}
        return run("go", RunConfig("sonnet", 5, 1.0, "default", role, label), self.root)[0]


@pytest.fixture
def task(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Task:
    return Task(tmp_path, monkeypatch)


def stopped(task: Task, role: str = SWE, label: str = "issue-7") -> bool:
    before = task.launched
    record = task.play(role, label=label)
    if record.status != "stopped":
        return False
    assert (record.exit_code, task.launched, record.cost_usd) == (6, before, 0.0)  # nothing was spent
    assert "breaker.py reset --label" in record.reasons[0]
    return True


def test_three_returns(task: Task) -> None:
    for answer in ("QA FAIL: Issue #7", "**QA FAIL: Issue #7**"):
        assert task.play(QA, answer).warnings == ()
        assert task.play(SWE, "SWE COMPLETE").status == "ok"
    third = task.play(PM, "REJECTED: Issue #7")
    assert (third.status, third.exit_code) == ("ok", 0) and "now stopped: sent back 3 times" in third.warnings[0]
    assert stopped(task, SWE) and stopped(task, f"dev-team:{QA}")


def test_acceptance_ends_the_count(task: Task) -> None:
    for role, answer in ((QA, "QA FAIL: x"), (QA, "QA FAIL: x"), (PM, "ACCEPTED: x"), (QA, "QA CYCLE 3 FAIL: x")):
        task.play(role, answer)
    assert not stopped(task)


def test_two_failures_in_a_row_of_the_same_role(task: Task) -> None:
    task.play(SWE, **ERROR)
    task.play(QA, **ERROR)
    task.play(PM)  # another role's success changes nothing
    assert "2 failed runs in a row of the software-engineer" in task.play(SWE, **ERROR).warnings[0]
    assert stopped(task, QA)


def test_a_success_clears_the_role(task: Task) -> None:
    for data in (ERROR, {}, ERROR):
        task.play(SWE, **data)
    assert not stopped(task)


@pytest.mark.parametrize("data", [{"permission_denials": [{"tool_name": "Bash"}]}, {"modelUsage": {"claude-opus-9": {}}},
                                  {"is_error": True}])
def test_what_counts_as_a_failure(task: Task, data: dict) -> None:
    task.play(SWE, **data)
    task.play(SWE, **data)
    assert stopped(task)


def test_finished_work_with_a_refused_command_is_not_a_failure(task: Task) -> None:
    """Seen with a real agent: groomed, then accepted hours later, each time with a refused command. The task was stopped."""
    denied = {"permission_denials": [{"tool_name": "Bash", "tool_input": {"command": "git push"}}]}
    for answer in ("GROOMED: Issue #7", "ACCEPTED: Issue #7"):
        assert task.play(PM, answer, **denied).exit_code == 3  # a human still looks at it
    assert not stopped(task, PM)
    for _ in range(3):
        task.play(QA, "QA FAIL: Issue #7", **denied)
    assert stopped(task, QA)  # what it said still counts


def test_a_handoff_without_evidence_counts(task: Task, monkeypatch: pytest.MonkeyPatch) -> None:
    class Refuses:
        journal = "x"

        @staticmethod
        def check(_answer: str, *, finished: bool) -> object:
            assert finished
            return type("V", (), {"reasons": ["no test run was recorded"], "warnings": []})

    monkeypatch.setattr(run_headless, "open_gate", lambda _cfg, _cwd: Refuses)
    assert task.play(SWE).status == "unproven"
    task.play(SWE)
    assert stopped(task)


def test_questions_and_runs_that_never_started_do_not_count(task: Task, monkeypatch: pytest.MonkeyPatch) -> None:
    for _ in range(3):
        assert task.play(PM, "PM BLOCKED: Waiting for human input").status == "blocked"
    assert not stopped(task, PM)

    def missing(*_: object, **__: object) -> None:
        raise FileNotFoundError("claude")

    monkeypatch.setattr(run_headless.subprocess, "run", missing)
    assert [task.play(SWE).status for _ in range(3)] == ["error"] * 3


def test_other_tasks_carry_on(task: Task) -> None:
    for _ in range(2):
        task.play(SWE, **ERROR)
    assert stopped(task) and not stopped(task, label="issue-8") and not stopped(task, label="issue 7")
    assert task.play(SWE, label="").status == "ok"  # no label: no task to follow
    assert task.play("my-agent").status == "ok"


def test_only_a_reset_restarts_it(task: Task, capsys: pytest.CaptureFixture[str]) -> None:
    for _ in range(2):
        task.play(SWE, label="issue 7/a", **ERROR)
    breaker.main(["status"])
    assert "issue 7/a: stopped, 2 failed runs" in capsys.readouterr().out
    assert breaker.main(["reset", "--label", "issue 7/a"]) == 0
    assert not stopped(task, label="issue 7/a")
    breaker.main(["status"])
    assert "0 task(s) stopped" in capsys.readouterr().out
    history = Breaker(task.root, "issue 7/a").file.read_text(encoding="utf-8")
    assert history.count('"failed"') == 2 and '"reset"' in history
    with pytest.raises(SystemExit):
        breaker.main(["reset", "--label", "issue-99"])


@pytest.mark.parametrize("line", ["{", "[]", '{"role": "x"}'])
def test_a_damaged_history_counts_as_stopped(task: Task, line: str) -> None:
    task.play(SWE)
    file = Breaker(task.root, "issue-7").file
    file.write_text(file.read_text(encoding="utf-8") + line + "\n", encoding="utf-8")
    assert stopped(task)
    breaker.main(["reset", "--label", "issue-7"])
    assert not stopped(task)


def test_agents_cannot_reset_or_edit_it() -> None:
    rules = json.loads((PLAYBOOK / "templates" / "settings.json.template").read_text(encoding="utf-8"))["permissions"]
    assert "Bash(*breaker.py*reset*)" in rules["ask"]  # refused in an unattended run
    assert "Edit(./.claude/breaker/**)" in rules["deny"]


def test_execute_leaves_the_task_and_goes_on() -> None:
    text = (PLAYBOOK / "skills" / "execute" / "SKILL.md").read_text(encoding="utf-8")
    assert "| 6 | The task is stopped" in text and "carry on with the others" in text


def test_an_untrusted_folder_is_not_the_fault_of_the_task(task: Task) -> None:
    task.stderr = "Ignoring 70 permissions.allow entries: this workspace has not been trusted."
    for _ in range(3):
        record = task.play(SWE, permission_denials=[{"tool_name": "Bash"}])
        assert record.status == "blocked" and "accepts the trust prompt" in record.reasons[0]
    ok = task.play(SWE)
    assert ok.status == "ok" and "not trusted" in ok.warnings[0]
    assert not stopped(task)
    for _ in range(2):  # nothing was refused: the folder explains nothing
        assert "not trusted" in task.play(SWE, **ERROR).warnings[0]
    assert stopped(task)


def test_the_file_trackers_number_is_the_same_task(tmp_path: Path) -> None:
    assert Breaker(tmp_path, "issue-007").file == Breaker(tmp_path, "issue-7").file
    assert Breaker(tmp_path, "issue-70").file != Breaker(tmp_path, "issue-7").file
