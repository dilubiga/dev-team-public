"""Decide whether a role's "done" is backed by evidence. Used by run_headless.py.

The launcher decides, not the agent and not a Stop hook (which can only send the
agent back to work). Before the run it notes the state of the files; after it,
it checks:

    SWE COMPLETE, QA PASS   the last test run is green, the code has not changed
                            since, and the count given is the real one: the last
                            run's, or the whole suite's if it is green on that code
    QA PASS                 the whole suite ran, not only a part of it
                            as well as the task's acceptance tests, if it has some.
                            If only these were not run again after the last change,
                            the launcher runs them itself
    QA FAIL                 tests really ran
    ACCEPTANCE TESTS READY  the file is there, and it is the only change
    every team role         the files changed are in the role's write scope, and
                            only on-call made commits. Nobody else changes
                            tests/acceptance/: a human approved those tests

A `file:line` in the answer that does not exist is reported. Added `noqa`, `type: ignore`, `skip`, `xfail`... are reported
too, not refused.
Anything that prevents the check is a refusal: no journal, no proof.

Editing the checkout yourself during a run looks like the agent's work.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

HOOKS = Path(__file__).resolve().parents[1] / "hooks"  # same layout in the playbook and in .claude/
sys.path.insert(0, str(HOOKS))

from _hooklib import UnparseableCommand, simple_commands, split_redirects
from evidence_log import JOURNAL_VAR, counts, digest, fingerprint, git, head, report, snapshot
from guard_bash import GENERATED, PLATFORM_ROLES
from guard_write_scope import load_scope
from stop_pytest import project_python

__all__ = ["JOURNAL_VAR", "Gate", "Verdict"]

EVIDENCE_DIR = Path(".claude") / "evidence"
PROOF_ROLES = frozenset({"software-engineer", "tester"})
MARKERS = {
    "software-engineer": {"complete": re.compile(r"^\W*SWE COMPLETE\b", re.MULTILINE)},
    "tester": {"pass": re.compile(r"^\W*QA PASS\b", re.MULTILINE),
               "fail": re.compile(r"^\W*QA (?:CYCLE \d+ )?FAIL\b", re.MULTILINE),
               "ready": re.compile(r"^\W*ACCEPTANCE TESTS READY\b", re.MULTILINE)},
}
ACCEPTANCE = "tests/acceptance/"
ACCEPTANCE_TIMEOUT_S = 600
REFERENCE = re.compile(r"(?<![\w/.:\\-])((?:[\w.-]+/)*[\w-][\w.-]*\.(?:py|pyi|ipynb|md|toml|cfg|ini|json|ya?ml|sh|txt)):(\d+)")
CLAIM = re.compile(r"\bTests: (\d+) passed\b")
# Written by the team's own tools on behalf of any role.
TOOLING = ("tracker/", "logs/", ".claude/evidence/", ".claude/breaker/", ".claude/batch/", ".claude/handoff/", ".claude/review/", ".claude/worktrees/",
           ".claude/model-log.jsonl")
SUPPRESSION = re.compile(r"#\s*(?:noqa|type:\s*ignore|pyright:\s*ignore|pragma:\s*no cover)|"
                         r"\b(?:pytest\.(?:mark\.)?|unittest\.)(?:skip|skipif|skipIf|skipUnless|xfail|importorskip)\b")

# Commands that only read, whatever their options, except those of UNSAFE.
READERS = frozenset({"ls", "cat", "head", "tail", "wc", "cut", "sort", "tr", "grep", "egrep", "fgrep", "stat", "diff", "cmp", "file",
                     "basename", "dirname", "pwd", "echo", "printf", "true", "type", "jq", "nl", "column", "find"})
UNSAFE = re.compile(r"-(?:o.*|-output.*|exec.*|ok.*|delete|fprint.*|fls)")
GIT_READERS = frozenset({"status", "log", "show", "diff", "ls-files", "ls-tree", "grep", "blame", "rev-parse"})
SECRET = re.compile(r"\bsudo\b|\.env\b|\.ssh|\.aws|\.config/gh|\.netrc|credential|secret|token", re.IGNORECASE)

SECRET_VAR = re.compile(r"TOKEN|SECRET|PASSWORD|CREDENTIAL|API_KEY|_PAT$", re.IGNORECASE)


def only_reads(command: str) -> bool:
    """True if every part of `command` is known to read only, and it names no secret. In doubt, False."""
    if SECRET.search(command) or "$(" in command or "`" in command or "<(" in command:
        return False
    try:
        calls = list(simple_commands(command))
    except UnparseableCommand:
        return False
    for call in calls:
        (name, *args), targets = split_redirects(call)
        if any(t != "/dev/null" for t in targets):
            return False
        reads = (name in READERS or name.startswith(("tracker_view", "tracker_list"))
                 or (name == "git" and args[:1] and args[0] in GIT_READERS)
                 or (name == "gh" and args[:1] in (["issue"], ["pr"]) and args[1:2] in (["view"], ["list"]))
                 or (name == "sed" and len(args) > 1 and args[0] == "-n" and re.fullmatch(r"[\d,$]+p", args[1])
                     and not any(a.startswith("-") for a in args[2:])))
        if name == "sort" and any(a.startswith("-") and "o" in a for a in args):  # -o, -ro, --output: writes a file
            return False
        if not reads or (name not in ("grep", "egrep", "fgrep", "echo", "ls") and any(UNSAFE.fullmatch(a) for a in args)):
            return False
    return bool(calls)


@dataclass
class Verdict:
    """Why the handoff is refused, and what a human should look at."""

    reasons: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Gate:
    """State of one run, taken before the agent starts."""

    role: str
    root: Path
    journal: Path
    before: dict[str, str] | None  # None: no git repository yet
    commit: str
    started: int
    issue: str = ""  # number, from the label issue-N

    @classmethod
    def start(cls, role: str, root: Path, label: str = "") -> Gate:
        """Open a new journal and note the files' state.

        Raises:
            ValueError: If this role needs proof and the folder is not a git repository.
        """
        root = root.resolve()
        folder = root / EVIDENCE_DIR
        folder.mkdir(parents=True, exist_ok=True)
        (folder / ".gitignore").write_text("*\n", encoding="utf-8")
        is_repo = any((p / ".git").exists() for p in (root, *root.parents))
        if not is_repo and role in PROOF_ROLES:
            raise ValueError(f"{root} is not a git repository: changes to the code could not be checked")
        return cls(role, root, folder / f"{uuid.uuid4().hex}.jsonl", snapshot(root) if is_repo else None,
                   head(root) if is_repo else "", int(time.time()),
                   found.group(1) if (found := re.fullmatch(r"issue-0*(\d+)", label)) else "")

    def check(self, answer: str, *, finished: bool = True) -> Verdict:
        """The verdict on a run. ``finished=False``: the agent stopped to ask, only its files are checked."""
        verdict = Verdict()
        records = self.records()
        ready = self.role == "tester" and self.results(answer) == ["ready"]
        if not finished:
            pass
        elif ready:
            if not (self.root / ACCEPTANCE / f"issue_{self.issue}.py").is_file():
                verdict.reasons.append(f"{ACCEPTANCE}issue_{self.issue or 'N'}.py does not exist")
        elif self.role in PROOF_ROLES:
            reasons = self.proof(answer, records)
            if reasons == [self.not_green()] and not self.acceptance_runs(records):
                records.append(self.run_acceptance(Path(records[-1]["root"])))
                verdict.warnings.append(f"the launcher ran {self.own} itself, on the final code: {records[-1]['passed']} passed, "
                                        f"{records[-1]['failed'] + records[-1]['errors']} failed")
                reasons = self.proof(answer, records)
            verdict.reasons += reasons
        if self.before is None:
            verdict.warnings.append("there was no git repository at the start: the changed files were not checked")
            return verdict
        self.check_files(verdict, self.root, self.before, ready)
        for copy in sorted({r["root"] for r in records if "root" in r} - {str(self.root)}):
            if Path(copy).is_dir():
                self.check_files(verdict, Path(copy), {}, ready)
        copies = [Path(r["root"]) for r in records if "root" in r and Path(r["root"]).is_dir()]
        verdict.warnings += self.bad_references(answer, [self.root, *copies])
        return verdict

    def results(self, answer: str) -> list[str]:
        """Names of the result markers in the answer."""
        return [name for name, marker in MARKERS[self.role].items() if marker.search(answer)]

    @staticmethod
    def bad_references(answer: str, roots: list[Path]) -> list[str]:
        """`file:line` references of the answer that lead nowhere."""
        cited = sorted(set(REFERENCE.findall(answer)))
        if not cited:
            return []
        bad = []
        files = {root: [f for f in git(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard").split("\0") if f]
                 for root in set(roots)}
        for name, line in cited:
            lengths = []
            for root, known in files.items():
                for found in (f for f in known if f == name or f.endswith("/" + name)):
                    if (root / found).is_file():
                        text = (root / found).read_text(encoding="utf-8", errors="replace")
                    else:  # deleted by the change: the last commit still has it
                        text = subprocess.run(["git", "show", f"HEAD:./{found}"], cwd=root, capture_output=True,
                                              encoding="utf-8", errors="replace", check=False).stdout
                    lengths.append(len(text.splitlines()))
            if not lengths:
                bad.append(f"reference not found: {name}:{line} (no such file)")
            elif not 1 <= int(line) <= max(lengths):
                bad.append(f"reference not found: {name}:{line} (the file has {max(lengths)} lines)")
        return bad

    def records(self) -> list[dict[str, Any]]:
        if not self.journal.is_file():
            return []
        return [r for r in map(json.loads, self.journal.read_text(encoding="utf-8").splitlines()) if "comment" not in r]

    def no_consequence(self, command: str) -> bool:
        """Whether refusing `command` changed nothing: it only reads, or the same report was posted in this run."""
        wanted = report(command)
        if not wanted or not self.journal.is_file():
            return only_reads(command)
        lines = map(json.loads, self.journal.read_text(encoding="utf-8").splitlines())
        return wanted in [(r["comment"], r["title"]) for r in lines if "comment" in r]

    def proof(self, answer: str, records: list[dict[str, Any]]) -> list[str]:
        """Reasons why the answer's marker is not backed by the journal."""
        said = self.results(answer)
        if len(said) != 1:
            expected = "SWE COMPLETE" if self.role == "software-engineer" else "QA PASS, QA FAIL or ACCEPTANCE TESTS READY"
            return [f"the answer must give exactly one result, {expected}"]
        problems = [r["problem"] for r in records if "problem" in r]
        if problems:
            return [f"a test run could not be recorded: {problems[-1]}"]
        if not records:
            missing = "none ran, or the evidence_log.py hook is not in .claude/settings.json"
            return [f"no test run was recorded: {missing}"]
        if said == ["fail"]:
            ran = any(r["passed"] + r["failed"] + r["errors"] for r in records)
            return [] if ran else ["QA FAIL, but no test really ran"]
        last = records[-1]
        reasons = []
        if not last["seen"]:
            reasons.append(f"the result of the last test run is unknown (summary hidden or run in the background): "
                           f"{last['command']}")
        elif not self.green(last):
            reasons.append(f"the last test run is not green ({last['passed']} passed, {last['failed']} failed, "
                           f"{last['errors']} errors): {last['command']}")
        if reasons:
            return reasons
        final = [r for r in records if r["code"] == last["code"] and r["root"] == last["root"]]
        suite = next((r for r in reversed(final) if r["full"]), None)
        if said == ["pass"]:
            if not suite:
                return ["the whole suite did not run on the final code, only a part of it"]
            if not self.green(suite):
                return [f"the last run of the whole suite is not green: {suite['command']}"]
            if self.issue and (self.root / self.own).is_file():
                ran = self.acceptance_runs(records)
                if not ran or not self.green(ran[-1]):
                    return [self.not_green()]
        if not Path(last["root"]).is_dir():
            return [f"{last['root']}, where the tests ran, no longer exists: the code cannot be checked"]
        if fingerprint(Path(last["root"])) != last["code"]:
            reasons.append("the code changed after the last test run")
        # The acceptance tests may run after the whole suite: both counts are real.
        real = [] if said == ["pass"] else list(last["each"])
        real += suite["each"] if suite and self.green(suite) else []
        claim = CLAIM.findall(answer)
        if not claim:
            reasons.append("the answer does not give the count (`Tests: N passed`)")
        elif int(claim[-1]) not in real:
            also = f", the whole suite {suite['passed']}" if suite and suite is not last and self.green(suite) else ""
            reasons.append(f"the answer says {claim[-1]} passed, the last test run says {last['passed']}{also}")
        return reasons

    @property
    def own(self) -> str:
        """The acceptance tests of this task."""
        return f"{ACCEPTANCE}issue_{self.issue}.py"

    def not_green(self) -> str:
        return f"the acceptance tests are not green on the final code: run_pytest {self.own}"

    def acceptance_runs(self, records: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """The runs of this task's acceptance tests on the code of the last run."""
        last = records[-1]
        return [r for r in records if (r["code"], r["root"]) == (last["code"], last["root"]) and self.own in r["acceptance"]]

    def run_acceptance(self, root: Path) -> dict[str, Any]:
        """Run the task's acceptance tests and note the result in the journal, as evidence_log.py would.

        They run outside the sandbox, as in verify.py, so without the tokens of this session.
        """
        env = {k: v for k, v in os.environ.items() if not SECRET_VAR.search(k)}
        try:
            proc = subprocess.run([project_python(root), "-m", "pytest", self.own, "-p", "no:cacheprovider"], cwd=root, env=env,
                                  capture_output=True, encoding="utf-8", errors="replace", check=False,
                                  timeout=ACCEPTANCE_TIMEOUT_S)
            result, ok = counts(proc.stdout), proc.returncode == 0
        except subprocess.TimeoutExpired:
            result, ok = None, False
        line = {"command": f"(launcher) pytest {self.own}", "exit_ok": ok, "seen": result is not None,
                **(result or {"passed": 0, "each": [], "failed": 0, "errors": 0}),
                "full": False, "acceptance": [self.own], "root": str(root), "code": fingerprint(root)}
        with self.journal.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(line) + "\n")
        return line

    @staticmethod
    def green(run: dict[str, Any]) -> bool:
        return bool(run["exit_ok"] and run["passed"] and not run["failed"] and not run["errors"])

    def check_files(self, verdict: Verdict, root: Path, before: dict[str, str], ready: bool) -> None:
        """Scope, commits and suppressions for the files changed under `root` during the run."""
        after = snapshot(root)
        changed = {n for n in before.keys() | after.keys() if before.get(n) != after.get(n)}
        now = head(root)
        if now != self.commit:
            if self.role not in PLATFORM_ROLES:
                verdict.reasons.append(f"the current commit changed during the run: the {self.role} never commits")
            changed = {n for n in changed if n in after} | self.committed(root, before)
        scope = load_scope(self.root, self.role)
        for name in sorted(changed):
            top = name.split("/")[0]
            if name.startswith(TOOLING) or top in GENERATED or "__pycache__" in name:
                continue
            refusal = scope.refusal(name)
            if ready != name.startswith(ACCEPTANCE):
                verdict.reasons.append(f"changed {name}: " + ("only acceptance tests were asked for" if ready else
                                       "a human approved the acceptance tests, only a human changes them"))
            elif refusal:
                verdict.reasons.append(f"changed out of scope: {refusal}")
            for line in self.added(root, name):
                if SUPPRESSION.search(line):
                    verdict.warnings.append(f"check disabled in {name}: {line.strip()[:120]}")

    def committed(self, root: Path, before: dict[str, str]) -> set[str]:
        """Files of the commits created during the run (not of older ones that were pulled or checked out)."""
        names = git(root, "log", "--no-merges", "--format=", "--name-only", "-z", "--relative",
                    f"--since={self.started - 1}", *([f"{self.commit}..HEAD"] if self.commit else ["HEAD"]))
        # A file that was already there, uncommitted, with this content is not the agent's work.
        return {n for n in (x.strip("\n") for x in names.split("\0")) if n and before.get(n) != digest(root / n)}

    @staticmethod
    def added(root: Path, name: str) -> list[str]:
        """Lines a file gained since the last commit."""
        path = root / name
        if not path.is_file() or path.suffix not in (".py", ".pyi", ".ipynb"):
            return []
        if head(root) and git(root, "ls-tree", "--name-only", "HEAD", "--", name).strip():
            diff = git(root, "diff", "-U0", "HEAD", "--", name)
            return [x[1:] for x in diff.splitlines() if x.startswith("+") and not x.startswith("+++")]
        return path.read_text(encoding="utf-8", errors="replace").splitlines()
