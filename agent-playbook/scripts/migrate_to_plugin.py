"""Move a project from copied files to the dev-team plugin, keeping its configuration.

    python agent-playbook/scripts/migrate_to_plugin.py /path/to/project            # report only
    python agent-playbook/scripts/migrate_to_plugin.py /path/to/project --apply    # write

Run it from a clone of the playbook: the git history tells an old copy from a
customised file. Files of the team in ``.claude/`` (agents, skills, hooks, scripts,
lib, env.sh) are then

    moved        identical to a version of the playbook: the plugin replaces them.
                 They go to ``--backup``, nothing is deleted
    customised   changed in the project. ``--apply`` refuses while there is one:
                 carry the change over (or drop it), move the file away, run again

Files the team never shipped (your own agents, skills, hooks) are left alone.
``.claude/settings.json`` keeps its rules: only the team's hooks leave, and the
plugin and `dev_team` are added. CLAUDE.md, project.env, write-scopes.json,
oracles.txt, _docs/ and tracker/ do not change, except the retired ``agent_variant:``
line, which leaves CLAUDE.md. In ``.claude/rules/``, a rule still identical to a version
of the playbook is replaced by the current one; a customised rule is left alone.

Run it again after a plugin update: a plugin cannot refresh the rules of a project.

``--apply`` requires a clean git tree and never commits.
``--render-settings`` prints the settings of a new plugin project (used by init-project.sh).
"""

from __future__ import annotations

import argparse
import copy
import json
import logging
import re
import shutil
import sys
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from playbook_init import PLAYBOOK
from upgrade_project import blob_id, content, is_clean, known_blobs, without_agent_variant

LOG = logging.getLogger("migrate_to_plugin")
SETTINGS = Path(".claude") / "settings.json"
TEMPLATE = PLAYBOOK / "templates" / "settings.json.template"
MARKETPLACE = "dev-team-public"
SOURCE = {"source": {"source": "github", "repo": "dilubiga/dev-team-public"}}
PLUGIN = f"dev-team@{MARKETPLACE}"
TEAM_HOOK = re.compile(r"\.claude/hooks/(\w+\.py|guard-bash\.sh)")
OLD_RULES = {"Bash(source .claude/env.sh)", "Bash(run_py .claude/scripts/*)"}
NEW_RULE = "Bash(dev_team *)"
OLD_COMMAND = "run_py .claude/scripts/"


@dataclass(frozen=True)
class Plan:
    """Relative paths of the team's files found in the project."""

    move: tuple[str, ...]
    customised: tuple[str, ...]


def shipped() -> frozenset[str]:
    """Every path the copying installer creates that the plugin now provides."""
    names = {".claude/env.sh", ".claude/hooks/guard-bash.sh", ".claude/commands/execute.md"}
    names |= {f".claude/agents/{p.name}" for p in (PLAYBOOK / "agents").glob("*.md")}
    names |= {f".claude/hooks/{p.name}" for p in (PLAYBOOK / "hooks").glob("*.py")}
    names |= {f".claude/scripts/{p.name}" for p in (PLAYBOOK / "scripts").glob("*.py")}
    names |= {f".claude/skills/{p.parent.name}/SKILL.md" for p in (PLAYBOOK / "skills").glob("*/SKILL.md")}
    tracker = PLAYBOOK / "lib" / "tracker"
    names |= {f".claude/lib/tracker/{p.relative_to(tracker).as_posix()}" for p in tracker.rglob("*")
              if p.is_file() and "tests" not in p.relative_to(tracker).parts and p.suffix != ".pyc"}
    return frozenset(names)


def make_plan(project: Path, blobs: frozenset[str]) -> Plan:
    found = [n for n in sorted(shipped()) if (project / n).is_file()]
    move = tuple(n for n in found if blob_id(content(project / n)) in blobs)
    return Plan(move, tuple(n for n in found if n not in move))


def stale_rules(project: Path, blobs: frozenset[str]) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Rules of the playbook that differ in the project: (never customised, customised)."""
    old, custom = [], []
    for source in sorted((PLAYBOOK / "rules").glob("*.md")):
        target = project / ".claude" / "rules" / source.name
        if not target.is_file() or content(target) != content(source):
            safe = not target.is_file() or blob_id(content(target)) in blobs
            (old if safe else custom).append(f".claude/rules/{source.name}")
    return tuple(old), tuple(custom)


def plugin_settings(settings: dict) -> dict:
    """The same settings, with the plugin in place of the copied hooks and scripts."""
    new = copy.deepcopy(settings)
    hooks = {}
    for event, groups in (new.pop("hooks", None) or {}).items():
        kept = [{**g, "hooks": [h for h in g.get("hooks", []) if not TEAM_HOOK.search(h.get("command", ""))]}
                for g in groups]
        kept = [g for g in kept if g["hooks"]]
        if kept:
            hooks[event] = kept
    if hooks:
        new["hooks"] = hooks
    allow = new.setdefault("permissions", {}).setdefault("allow", [])
    allow[:] = [r for r in allow if r not in OLD_RULES]
    skills = [r for r in json.loads(TEMPLATE.read_text(encoding="utf-8"))["permissions"]["allow"] if r.startswith("Skill(")]
    allow += [r for r in (NEW_RULE, *skills) if r not in allow]
    excluded = new.get("sandbox", {}).get("excludedCommands")
    if excluded:
        excluded[:] = [c.replace(OLD_COMMAND, "dev_team ") for c in excluded]
    new.setdefault("extraKnownMarketplaces", {}).setdefault(MARKETPLACE, SOURCE)
    new.setdefault("enabledPlugins", {}).setdefault(PLUGIN, True)
    return new


def dump(settings: dict) -> str:
    return json.dumps(settings, indent=2, ensure_ascii=False) + "\n"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("project", type=Path, nargs="?")
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--backup", type=Path, help="empty or new folder outside the project (default: a new temporary one)")
    parser.add_argument("--render-settings", action="store_true")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    if args.render_settings:
        sys.stdout.write(dump(plugin_settings(json.loads(TEMPLATE.read_text(encoding="utf-8")))))
        return 0
    if not args.project or not (args.project / SETTINGS).is_file():
        parser.error(f"give a project that has a {SETTINGS.as_posix()}")
    project = args.project.resolve()
    try:
        old = json.loads((project / SETTINGS).read_text(encoding="utf-8"))
    except ValueError as exc:
        parser.error(f"{SETTINGS.as_posix()} is not valid JSON: {exc}")
    blobs = known_blobs()
    new, plan = plugin_settings(old), make_plan(project, blobs)
    rules, custom_rules = stale_rules(project, blobs)
    for title, names in (("replaced by the plugin", plan.move), ("customised", plan.customised),
                         ("rules brought up to date", rules),
                         ("customised rules, compare them with rules/ by hand", custom_rules)):
        LOG.info("%s (%d)%s", title, len(names), "".join(f"\n    {n}" for n in names))
    LOG.info("%s: %s", SETTINGS.as_posix(), "unchanged" if new == old else "hooks out, plugin and dev_team in")
    claude_md = without_agent_variant(project)
    if not args.apply:
        LOG.info("\nNothing written. Add --apply to migrate.")
        return 0
    if plan.customised:
        LOG.error("\nNothing written: carry the customised files over first, then move them away.")
        return 1
    if not is_clean(project):
        parser.error("commit or stash first: --apply needs a clean git tree")
    backup = (args.backup or Path(tempfile.mkdtemp(prefix="dev-team-copies-"))).resolve()
    if backup.is_relative_to(project) or (backup.exists() and any(backup.iterdir())):
        parser.error(f"{backup} must be empty and outside the project")
    changed = (*rules, *(["CLAUDE.md"] if claude_md is not None else []))
    for name in (SETTINGS.as_posix(), *plan.move, *(n for n in changed if (project / n).is_file())):
        (backup / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(project / name, backup / name)
    (project / SETTINGS).write_text(dump(new), encoding="utf-8", newline="\n")
    for name in rules:
        (project / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(PLAYBOOK / "rules" / Path(name).name, project / name)
    if claude_md is not None:
        (project / "CLAUDE.md").write_bytes(claude_md.encode("utf-8"))
    for name in plan.move:
        (project / name).unlink()  # the copy above exists
    LOG.info("\nDone, not committed. Old files: %s\nNext: open `claude` in the project, accept the plugin, run /reload-plugins.",
             backup.as_posix())
    return 0


if __name__ == "__main__":
    sys.exit(main())
