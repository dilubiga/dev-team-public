"""Bring an existing project to the current playbook without losing local changes.

    python agent-playbook/scripts/upgrade_project.py /path/to/project            # report only
    python agent-playbook/scripts/upgrade_project.py /path/to/project --apply    # write

Re-running init-project.sh is not enough: it keeps every existing file, so an
old settings.json never declares the new hooks. This script generates a
reference project and sorts each file:

    add        missing in the project
    replace    old, but identical to a version from the playbook's git history
               (never customised), so nothing is lost
    review     customised: left alone, compare it with the reference by hand
    obsolete   no longer used by the team; left in place, delete it yourself

``--apply`` does the first two, requires a clean git tree, and never commits. It also
takes the retired ``agent_variant:`` line out of CLAUDE.md: it repeated ``tracker:``,
nothing reads it any more, and it could say the opposite.
The reference is kept in ``--reference`` (outside the project) for the diffs.
"""

from __future__ import annotations

import argparse
import hashlib
import logging
import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from playbook_init import PLAYBOOK, run_init

LOG = logging.getLogger("upgrade_project")
# Filled in by the project's owner: never replaced, whatever their content.
OWNED = frozenset({"CLAUDE.md", ".claude/project.env", ".claude/oracles.txt", ".claude/write-scopes.json",
                   ".github/CODEOWNERS"})
SETTINGS = ".claude/settings.json"
ENV = ".claude/env.sh"
OBSOLETE = {".claude/hooks/guard-bash.sh": "replaced by guard_bash.py",
            ".claude/commands/execute.md": "replaced by .claude/skills/execute/SKILL.md, which wins"}


@dataclass(frozen=True)
class Plan:
    """Relative paths, sorted by what should happen to them."""

    add: tuple[str, ...]
    replace: tuple[str, ...]
    review: tuple[str, ...]
    obsolete: tuple[str, ...]


def content(path: Path) -> bytes:
    """File content with LF line endings, so a Windows checkout compares equal."""
    return path.read_bytes().replace(b"\r\n", b"\n")


def known_blobs() -> frozenset[str]:
    """Every file version in the playbook's history. A shallow clone knows fewer: more to review."""
    out = subprocess.run(["git", "rev-list", "--objects", "--all"], cwd=PLAYBOOK, capture_output=True,
                         encoding="utf-8", check=True).stdout
    return frozenset(line.split(" ", 1)[0] for line in out.splitlines())


def blob_id(data: bytes) -> str:
    return hashlib.sha1(b"blob %d\0" % len(data) + data, usedforsecurity=False).hexdigest()


def make_plan(project: Path, reference: Path, blobs: frozenset[str]) -> Plan:
    add, replace, review = [], [], []
    for source in sorted(p for p in reference.rglob("*") if p.is_file()):
        name = source.relative_to(reference).as_posix()
        target = project / name
        if not target.exists():
            add.append(name)
        elif content(target) != content(source):
            safe = name not in OWNED and blob_id(content(target)) in blobs
            (replace if safe else review).append(name)
    if SETTINGS in review or ENV in review:
        # The role guards moved from the agents' frontmatter to settings.json. Replacing the agents
        # before the settings are merged would leave the roles without any guard. They also call `dev_team`,
        # which comes from env.sh and needs its allow rule.
        held = [n for n in replace if n.startswith((".claude/agents/", ".claude/skills/"))]
        replace = [n for n in replace if n not in held]
        review = sorted(review + held)
    obsolete = [n for n in OBSOLETE if (project / n).is_file()]
    return Plan(tuple(add), tuple(replace), tuple(review), tuple(obsolete))


def without_agent_variant(project: Path) -> str | None:
    """CLAUDE.md without the retired key, or None when there is nothing to change."""
    path = project / "CLAUDE.md"
    old = path.read_bytes().decode("utf-8") if path.is_file() else ""
    new = re.sub(r"(?m)^agent_variant:[^\n]*(?:\n|\Z)", "", old)
    if new == old:
        return None
    tracker = re.search(r"(?m)^tracker:[ \t]*([\w-]+)", old)
    LOG.info("CLAUDE.md: `agent_variant:` goes, `tracker: %s` decides alone", tracker[1] if tracker else "file (default)")
    return new


def is_clean(project: Path) -> bool:
    proc = subprocess.run(["git", "status", "--porcelain"], cwd=project, capture_output=True,
                          encoding="utf-8", errors="replace", check=False)
    return proc.returncode == 0 and not proc.stdout.strip()


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("project", type=Path)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--qa-template", default="quant-finance")
    parser.add_argument("--reference", type=Path, help="empty or new folder (default: a new temporary one)")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    project = args.project.resolve()
    if not (project / ".claude").is_dir():
        parser.error(f"{project} has no .claude folder: use init-project.sh")
    if args.apply and not is_clean(project):
        parser.error("commit or stash first: --apply needs a clean git tree")
    reference = (args.reference or Path(tempfile.mkdtemp(prefix="playbook-reference-"))).resolve()
    if reference.exists() and any(reference.iterdir()):
        parser.error(f"{reference} is not empty")
    run_init(reference, args.qa_template)

    plan = make_plan(project, reference, known_blobs())
    for title, names in (("add", plan.add), ("replace", plan.replace), ("review by hand", plan.review)):
        LOG.info("%s (%d)%s", title, len(names), "".join(f"\n    {n}" for n in names))
    LOG.info("obsolete (%d)%s", len(plan.obsolete), "".join(f"\n    {n}: {OBSOLETE[n]}" for n in plan.obsolete))
    if SETTINGS in plan.review:
        LOG.warning("\nThe new hooks stay OFF until you merge .claude/settings.json by hand. Merge it before the "
                    "agents: their new files no longer carry the role guards.")
    if plan.review:
        LOG.info("\nCompare with: git diff --no-index <project file> %s/<same path>", reference.as_posix())
    claude_md = without_agent_variant(project)
    if not args.apply:
        LOG.info("\nNothing written. Add --apply to add and replace.")
        return 0
    for name in (*plan.add, *plan.replace):
        (project / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(reference / name, project / name)
    if claude_md is not None:
        (project / "CLAUDE.md").write_bytes(claude_md.encode("utf-8"))
    LOG.info("\n%d file(s) written, not committed. Review with git diff.",
             len(plan.add) + len(plan.replace) + (claude_md is not None))
    return 0


if __name__ == "__main__":
    sys.exit(main())
