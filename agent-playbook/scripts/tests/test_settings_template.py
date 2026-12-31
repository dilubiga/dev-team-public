"""settings.json.template: one invalid value makes Claude Code drop the whole file, hooks included."""

from __future__ import annotations

import json
import re
from pathlib import Path

PLAYBOOK = Path(__file__).resolve().parents[2]
SETTINGS = json.loads((PLAYBOOK / "templates" / "settings.json.template").read_text(encoding="utf-8"))
SANDBOX = SETTINGS["sandbox"]
PERMISSIONS = SETTINGS["permissions"]


def test_sandbox_value_types() -> None:
    for key in ("enabled", "autoAllowBashIfSandboxed", "failIfUnavailable"):
        assert isinstance(SANDBOX[key], bool), key
    assert SANDBOX["enabled"] is True
    # Native Windows has no sandbox: a hard failure would lock the team out.
    assert SANDBOX["failIfUnavailable"] is False
    assert all(set(e) == {"name", "mode"} and e["mode"] == "deny" for e in SANDBOX["credentials"]["envVars"])


def test_only_protected_code_leaves_the_sandbox() -> None:
    """They need the network and a login; they live under paths agents can't edit."""
    assert SANDBOX["excludedCommands"] == ["tracker_*", "dev_team spec_to_tests.py *",
                                           "dev_team batch.py *", "dev_team run_headless.py *",
                                           *(f"dev_team task_worktrees.py {c} *" for c in ("open", "review", "commit", "integrate"))]
    assert "Bash(*run_headless.py*)" in SETTINGS["permissions"]["ask"]  # out of the sandbox, so a human agrees
    assert {"Edit(./.claude/lib/**)", "Edit(./.claude/env.sh)", "Edit(./.claude/scripts/**)"} <= set(PERMISSIONS["deny"])


def test_credentials_the_default_sandbox_list_misses_are_denied() -> None:
    for path in ("~/.npmrc", "~/.config/gh/**", "~/.git-credentials", "~/.docker/config.json", "~/.kube/**",
                 "~/.pypirc", "~/.ssh/**", "~/.aws/**", "~/.azure/**", "~/.config/gcloud/**"):
        assert f"Read({path})" in PERMISSIONS["deny"], path


def test_no_allow_rule_runs_arbitrary_code() -> None:
    risky = {"Bash", "Bash(*)", "Bash(python *)", "Bash(run_py *)", "Bash(bash *)", "Bash(source *)"}
    assert not risky & set(PERMISSIONS["allow"])


def test_every_hook_file_exists_and_is_deployed() -> None:
    init = (PLAYBOOK / "scripts" / "init-project.sh").read_text(encoding="utf-8")
    for matchers in SETTINGS["hooks"].values():
        for hook in (h for m in matchers for h in m["hooks"]):
            name = hook["command"].split("/hooks/")[1].split('"')[0]
            assert (PLAYBOOK / "hooks" / name).is_file() and name in init


def test_agent_prompts_never_use_forms_claude_code_cannot_approve() -> None:
    files = [*(PLAYBOOK / "agents" / "_body").glob("*.md"), *(PLAYBOOK / "skills" / "execute").glob("SKILL.md")]
    for file in files:
        for line in file.read_text(encoding="utf-8").splitlines():
            assert not line.strip().startswith(("source .claude/env.sh", "${PY")), f"{file.name}: {line}"


def test_the_rules_name_every_tracker_verb() -> None:
    """Agents that don't know a verb exists go looking for it, and that search is refused."""
    verbs = set(re.findall(r"^(tracker_\w+)\(\)", (PLAYBOOK / "lib/tracker/tracker.sh").read_text(encoding="utf-8"), re.MULTILINE))
    assert verbs and verbs <= set(re.findall(r"`(tracker_\w+)`", (PLAYBOOK / "rules/general.md").read_text(encoding="utf-8")))
