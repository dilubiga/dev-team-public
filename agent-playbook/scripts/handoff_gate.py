"""Decide whether a role's "done" is backed by evidence. Used by run_headless.py.

The launcher decides, not the agent and not a Stop hook (which can only send the
agent back to work). Before the run it notes the state of the files; after it,
it checks:

    SWE COMPLETE, QA PASS   the last test run is green, the code has not changed
                            since, and the count given is the real one
    QA PASS                 the whole suite ran, not only a part of it
    QA FAIL                 tests really ran
    every team role         the files changed are in the role's write scope, and
                            only on-call made commits

Added `noqa`, `type: ignore`, `skip`, `xfail`... are reported, not refused.
Anything that prevents the check is a refusal: no journal, no proof.

Editing the checkout yourself during a run looks like the agent's work.
"""

from __future__ import annotations

import json
import re
import sys
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

HOOKS = Path(__file__).resolve().parents[1] / "hooks"  # same layout in the playbook and in .claude/
sys.path.insert(0, str(HOOKS))

from evidence_log import JOURNAL_VAR, digest, fingerprint, git, head, snapshot
from guard_bash import GENERATED, PLATFORM_ROLES
from guard_write_scope import load_scope

__all__ = ["JOURNAL_VAR", "Gate", "Verdict"]

EVIDENCE_DIR = Path(".claude") / "evidence"
PROOF_ROLES = frozenset({"software-engineer", "tester"})
MARKERS = {
    "software-engineer": {"complete": re.compile(r"^\W*SWE COMPLETE\b", re.MULTILINE)},
    "tester": {"pass": re.compile(r"^\W*QA PASS\b", re.MULTILINE),
               "fail": re.compile(r"^\W*QA (?:CYCLE \d+ )?FAIL\b", re.MULTILINE)},
}
CLAIM = re.compile(r"\bTests: (\d+) passed\b")
# Written by the team's own tools on behalf of any role.
TOOLING = ("tracker/", "logs/", ".claude/evidence/", ".claude/breaker/", ".claude/handoff/", ".claude/review/", ".claude/worktrees/",
           ".claude/model-log.jsonl")
SUPPRESSION = re.compile(r"#\s*(?:noqa|type:\s*ignore|pyright:\s*ignore|pragma:\s*no cover)|"
                         r"\b(?:pytest\.(?:mark\.)?|unittest\.)(?:skip|skipif|skipIf|skipUnless|xfail|importorskip)\b")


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

    @classmethod
    def start(cls, role: str, root: Path) -> Gate:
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
                   head(root) if is_repo else "", int(time.time()))

    def check(self, answer: str) -> Verdict:
        """The verdict on a run that ended normally."""
        verdict = Verdict()
        records = self.records()
        if self.role in PROOF_ROLES:
            verdict.reasons += self.proof(answer, records)
        if self.before is None:
            verdict.warnings.append("there was no git repository at the start: the changed files were not checked")
            return verdict
        self.check_files(verdict, self.root, self.before)
        for copy in sorted({r["root"] for r in records if "root" in r} - {str(self.root)}):
            if Path(copy).is_dir():
                self.check_files(verdict, Path(copy), {})
        return verdict

    def records(self) -> list[dict[str, Any]]:
        if not self.journal.is_file():
            return []
        return [json.loads(line) for line in self.journal.read_text(encoding="utf-8").splitlines()]

    def proof(self, answer: str, records: list[dict[str, Any]]) -> list[str]:
        """Reasons why the answer's marker is not backed by the journal."""
        said = [name for name, marker in MARKERS[self.role].items() if marker.search(answer)]
        if len(said) != 1:
            expected = "SWE COMPLETE" if self.role == "software-engineer" else "QA PASS or QA FAIL"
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
        elif not last["exit_ok"] or last["failed"] or last["errors"] or not last["passed"]:
            reasons.append(f"the last test run is not green ({last['passed']} passed, {last['failed']} failed, "
                           f"{last['errors']} errors): {last['command']}")
        if reasons:
            return reasons
        proof = last
        if said == ["pass"]:
            full = [r for r in records if r["full"] and r["code"] == last["code"] and r["root"] == last["root"]]
            if not full:
                return ["the whole suite did not run on the final code, only a part of it"]
            proof = full[-1]
            if not proof["exit_ok"] or proof["failed"] or proof["errors"] or not proof["passed"]:
                return [f"the last run of the whole suite is not green: {proof['command']}"]
        if not Path(last["root"]).is_dir():
            return [f"{last['root']}, where the tests ran, no longer exists: the code cannot be checked"]
        if fingerprint(Path(last["root"])) != last["code"]:
            reasons.append("the code changed after the last test run")
        claim = CLAIM.findall(answer)
        if not claim:
            reasons.append("the answer does not give the count (`Tests: N passed`)")
        elif int(claim[-1]) != proof["passed"]:
            reasons.append(f"the answer says {claim[-1]} passed, the test run says {proof['passed']}")
        return reasons

    def check_files(self, verdict: Verdict, root: Path, before: dict[str, str]) -> None:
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
            if refusal:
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
