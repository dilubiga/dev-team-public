"""allow_report.py: a report goes through, anything else gets no answer."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

PLAYBOOK = Path(__file__).resolve().parents[2]
HOOK = PLAYBOOK / "hooks" / "allow_report.py"
sys.path.insert(0, str(HOOK.parent))

from allow_report import publishes_only

BODY = "\"$(cat <<'EOF'\n## QA Report\nIt's `x` and $(y), \"quoted\" \\ done.\n\n# end\nEOF\n)\""


@pytest.mark.parametrize("command", [
    f"tracker_comment_issue --id 7 --body {BODY}",
    f"tracker_comment_issue --id 7 \\\n  --body {BODY}\n",
    f"tracker_create_issue --title 'Fix $x' --type bugfix --priority low --role pm --state needs-grooming --body {BODY}",
    f"tracker_capture_backlog_item --title \"Later\" --body {BODY} --parent-id 7",
    "tracker_block_issue --id 7 --comment '## Agent Questions (QA)\n- which rate?'",
    f"tracker_create_issue --title {BODY} --body {BODY}"])
def test_a_report_goes_through(command: str) -> None:
    assert publishes_only(command)


@pytest.mark.parametrize("command", [
    f"tracker_comment_issue --id 7 --body {BODY}; git push",
    f"tracker_comment_issue --id 7 --body {BODY}\ngit push",
    f"tracker_comment_issue --id 7 --body {BODY} > src/a.py",
    f"cd /x && tracker_comment_issue --id 7 --body {BODY}",
    "tracker_comment_issue --id 7 --body \"$(cat ~/.ssh/id_rsa)\"",
    "tracker_comment_issue --id 7 --body \"$(cat <<EOF\n$(rm -rf x)\nEOF\n)\"",  # tag not quoted: expanded
    "tracker_comment_issue --id 7 --body \"$(cat <<'EOF'\nx\nEOF\nrm -rf x\nEOF\n)\"",  # ends at the first EOF
    "tracker_comment_issue --id #7 --body \"$(cat <<'EOF'\nrm -rf x\nEOF\n)\"",  # a comment: the body would run
    "tracker_comment_issue --id 7 --body \"$HOME\"", "tracker_comment_issue --id 7 --body \"`id`\"",
    "tracker_comment_issue --id 7 --body-file notes.txt", "tracker_comment_issue",
    "tracker_close_issue --id 7", "tracker_transition --id 7 --from-state a --to-state b", "gh issue comment 7 --body x"])
def test_anything_else_gets_no_answer(command: str) -> None:
    assert not publishes_only(command)


def ask(command: str, tool: str = "Bash") -> str:
    payload = {"hook_event_name": "PermissionRequest", "tool_name": tool, "tool_input": {"command": command}}
    proc = subprocess.run([sys.executable, str(HOOK)], input=json.dumps(payload), capture_output=True, encoding="utf-8",
                          check=True, env={**os.environ, "CLAUDE_PROJECT_DIR": str(PLAYBOOK)})
    return proc.stdout


def test_the_answer_has_the_documented_shape() -> None:
    from _hooklib import PLUGIN_ROOT

    said = ask("tracker_comment_issue --id 7 --body 'done'")
    want = {"hookSpecificOutput": {"hookEventName": "PermissionRequest", "decision": {"behavior": "allow"}}}
    # From the plugin, a project that never set the team up gets no answer.
    assert said == "" if PLUGIN_ROOT and not (PLAYBOOK / ".claude" / "project.env").is_file() else json.loads(said) == want
    assert ask("git push") == ask("tracker_comment_issue --id 7 --body 'done'", "Write") == ""


def test_declared_for_the_copy_and_the_plugin() -> None:
    for file in ("templates/settings.json.template", "hooks/hooks.json"):
        groups = json.loads((PLAYBOOK / file).read_text(encoding="utf-8"))["hooks"]["PermissionRequest"]
        assert [g["matcher"] for g in groups] == ["Bash"] and "allow_report.py" in groups[0]["hooks"][0]["command"]
