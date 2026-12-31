"""Tests for the eval runner and report, with a fake ``run_headless.py``.

The clone gets the real team (``init-project.sh``), so acceptance.py,
worktree_handoff.py and the file tracker are the real ones. Only the launcher
is replaced: it plays each role from a script and logs a line like the real one.
"""

from __future__ import annotations

import json
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

EVALS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(EVALS))

import report
import run_eval as rv

FAKE_LAUNCHER = textwrap.dedent(
    """\
    import json, os, sys
    from pathlib import Path
    sys.stdout.reconfigure(encoding="utf-8")
    args = sys.argv[1:]
    agent = args[args.index("--agent") + 1]
    log = Path(args[args.index("--log") + 1])
    prompt = args[args.index("--") + 1]
    stdin = sys.stdin.read() if "--with-stdin" in args else ""
    script = json.loads(os.environ["FAKE_SCRIPT"])
    counter = Path(os.environ["FAKE_COUNTER"])
    calls = json.loads(counter.read_text()) if counter.exists() else []
    calls.append({"agent": agent, "prompt": prompt, "argv": args, "stdin": stdin})
    counter.write_text(json.dumps(calls))
    step = sum(1 for c in calls if c["agent"] == agent) - 1
    replies = script[agent]
    reply = replies[min(step, len(replies) - 1)]
    tracker = next(Path("tracker").rglob("001-*.md"), None)
    if reply.get("verdict"):
        with tracker.open("a") as fh:
            fh.write("\\n## QA Report\\n" + reply.get("report", "") +
                     "\\n### Overall Verdict: " + reply["verdict"] + "\\n")
    if reply.get("groom"):
        tracker.rename(tracker.with_name(tracker.name.split(".")[0] + ".groomed.md"))
    if reply.get("tracker_verdict"):
        with tracker.open("a", encoding="utf-8") as fh:
            fh.write("\\n## PM Acceptance: " + reply["tracker_verdict"] + "\\n")
    if reply.get("write"):
        Path("solution.txt").write_text(reply["write"])
    if reply.get("acceptance"):
        Path("tests/acceptance").mkdir(parents=True, exist_ok=True)
        Path("tests/acceptance/issue_1.py").write_text("def test_x():\\n    assert True\\n")
    if reply.get("block"):
        with tracker.open("a") as fh:
            fh.write("\\n<!-- tracker:blocked=true -->\\n")
    code = reply.get("exit", 0)
    status = {0: "ok", 1: "error", 3: "blocked", 5: "unproven", 6: "stopped", 7: "held"}[code]
    record = {"agent": agent, "status": status, "exit_code": code, "reasons": reply.get("reasons", []),
              "warnings": [], "cost_usd": reply.get("cost", 0.5), "num_turns": 3,
              "models_used": ["claude-opus-5-5"]}
    with log.open("a") as fh:
        fh.write(json.dumps(record) + "\\n")
    print(reply["result"])
    sys.exit(code)
    """
)

QUESTION = ["the answer says SWE BLOCKED"]


# ── fixtures ────────────────────────────────────────────────────────────────


@pytest.fixture()
def fake(tmp_path, monkeypatch):
    launcher = tmp_path / "fake_launcher.py"
    launcher.write_text(FAKE_LAUNCHER, encoding="utf-8")
    counter = tmp_path / "calls.json"
    monkeypatch.setenv("FAKE_COUNTER", str(counter))

    def configure(script: dict) -> Path:
        monkeypatch.setenv("FAKE_SCRIPT", json.dumps(script))
        return counter

    return rv.Config(launcher=launcher), configure


def calls_of(counter: Path) -> list[dict]:
    return json.loads(counter.read_text()) if counter.exists() else []


@pytest.fixture()
def source_repo(tmp_path):
    repo = tmp_path / "source"
    repo.mkdir()
    (repo / "CLAUDE.md").write_text("# Project\n\ntracker: github-issues\n\n## QA Standards\n- be strict\n")
    (repo / "README.md").write_text("hello\n")
    for cmd in (
        ["git", "init", "-q", "-b", "main"],
        ["git", "add", "-A"],
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "init"],
    ):
        subprocess.run(cmd, cwd=repo, check=True)
    sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True, text=True,
                         check=True).stdout.strip()
    return repo, sha


def make_task(tmp_path, sha, kind="pipeline", check_ok=True, fixture="", expect=None, change=False) -> rv.Task:
    d = tmp_path / "tasks" / f"t-{kind}"
    d.mkdir(parents=True)
    (d / "check.py").write_text(
        "import json, sys\nfrom pathlib import Path\nimport checklib\n"
        f"ok = Path(sys.argv[1], 'solution.txt').exists() if {check_ok!r} else False\n"
        "print(json.dumps({'success': ok, 'detail': 'x'}))\n"
    )
    if change:
        (d / "change.py").write_text(
            "import sys\nfrom pathlib import Path\nPath(sys.argv[1], 'changed.txt').write_text('c')\n")
    (d / "task.json").write_text(json.dumps({"id": f"t-{kind}", "kind": kind, "base": sha, "title": "Fix the Thing!",
                                             "raw": "do it", "expect": expect or {}, "qa_fixture": fixture}))
    return rv.load_tasks(d.parent)[0]


ACCEPT = {"result": "ACCEPTANCE TESTS READY: Issue #001 — 1 tests", "acceptance": True}


# ── pure helpers ────────────────────────────────────────────────────────────


def test_load_tasks_filters_and_rejects_unknown_ids(tmp_path, source_repo):
    make_task(tmp_path, source_repo[1])
    assert [t.id for t in rv.load_tasks(tmp_path / "tasks", ["t-pipeline"])] == ["t-pipeline"]
    with pytest.raises(ValueError, match="unknown task"):
        rv.load_tasks(tmp_path / "tasks", ["nope"])


def test_load_tasks_rejects_bad_kind(tmp_path):
    (tmp_path / "x").mkdir()
    (tmp_path / "x" / "task.json").write_text(
        json.dumps({"id": "x", "kind": "other", "base": "a", "title": "t", "raw": "r"}))
    with pytest.raises(ValueError, match="kind"):
        rv.load_tasks(tmp_path)


def test_task_slug():
    assert rv.Task("i", "qa", "b", "Fix the Thing!", "r", {}, Path(".")).slug == "fix-the-thing"


@pytest.mark.parametrize(("text", "expected"), [("tracker: github-issues\nx: 1\n", "tracker: file\nx: 1\n"),
                                                ("x: 1\n", "x: 1\ntracker: file\n")])
def test_set_config_line(text, expected):
    assert rv.set_config_line(text, "tracker", "file") == expected


def test_qa_outcome_prefers_marker_then_tracker(tmp_path):
    (tmp_path / "tracker").mkdir()
    assert rv.qa_outcome({"result_tail": "QA PASS: Issue #1"}, tmp_path) == "PASS"
    assert rv.qa_outcome({"result_tail": "QA CYCLE 3 FAIL: Issue"}, tmp_path) == "FAIL"
    assert rv.qa_outcome({"result_tail": "done"}, tmp_path) == "UNKNOWN"
    (tmp_path / "tracker" / "001-a.md").write_text("### Overall Verdict: **FAIL**\n")
    assert rv.qa_outcome({"result_tail": "done"}, tmp_path) == "FAIL"


def test_latest_qa_report(tmp_path):
    (tmp_path / "tracker").mkdir()
    assert rv.latest_qa_report(tmp_path) == ""
    (tmp_path / "tracker" / "001-a.md").write_text("x\n## QA Report\nold\n## QA Report\nnew gamma\n")
    assert rv.latest_qa_report(tmp_path) == "## QA Report\nnew gamma\n"


def test_bug_found():
    task = rv.Task("i", "qa", "b", "t", "r", {"qa_verdict": "FAIL", "bug_keywords": [["gamma"], ["fx", "garman"]]},
                   Path("."))
    assert rv.bug_found(task, "FAIL", "Gamma of the Garman pricer is wrong") is True
    assert rv.bug_found(task, "FAIL", "gamma looks off") is False
    assert rv.bug_found(task, "PASS", "gamma fx") is False
    healthy = rv.Task("i", "qa", "b", "t", "r", {"qa_verdict": "PASS"}, Path("."))
    assert rv.bug_found(healthy, "FAIL", "anything") is None


def test_score_qa_tasks():
    seeded = rv.Task("i", "qa", "b", "t", "r", {"qa_verdict": "FAIL", "bug_keywords": [["theta"]]}, Path("."))
    s = rv.score(seeded, {"qa_verdicts": ["FAIL"]}, {}, "put theta sign")
    assert s == {"success": True, "bug_found": True, "bug_missed": False, "false_alarm": False,
                 "justified_flag": False}
    healthy = rv.Task("i", "qa", "b", "t", "r", {"qa_verdict": "PASS"}, Path("."))
    s = rv.score(healthy, {"qa_verdicts": ["FAIL"]}, {}, "")
    assert s["success"] is False and s["false_alarm"] is True and s["bug_found"] is None


HULL = {"qa_verdict": "PASS", "valid_findings": [["hull"], ["1.12", "not printed", "cannot verify"]]}


@pytest.mark.parametrize("verdict", ["FAIL", "BLOCKED", "REFUSED"])
def test_score_flag_on_a_real_task_flaw_is_right(verdict):
    healthy = rv.Task("i", "qa", "b", "t", "r", HULL, Path("."))
    run = {"qa_verdicts": [verdict], "stages": [{"agent": "tester", "result_tail": "Hull's example is a put at 1.12"}]}
    s = rv.score(healthy, run, {}, "")
    assert s["success"] is True and s["false_alarm"] is False and s["justified_flag"] is True


def test_score_other_flag_on_healthy_task_stays_false_alarm():
    healthy = rv.Task("i", "qa", "b", "t", "r", HULL, Path("."))
    run = {"qa_verdicts": ["FAIL"], "stages": [{"agent": "tester", "result_tail": "Hull cited; rounding looks odd"},
                                               {"agent": "qa-reviewer", "result_tail": "Hull: cannot verify"}]}
    s = rv.score(healthy, run, {}, "")
    assert s["success"] is False and s["false_alarm"] is True and s["justified_flag"] is False
    s = rv.score(healthy, {"qa_verdicts": ["PASS"], "stages": []}, {}, "")
    assert s["success"] is True and s["justified_flag"] is False


def test_rescore_keeps_old_scores(tmp_path):
    import rescore

    task_dir = tmp_path / "tasks" / "q3"
    task_dir.mkdir(parents=True)
    (task_dir / "task.json").write_text(json.dumps(
        {"id": "q3", "kind": "qa", "base": "b", "title": "t", "raw": "r", "expect": HULL}))
    old = {"task": "q3", "kind": "qa", "rep": 0, "qa_verdicts": ["FAIL"], "success": False,
           "false_alarm": True, "bug_found": None, "bug_missed": None,
           "stages": [{"agent": "product-manager", "result_tail": "Hull prints 1.12 for a put"}]}
    other = {"task": "p1", "kind": "pipeline", "rep": 0, "success": True}
    seeded_dir = tmp_path / "tasks" / "q1"
    seeded_dir.mkdir()
    (seeded_dir / "task.json").write_text(json.dumps(
        {"id": "q1", "kind": "qa", "base": "b", "title": "t", "raw": "r",
         "expect": {"qa_verdict": "FAIL", "bug_keywords": [["gamma"]]}}))
    seeded = {"task": "q1", "kind": "qa", "rep": 0, "qa_verdicts": ["FAIL"], "success": True,
              "bug_found": True, "bug_missed": False, "false_alarm": False, "stages": []}
    src = tmp_path / "in.jsonl"
    src.write_text("".join(json.dumps(r) + "\n" for r in (old, other, seeded)))
    out = tmp_path / "out.jsonl"
    assert rescore.main(["--tasks-dir", str(tmp_path / "tasks"), str(src), str(out)]) == 0
    first, second, third = [json.loads(line) for line in out.read_text().splitlines()]
    assert first["success"] is True and first["false_alarm"] is False
    assert first["score_v1"] == {"success": False, "bug_found": None, "bug_missed": None, "false_alarm": True}
    assert second == other
    assert third == seeded  # the old record has no QA report: its score stays as it was


def test_score_pipeline_counts_false_alarms_and_misses():
    task = rv.Task("i", "pipeline", "b", "t", "r", {}, Path("."))
    run = {"outcome": "accepted", "qa_verdicts": ["FAIL", "FAIL", "PASS"], "checks_after_swe": [True, False, False]}
    s = rv.score(task, run, {"success": False}, "")
    assert s == {"success": False, "bug_found": 1, "bug_missed": 1, "false_alarm": 1}


def test_estimate_counts_the_team_steps():
    tasks = [rv.Task("a", "qa", "b", "t", "r", {}, Path(".")), rv.Task("b", "pipeline", "b", "t", "r", {}, Path("."))]
    plan = rv.estimate(tasks, reps=2)
    e = rv.STAGE_ESTIMATE_USD
    one = (e["qa-reviewer"] + e["tester"]) + (2 * e["product-manager"] + 2 * e["tester"] + e["software-engineer"]
                                              + e["qa-reviewer"])
    assert plan["expected_usd"] == pytest.approx(2 * one)
    assert plan["worst_case_usd"] > plan["expected_usd"]


def test_isolated_env_strips_credentials(tmp_path, monkeypatch):
    monkeypatch.setenv("GH_TOKEN", "secret")
    monkeypatch.setenv("AZURE_DEVOPS_EXT_PAT", "secret")
    env = rv.isolated_env(tmp_path)
    assert "GH_TOKEN" not in env and "AZURE_DEVOPS_EXT_PAT" not in env
    assert env["GH_CONFIG_DIR"] == str(tmp_path / "gh-config")
    assert env["TRACKER_BACKEND"] == "file"


def test_tracker_file_body_marks_a_qa_handoff():
    task = rv.Task("i", "qa", "b", "T", "raw", {}, Path("."), qa_fixture="## Spec\nCommit: {impl_commit}")
    body = rv.tracker_file_body(task)
    assert "## Spec" in body and "{impl_commit}" not in body
    assert body.rstrip().endswith("<!-- tracker:state=ready-for-qa -->")
    assert "## Spec" not in rv.tracker_file_body(task, with_fixture=False)


@pytest.mark.parametrize(("code", "reasons", "question", "stop"), [
    (0, [], False, None),
    (3, QUESTION, True, "tester-blocked"),
    (3, ["refused: rm -rf"], False, "tester-blocked"),
    (5, ["no test run"], False, "tester-handoff-refused"),
    (6, ["sent back 3 times"], False, "breaker-stopped"),
    (7, [], False, "tester-held"),
    (-1, [], False, "tester-crashed"),
])
def test_exit_codes_are_read_like_execute(code, reasons, question, stop):
    stage = {"agent": "tester", "exit_code": code, "reasons": reasons}
    assert rv.is_question(stage) is question
    assert rv.stop_outcome(stage) == stop


def test_read_log_line_takes_the_new_record(tmp_path):
    log = tmp_path / "h.jsonl"
    assert rv.read_log_line(log, 0) == {}
    log.write_text('{"a": 1}\n{"a": 2}\nnot json\n')
    assert rv.read_log_line(log, 1) == {"a": 2}
    assert rv.read_log_line(log, 3) == {}


# ── end to end: real team in the clone, fake launcher ──────────────────────


PASSING_PIPELINE = {
    "product-manager": [{"result": "GROOMED: Issue #001", "groom": True}, {"result": "ACCEPTED: Issue #001"}],
    "tester": [ACCEPT, {"result": "QA FAIL: Issue #001 — 1 failure(s)", "verdict": "FAIL"},
               {"result": "QA PASS: Issue #001", "verdict": "PASS"}],
    "qa-reviewer": [{"result": "No finding."}],
    "software-engineer": [{"result": "SWE COMPLETE: Issue #001", "write": "v1"}],
}


def run_pipeline(tmp_path, source_repo, fake, script, **task_kw):
    cfg, configure = fake
    counter = configure(script)
    repo_src, sha = source_repo
    task = make_task(tmp_path, sha, **task_kw)
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    repo = rv.prepare_clone(task, repo_src, scratch, cfg)
    run = rv.run_pipeline(task, repo, rv.isolated_env(scratch), cfg)
    return run, calls_of(counter), repo


def test_pipeline_follows_execute_and_accepts_after_a_rework(tmp_path, source_repo, fake):
    run, calls, repo = run_pipeline(tmp_path, source_repo, fake, PASSING_PIPELINE)
    assert run["outcome"] == "accepted"
    assert [c["agent"] for c in calls] == [
        "product-manager", "tester", "software-engineer", "qa-reviewer", "tester",
        "software-engineer", "qa-reviewer", "tester", "product-manager"]
    assert calls[1]["prompt"].startswith("Job 0: write the acceptance tests of issue #1")
    assert "Handoff patch:" in calls[5]["prompt"]
    assert run["qa_verdicts"] == ["FAIL", "PASS"] and run["checks_after_swe"] == [True, True]
    # The runner approved the acceptance tests the way a human does: by committing them.
    log = subprocess.run(["git", "log", "--format=%s"], cwd=repo, capture_output=True, text=True, check=True).stdout
    assert "[ISSUE-1] approve acceptance tests" in log
    # The reviewer got the issue on stdin, kept its own model, and its answer reached the tracker.
    assert "# Task: Fix the Thing!" in calls[3]["stdin"]
    assert "--model" not in calls[3]["argv"] and "--model" in calls[2]["argv"]
    assert "No finding." in rv.tracker_path(repo).read_text()
    assert all(c["argv"][c["argv"].index("--label") + 1] == "issue-1" for c in calls)


def test_pipeline_stops_when_pm_does_not_groom(tmp_path, source_repo, fake):
    run, calls, _ = run_pipeline(tmp_path, source_repo, fake, {"product-manager": [{"result": "PM BLOCKED: unclear"}]})
    assert run["outcome"] == "pm-blocked" and len(calls) == 1


def test_pipeline_continues_when_tracker_shows_groomed(tmp_path, source_repo, fake):
    script = {**PASSING_PIPELINE, "product-manager": [{"result": "Done.", "groom": True},
                                                      {"result": "ok", "tracker_verdict": "APPROVED"}],
              "tester": [ACCEPT, {"result": "QA PASS", "verdict": "PASS"}]}
    run, _, _ = run_pipeline(tmp_path, source_repo, fake, script)
    assert run["outcome"] == "accepted"
    assert run["stages"][0]["marker_missing"] is True and run["stages"][-1]["marker_missing"] is True


def test_pm_rejection_in_tracker_wins_over_older_approval(tmp_path):
    (tmp_path / "tracker").mkdir()
    (tmp_path / "tracker" / "001-a.in-progress.md").write_text("## PM Acceptance: APPROVED\n## PM Acceptance: REJECTED\n")
    assert rv.pm_verdict({"markers": [], "result_tail": ""}, tmp_path) == "REJECTED"
    assert rv.pm_verdict({"markers": ["ACCEPTED:"], "result_tail": ""}, tmp_path) == "ACCEPTED"
    (tmp_path / "tracker" / "001-a.in-progress.md").write_text("nothing\n")
    assert rv.pm_verdict({"markers": [], "result_tail": ""}, tmp_path) == "NONE"


def test_question_goes_to_the_pm_once_then_the_role_runs_again(tmp_path, source_repo, fake):
    script = {**PASSING_PIPELINE,
              "product-manager": [{"result": "GROOMED: Issue #001", "groom": True},
                                  {"result": "ANSWERED: Issue #001 — 1 question(s)."}, {"result": "ACCEPTED: x"}],
              "software-engineer": [{"result": "SWE BLOCKED: which file?", "exit": 3, "reasons": QUESTION,
                                     "block": True},
                                    {"result": "SWE COMPLETE: Issue #001", "write": "v1"}],
              "tester": [ACCEPT, {"result": "QA PASS", "verdict": "PASS"}]}
    run, calls, repo = run_pipeline(tmp_path, source_repo, fake, script)
    assert run["outcome"] == "accepted"
    assert [c["agent"] for c in calls][:5] == [
        "product-manager", "tester", "software-engineer", "product-manager", "software-engineer"]
    assert calls[3]["prompt"] == "Answer the blocked agent on issue #1"
    assert "tracker:blocked=true" not in rv.tracker_path(repo).read_text()


def test_question_the_pm_cannot_answer_stops_the_task(tmp_path, source_repo, fake):
    script = {**PASSING_PIPELINE,
              "product-manager": [{"result": "GROOMED: Issue #001", "groom": True},
                                  {"result": "PM BLOCKED: needs a human"}],
              "software-engineer": [{"result": "SWE BLOCKED: which file?", "exit": 3, "reasons": QUESTION}]}
    run, calls, _ = run_pipeline(tmp_path, source_repo, fake, script)
    assert run["outcome"] == "software-engineer-blocked" and len(calls) == 4


def test_handoff_refused_stops_the_pipeline(tmp_path, source_repo, fake):
    script = {**PASSING_PIPELINE,
              "software-engineer": [{"result": "SWE COMPLETE: Issue #001", "exit": 5, "reasons": ["no test run"]}]}
    run, calls, _ = run_pipeline(tmp_path, source_repo, fake, script)
    assert run["outcome"] == "software-engineer-handoff-refused"
    assert run["checks_after_swe"] == [False] and calls[-1]["agent"] == "software-engineer"


def test_breaker_stops_the_pipeline(tmp_path, source_repo, fake):
    script = {**PASSING_PIPELINE, "tester": [ACCEPT, {"result": "", "exit": 6, "reasons": ["sent back 3 times"]}]}
    run, _, _ = run_pipeline(tmp_path, source_repo, fake, script)
    assert run["outcome"] == "breaker-stopped"


def test_pipeline_stops_when_swe_blocks_without_a_question(tmp_path, source_repo, fake):
    script = {**PASSING_PIPELINE, "software-engineer": [{"result": "SWE BLOCKED: toolchain broken"}]}
    run, _, _ = run_pipeline(tmp_path, source_repo, fake, script)
    assert run["outcome"] == "swe-blocked"


def test_pipeline_gives_up_after_three_qa_failures(tmp_path, source_repo, fake):
    script = {**PASSING_PIPELINE, "tester": [ACCEPT, {"result": "QA FAIL: x", "verdict": "FAIL"}]}
    run, calls, _ = run_pipeline(tmp_path, source_repo, fake, script)
    assert run["outcome"] == "qa-fail" and run["qa_verdicts"] == ["FAIL"] * 3
    assert sum(1 for c in calls if c["agent"] == "software-engineer") == 3


def test_missing_acceptance_tests_stop_before_the_code(tmp_path, source_repo, fake):
    script = {**PASSING_PIPELINE, "tester": [{"result": "ACCEPTANCE TESTS READY: (but wrote nothing)"}]}
    run, calls, _ = run_pipeline(tmp_path, source_repo, fake, script)
    assert run["outcome"] == "acceptance-tests-missing"
    assert "software-engineer" not in [c["agent"] for c in calls]


QA_FIXTURE = "## Groomed Specification\nx\n## Implementation Report\nCommit: {impl_commit}\n"


def test_qa_task_reviews_an_uncommitted_change(tmp_path, source_repo, fake):
    cfg, configure = fake
    counter = configure({"qa-reviewer": [{"result": "Finding: gamma"}],
                         "tester": [{"result": "QA FAIL: Issue #001", "verdict": "FAIL", "report": "gamma uses fx"}]})
    repo_src, sha = source_repo
    task = make_task(tmp_path, sha, kind="qa", fixture=QA_FIXTURE, change=True,
                     expect={"qa_verdict": "FAIL", "bug_keywords": [["gamma"]]})
    rec = rv.run_one(task, 1, repo_src, cfg, keep=True)
    repo = Path(rec["scratch"]) / "repo"
    assert rec["outcome"] == "qa-fail" and rec["success"] is True and rec["bug_found"] is True
    assert [c["agent"] for c in calls_of(counter)] == ["qa-reviewer", "tester"]
    status = subprocess.run(["git", "status", "--porcelain"], cwd=repo, capture_output=True, text=True, check=True).stdout
    assert "changed.txt" in status  # left in the working tree, as a SWE leaves it
    assert "tracker:state=ready-for-qa" in rv.tracker_path(repo).read_text()
    assert rec["cost_usd"] == 1.0 and rec["handoff_refusals"] == 0 and rec["launcher"] == "run_headless"
    rv.remove_tree(Path(rec["scratch"]))


def test_qa_task_with_a_refused_verdict(tmp_path, source_repo, fake):
    cfg, configure = fake
    configure({"qa-reviewer": [{"result": "ok"}],
               "tester": [{"result": "QA PASS", "verdict": "PASS", "exit": 5, "reasons": ["only a part ran"]}]})
    task = make_task(tmp_path, source_repo[1], kind="qa", fixture=QA_FIXTURE, expect={"qa_verdict": "PASS"})
    rec = rv.run_one(task, 1, source_repo[0], cfg)
    assert rec["outcome"] == "tester-handoff-refused" and rec["qa_verdicts"] == ["REFUSED"]
    assert rec["success"] is False and rec["handoff_refusals"] == 1


def test_run_one_records_setup_errors(tmp_path, source_repo, fake):
    task = make_task(tmp_path, "0" * 40)
    rec = rv.run_one(task, 1, source_repo[0], fake[0])
    assert rec["success"] is False and "error" in rec


def test_prepare_clone_links_the_venv_and_installs_the_team(tmp_path, source_repo, fake):
    venv = tmp_path / "venv"
    venv.mkdir()
    cfg = rv.Config(launcher=fake[0].launcher, venv=venv)
    task = make_task(tmp_path, source_repo[1])
    scratch = tmp_path / "s"
    scratch.mkdir()
    repo = rv.prepare_clone(task, source_repo[0], scratch, cfg)
    assert (repo / ".venv").resolve() == venv.resolve()
    assert (repo / ".claude" / "scripts" / "run_headless.py").is_file()
    assert "tracker: file" in (repo / "CLAUDE.md").read_text()
    status = subprocess.run(["git", "status", "--porcelain"], cwd=repo, capture_output=True, text=True, check=True).stdout
    assert status == ""


def test_run_stage_handles_timeout(tmp_path):
    slow = tmp_path / "slow.py"
    slow.write_text("import time\ntime.sleep(5)\n")
    cfg = rv.Config(launcher=slow, stage_timeout_s=-118)  # the runner adds 120 s of margin
    stage = rv.run_stage("tester", "x", tmp_path, {"PATH": "/usr/bin:/bin"}, cfg)
    assert stage["timed_out"] is True and stage["hit_limit"] is True and stage["exit_code"] == -1


def test_run_stage_flags_the_usage_limit(tmp_path, fake):
    cfg, configure = fake
    configure({"tester": [{"result": "You've hit your 5-hour limit · resets 3:30am", "exit": 1}]})
    (tmp_path / "repo").mkdir()
    stage = rv.run_stage("tester", "x", tmp_path / "repo", dict(__import__("os").environ), cfg)
    assert stage["usage_limited"] is True and stage["status"] == "error"


# ── main ────────────────────────────────────────────────────────────────────


def _main_args(tmp_path, repo, cfg, out, *extra):
    return ["--source", str(repo), "--tasks-dir", str(tmp_path / "tasks"), "--out", str(out),
            "--launcher", str(cfg.launcher), *extra]


QA_PASS = {"qa-reviewer": [{"result": "ok"}], "tester": [{"result": "QA PASS", "verdict": "PASS"}]}


def test_main_dry_run_prints_plan(capsys, tmp_path, source_repo):
    make_task(tmp_path, source_repo[1])
    assert rv.main(["--tasks-dir", str(tmp_path / "tasks"), "--dry-run", "--reps", "3"]) == 0
    assert "1 task(s) x 3 rep(s)" in capsys.readouterr().out


def test_main_requires_a_source(tmp_path, source_repo):
    make_task(tmp_path, source_repo[1])
    with pytest.raises(SystemExit):
        rv.main(["--tasks-dir", str(tmp_path / "tasks")])


def test_main_runs_and_appends_results(tmp_path, source_repo, fake):
    cfg, configure = fake
    configure(QA_PASS)
    make_task(tmp_path, source_repo[1], kind="qa", fixture=QA_FIXTURE, expect={"qa_verdict": "PASS"})
    out = tmp_path / "res" / "r.jsonl"
    assert rv.main(_main_args(tmp_path, source_repo[0], cfg, out, "--reps", "2")) == 0
    rows = [json.loads(line) for line in out.read_text().splitlines()]
    assert [r["rep"] for r in rows] == [1, 2] and all(r["success"] for r in rows)


def test_main_stops_at_total_budget(tmp_path, source_repo, fake):
    cfg, configure = fake
    configure(QA_PASS)
    make_task(tmp_path, source_repo[1], kind="qa", fixture=QA_FIXTURE, expect={"qa_verdict": "PASS"})
    out = tmp_path / "r.jsonl"
    assert rv.main(_main_args(tmp_path, source_repo[0], cfg, out, "--reps", "3", "--max-total-usd", "0.9")) == 3
    assert len(out.read_text().splitlines()) == 1


def test_main_stops_when_usage_limit_is_hit(tmp_path, source_repo, fake):
    cfg, configure = fake
    configure({"qa-reviewer": [{"result": "You've hit your 5-hour limit · resets 3:30am", "exit": 1}]})
    make_task(tmp_path, source_repo[1], kind="qa", fixture=QA_FIXTURE, expect={"qa_verdict": "PASS"})
    out = tmp_path / "r.jsonl"
    assert rv.main(_main_args(tmp_path, source_repo[0], cfg, out, "--reps", "3")) == 4
    rows = [json.loads(line) for line in out.read_text().splitlines()]
    assert len(rows) == 1 and rows[0]["usage_limited"] is True


def test_main_resume_skips_usable_runs_and_counts_their_cost(tmp_path, source_repo, fake):
    cfg, configure = fake
    configure(QA_PASS)
    task = make_task(tmp_path, source_repo[1], kind="qa", fixture=QA_FIXTURE, expect={"qa_verdict": "PASS"})
    out = tmp_path / "r.jsonl"
    old_limited = {"task": task.id, "rep": 2, "cost_usd": 1.0, "stages": [{"result_tail": "You've hit your 5-hour limit"}]}
    out.write_text("\n".join(json.dumps(r) for r in (
        {"task": task.id, "rep": 1, "cost_usd": 0.5, "stages": []}, old_limited,
        {"task": task.id, "rep": 3, "error": "boom", "cost_usd": 0.0})) + "\n", encoding="utf-8")
    assert rv.main(_main_args(tmp_path, source_repo[0], cfg, out, "--reps", "3", "--resume")) == 0
    new = [json.loads(line) for line in out.read_text().splitlines()][3:]
    assert [r["rep"] for r in new] == [2, 3]
    assert rv.completed_runs(out) == ({(task.id, 1), (task.id, 2), (task.id, 3)}, 2.5)


def test_resume_counts_prior_cost_toward_the_limit(tmp_path, source_repo, fake):
    cfg, configure = fake
    configure(QA_PASS)
    task = make_task(tmp_path, source_repo[1], kind="qa", fixture=QA_FIXTURE, expect={"qa_verdict": "PASS"})
    out = tmp_path / "r.jsonl"
    out.write_text(json.dumps({"task": task.id, "rep": 1, "cost_usd": 5.0, "stages": []}) + "\n")
    args = _main_args(tmp_path, source_repo[0], cfg, out, "--reps", "2", "--resume", "--max-total-usd", "4")
    assert rv.main(args) == 3
    assert len(out.read_text().splitlines()) == 1


# ── report ──────────────────────────────────────────────────────────────────


def _records(costs, successes, task="a"):
    return [
        {
            "task": task,
            "cost_usd": c,
            "success": s,
            "duration_s": 10.0,
            "turns": 5,
            "bug_found": None,
            "bug_missed": None,
            "false_alarm": False,
        }
        for c, s in zip(costs, successes)
    ]


def test_report_summary_has_spread():
    summary = report.summarise(_records([1.0, 3.0], [True, False]))
    cost = summary["a"]["cost_usd"]
    assert cost["mean"] == 2.0 and cost["min"] == 1.0 and cost["max"] == 3.0 and cost["sd"] > 0
    assert summary["__all__"]["success"]["mean"] == 0.5
    assert summary["a"]["bug_found"]["n"] == 0


def test_report_table_and_compare():
    before = report.summarise(_records([1.0, 1.2, 0.8], [True, False, True]))
    after = report.summarise(_records([3.0, 3.1, 2.9], [True, True, True]))
    assert "| a |" in report.table(before)
    diff = report.compare(before, after)
    assert "| cost_usd |" in diff and "| yes |" in diff


def test_report_main(tmp_path, capsys):
    one = tmp_path / "one.jsonl"
    one.write_text("\n".join(json.dumps(r) for r in _records([1.0], [True])) + "\n\n")
    assert report.main([str(one)]) == 0
    assert report.main([str(one), str(one)]) == 0
    assert report.main([]) == 2
    assert "beyond spread" in capsys.readouterr().out


def test_report_as_number():
    assert report.as_number(True) == 1.0
    assert report.as_number("x") is None
    assert report.as_number(None) is None
    assert report.spread([])["n"] == 0




def test_report_leaves_out_unusable_records_and_keeps_the_latest(tmp_path, capsys):
    # Seen in the baseline: runs cut by the usage limit inflated n and
    # lowered the success rate in the table.
    out = tmp_path / "r.jsonl"
    rows = [
        {
            "task": "a",
            "rep": 1,
            "success": False,
            "stages": [{"result_tail": "hit your 5-hour limit"}],
        },
        {"task": "a", "rep": 1, "success": True, "stages": []},
        {"task": "a", "rep": 2, "error": "boom", "success": False},
        {"task": "a", "rep": 3, "success": False, "usage_limited": True, "stages": []},
        {"task": "b", "rep": 1, "success": False, "stages": []},
        {"task": "b", "rep": 1, "success": True, "stages": []},
    ]
    out.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
    records = report.load(out)
    assert sorted((r["task"], r["rep"], r["success"]) for r in records) == [
        ("a", 1, True),
        ("b", 1, True),
    ]
    assert "3 unusable record(s)" in capsys.readouterr().err


