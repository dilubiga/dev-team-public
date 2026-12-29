"""One ticket through every state, on each backend, with stand-ins that refuse what gh and az refuse."""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
FAKE = Path(__file__).with_name("fake_boards.py")
PROJECT_ENV = {
    "file": "",
    "github-issues": """
export GH_OWNER=testowner GH_REPO=testrepo GH_PROJECT_NUMBER=1 GH_PROJECT_ID=PVT_1
export GH_FIELD_PIPELINE=FIELD_PIPELINE GH_FIELD_AGENT=FIELD_AGENT GH_FIELD_QA_CYCLE=FIELD_QA_CYCLE
export GH_PIPELINE_BACKLOG=Backlog GH_PIPELINE_DEVELOPMENT=Development GH_PIPELINE_QA=QA GH_PIPELINE_DONE=Done
export GH_PIPELINE_ACCEPTANCE=Acceptance GH_PIPELINE_DOCUMENTATION=Documentation GH_PIPELINE_BLOCKED=Blocked
export GH_AGENT_PM=PM GH_AGENT_SWE=SWE GH_AGENT_QA=QA GH_AGENT_TECHWRITER=TW GH_AGENT_HUMAN=Human
""",
    "azure-boards": "export AZ_ORG=testorg AZ_PROJECT='Test Project' AZ_REPO=testrepo\n",
}
COLUMNS = {  # what the board shows after each step of tracker-trial.sh
    "github-issues": ["Backlog", *["Development"] * 2, "QA", "Development", "QA", "Blocked", "Acceptance",
                      "Documentation", "Done"],
    "azure-boards": ["New", *["Active"] * 5, "New", "Resolved", "Resolved", "Closed"],
}


@pytest.fixture(params=PROJECT_ENV)
def project(request, tmp_path, monkeypatch) -> Path:
    tools = tmp_path / "bin"
    tools.mkdir()
    for name in ("gh", "az"):
        (tools / name).write_text(FAKE.read_text(encoding="utf-8"), encoding="utf-8", newline="\n")
        (tools / name).chmod(0o755)
    root = tmp_path / "project"
    (root / ".claude").mkdir(parents=True)
    (root / ".claude" / "project.env").write_text(PROJECT_ENV[request.param], encoding="utf-8", newline="\n")
    (root / "CLAUDE.md").write_text(f"tracker: {request.param}\n", encoding="utf-8")
    monkeypatch.setenv("PATH", f"{tools}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("FAKE_BOARDS", str(tmp_path / "boards.json"))
    for name in ("TRACKER_BACKEND", "TRACKER_FILE_ROOT", "DEV_TEAM_ROOT", "DEV_TEAM_PROJECT"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(root)
    return root


def tracker(script: str, code: int = 0) -> str:
    backend = Path("CLAUDE.md").read_text(encoding="utf-8").split()[1]
    done = subprocess.run(["bash", "-c", f'source .claude/project.env; source "{ROOT}/lib/tracker/tracker.sh"\n{script}'],
                          env={**os.environ, "TRACKER_BACKEND": backend}, capture_output=True, text=True,
                          encoding="utf-8")
    assert done.returncode == code, done.stdout + done.stderr
    return done.stdout


def create(title: str, state: str = "ready-for-dev", priority: str = "medium") -> str:
    return tracker(f"tracker_create_issue --title '{title}' --body b --type feature --priority {priority} "
                   f"--role swe --state {state}").strip()


def rows(flags: str = "") -> list[list[str]]:
    return [line.split("\t") for line in tracker(f"tracker_list_issues {flags}").splitlines()]


def test_the_trial_script_reads_every_step_back(project: Path) -> None:
    done = subprocess.run(["bash", str(ROOT / "scripts" / "tracker-trial.sh"), "--yes"], capture_output=True,
                          text=True, encoding="utf-8")
    assert done.returncode == 0, done.stdout + done.stderr
    assert "KO" not in done.stdout and "ERROR" not in done.stderr
    backend = (project / "CLAUDE.md").read_text(encoding="utf-8").split()[1]
    if backend in COLUMNS:
        shown = [line.split(": ")[1] for line in done.stdout.splitlines() if "board column" in line]
        assert shown == COLUMNS[backend]


def test_the_trial_asks_before_it_writes(project: Path) -> None:
    done = subprocess.run(["bash", str(ROOT / "scripts" / "tracker-trial.sh")], input="n\n", capture_output=True,
                          text=True, encoding="utf-8")
    assert done.returncode == 2 and "Nothing was done" in done.stdout
    assert rows() == []


def test_a_blocked_task_leaves_its_queue_until_it_is_unblocked(project: Path) -> None:
    first, second = create("first"), create("second")
    tracker(f"tracker_block_issue --id '{first}' --comment 'which one?'\ntracker_block_issue --id '{first}'")
    assert [r[0] for r in rows("--state ready-for-dev")] == [second]
    assert tracker("tracker_list_issues --state ready-for-dev --count").strip() == "1"
    assert [r[:3] for r in rows("--state blocked")] == [[first, "first", "blocked"]]
    # Blocked twice, the role to restore is still the one from before.
    tracker(f"tracker_unblock_issue --id '{first}' && tracker_transition --id '{first}' --to-state ready-for-dev")
    assert [r[0] for r in rows("--state ready-for-dev")] == [first, second]
    assert "ROLE:  swe" in tracker(f"tracker_view_issue --id '{first}'")
    assert rows("--state blocked") == []


def test_unblocking_restores_the_role_alone(project: Path) -> None:
    ticket = create("t", state="ready-for-qa")
    tracker(f"tracker_transition --id '{ticket}' --to-state ready-for-qa; tracker_block_issue --id '{ticket}'")
    assert "ROLE:  human" in tracker(f"tracker_view_issue --id '{ticket}'")
    tracker(f"tracker_unblock_issue --id '{ticket}'")
    assert "ROLE:  qa" in tracker(f"tracker_view_issue --id '{ticket}'")


def test_more_than_30_tasks_are_all_listed_most_urgent_first(project: Path) -> None:
    tracker("for i in $(seq 31); do tracker_create_issue --title \"t$i\" --body b --type feature --priority low "
            "--role swe --state ready-for-dev >/dev/null; done")
    urgent = create("urgent", priority="high")
    assert tracker("tracker_list_issues --state ready-for-dev --count").strip() == "32"
    assert rows("--state ready-for-dev")[0] == [urgent, "urgent", "ready-for-dev", rows()[0][3], "high"]
    assert [r[0] for r in rows("--priority high")] == [urgent]
    assert rows("--sort number")[-1][0] == urgent


def test_a_backlog_item_waits_for_its_promotion(project: Path) -> None:
    item = tracker("tracker_capture_backlog_item --title idea --body b").strip()
    assert [r[0] for r in rows("--state backlog")] == [item] and rows("--state needs-grooming") == []
    tracker(f"tracker_promote_backlog_item --id '{item}' --priority high")
    assert rows("--state needs-grooming")[0][0] == item
    assert "PRIORITY: high" in tracker(f"tracker_view_issue --id '{item}'")
    tracker(f"tracker_set_qa_cycle --id '{item}' --cycle 1; tracker_set_qa_cycle --id '{item}' --cycle 1")
    tracker(f"tracker_set_qa_cycle --id '{item}' --cycle 2")
    assert rows("--state needs-grooming")[0][0] == item
    tracker(f"tracker_transition --id '{item}' --to-state done")
    assert [r[2] for r in rows("--state done")] == ["done"] and rows("--state needs-grooming") == []


@pytest.mark.parametrize("call", [
    "view_issue --id 99", "view_issue_comments --id 99", "transition --id 99 --to-state in-progress",
    "block_issue --id 99", "unblock_issue --id 99", "close_issue --id 99", "set_qa_cycle --id 99 --cycle 1",
    "promote_backlog_item --id 99 --priority high", "comment_issue --id 99", "list_issues --state nonsense",
    "create_issue --title t --body b --type feature --priority high --role swe --state nonsense",
    "capture_backlog_item --title t", "view_issue", "transition --id 99",
])
def test_a_wrong_call_fails_and_says_so(project: Path, call: str) -> None:
    tracker(f"tracker_{call} 2>/dev/null", code=1)


def test_an_unreadable_work_item_keeps_its_tags(project: Path, monkeypatch, tmp_path) -> None:
    """An `az` that cannot answer once must not make the update erase the tags it did not see."""
    if "azure" not in (project / "CLAUDE.md").read_text(encoding="utf-8"):
        pytest.skip("Azure only")
    ticket = create("t")
    broken = tmp_path / "broken"
    broken.mkdir()
    real = tmp_path / "bin" / "az"
    (broken / "az").write_text(f'#!/usr/bin/env bash\n[[ "$3" == show ]] && exit 1\nexec "{real}" "$@"\n',
                               encoding="utf-8", newline="\n")
    (broken / "az").chmod(0o755)
    monkeypatch.setenv("PATH", f"{broken}{os.pathsep}{os.environ['PATH']}")
    tracker(f"tracker_transition --id '{ticket}' --to-state in-progress 2>/dev/null", code=1)
    boards = json.loads((tmp_path / "boards.json").read_text(encoding="utf-8"))
    assert "priority-medium" in boards["items"]["1"]["fields"]["System.Tags"]


@pytest.mark.parametrize(("text", "expected"), [
    ("## Priority\nhigh\n", "high"), ("## Priority\n\nLow\n", "low"), ("Priority: high\n", "high"),
    ("## Priority: low\n", "low"), ("## Priority\nhigh | medium | low\n", "medium"), ("nothing\n", "medium"),
])
def test_the_priority_of_a_task_file(tmp_path, monkeypatch, text: str, expected: str) -> None:
    (tmp_path / "tracker").mkdir()
    (tmp_path / "tracker" / "001-t.todo.md").write_text(f"# Task: t\n\n{text}", encoding="utf-8")
    (tmp_path / "CLAUDE.md").write_text("tracker: file\n", encoding="utf-8")
    (tmp_path / ".claude").mkdir()
    (tmp_path / ".claude" / "project.env").write_text("", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("TRACKER_FILE_ROOT", raising=False)
    assert rows()[0][4] == expected
    assert f"PRIORITY: {expected}" in tracker("tracker_view_issue --id 1")


CREATE = {"title": "t", "body": "b", "type": "feature", "priority": "high", "role": "swe", "state": "ready-for-dev"}


@pytest.mark.parametrize("wrong", ["type", "priority", "role"])
def test_a_board_refuses_a_word_it_does_not_know(project: Path, wrong: str) -> None:
    if "file" in (project / "CLAUDE.md").read_text(encoding="utf-8"):
        pytest.skip("the file tracker writes the word as it is")
    tracker("tracker_create_issue " + " ".join(f"--{k} {v}" for k, v in {**CREATE, wrong: "nonsense"}.items())
            + " 2>/dev/null", code=1)
    assert rows() == []
    if wrong != "type":
        tracker(f"tracker_list_issues --{wrong} nonsense 2>/dev/null", code=1)


def test_long_texts_come_from_a_file_and_searches_find_the_title(project: Path) -> None:
    (project / "spec.md").write_text("line one\n--not-a-flag\n", encoding="utf-8")
    tracker("tracker_create_issue --title 'Price the bond' --body-file spec.md --type feature --priority low "
            "--role swe --state in-progress")
    create("something else")
    assert "--not-a-flag" in tracker("tracker_view_issue --id 1")
    assert [r[1] for r in rows("--search bond")] == ["Price the bond"]
    tracker("tracker_comment_issue --id 1 --body-file absent.md 2>/dev/null", code=1)
    tracker("tracker_view_issue 1 2>/dev/null", code=2)


@pytest.mark.parametrize("call", ["list_issues", "view_issue --id 1", "view_issue_comments --id 1",
                                  "comment_issue --id 1 --body b", "transition --id 1 --to-state in-progress",
                                  "set_qa_cycle --id 1 --cycle 1", "block_issue --id 1", "close_issue --id 1",
                                  "unblock_issue --id 1 --to-role swe", "promote_backlog_item --id 1 --priority low",
                                  "capture_backlog_item --title t --body b",
                                  "create_issue " + " ".join(f"--{k} {v}" for k, v in CREATE.items())])
def test_a_service_that_refuses_everything_is_never_a_success(project: Path, call: str) -> None:
    if "file" in (project / "CLAUDE.md").read_text(encoding="utf-8"):
        pytest.skip("no service")
    create("t")
    # Refused: reads work, writes do not. Then nothing works, and last the project is not configured.
    writes = "gh() { case \"$2\" in view|item-list) command gh \"$@\" ;; *) return 1 ;; esac; }\n" \
             "az() { case \"$3\" in show) command az \"$@\" ;; *) return 1 ;; esac; }\n"
    if not call.startswith("view_issue"):
        tracker(f"{writes}tracker_{call} 2>/dev/null", code=1)
    tracker(f"gh() {{ return 1; }}; az() {{ return 1; }}\ntracker_{call} 2>/dev/null", code=1)
    tracker(f"unset GH_OWNER AZ_ORG\ntracker_{call} 2>/dev/null", code=2)
