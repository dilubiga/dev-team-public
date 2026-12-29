"""Stop / SubagentStop / PostToolUse hook: record which model answers, warn when it changes.

Why: Claude Code can switch a session to another model (overload, refusal
fallback). Quant work is exposed: a false "cryptanalysis" positive on QMC,
Sobol or PRNG code can move the session to an older model without anyone
noticing.

Every event appends one JSON line to ``.claude/model-log.jsonl`` (read it with
``.claude/scripts/model_report.py``). A mismatch exits 2 with a warning:

    main session   compared with CLAUDE_EXPECTED_MODEL (not checked when unset)
    subagent       compared with ``model:`` in ``.claude/agents/<role>.md``, or the plugin's agent

An expected value is an alias (``opus``: any opus) or a full model ID (exact
version, needed to catch a fall back to an *older* opus).

Exit 2 on Stop keeps the turn open once, so Claude tells the user; with
``stop_hook_active`` the hook only records. On PostToolUse it warns once per
session, role and model, and never undoes the tool call.

Claude Code sends ``model`` to hooks since 2.1.345. Without it the sentinel is
blind: it records ``model: null`` and tells the user once per session.
"""

from __future__ import annotations

import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from _hooklib import PLUGIN_PREFIX, PLUGIN_ROOT, project_dir, read_payload, team_project

LOG_FILE = Path(".claude") / "model-log.jsonl"
BLIND = ("[model:sentinel] this Claude Code version does not tell hooks which model answers, so a model switch "
         "would go unnoticed. Update to 2.1.345 or later: claude update")


def matches(expected: str, actual: str) -> bool:
    """`opus` matches any opus; a full ID matches itself, with or without a date or [1m] suffix."""
    want, got = (re.sub(r"\[.*\]$", "", m.strip().lower()) for m in (expected, actual))
    if want.startswith("claude-"):
        return bool(re.fullmatch(re.escape(want) + r"(-\d{8})?", got))
    return want in got.split("-")


def role_model(root: Path, role: str) -> str | None:
    """`model:` of a project agent, or None (unknown agent, or `inherit`)."""
    file = root / ".claude" / "agents" / f"{role}.md"
    if PLUGIN_ROOT and role.startswith(PLUGIN_PREFIX):
        role = role.removeprefix(PLUGIN_PREFIX)
        file = PLUGIN_ROOT / "agents" / f"{role}.md"
    if not re.fullmatch(r"[\w-]+", role) or not file.is_file():
        return None
    found = re.search(r"^model:\s*(\S+)", file.read_text(encoding="utf-8"), re.MULTILINE)
    return found.group(1) if found and found.group(1) != "inherit" else None


def seen(log: Path, record: dict[str, Any], *keys: str, mismatch: bool = False) -> bool:
    """True if the log already has a record with the same ``keys`` (and a mismatch, if asked)."""
    if not log.is_file():
        return False
    for line in log.read_text(encoding="utf-8").splitlines():
        try:
            old = json.loads(line)
        except json.JSONDecodeError:
            continue
        if (old.get("mismatch") or not mismatch) and all(old.get(k) == record[k] for k in keys):
            return True
    return False


def main() -> int:
    """Append one record; exit 2 on an unexpected model."""
    payload = read_payload()
    model = payload.get("model")
    if not isinstance(model, str) or not model:
        model = None  # nothing to compare: never block on a payload change
    root = project_dir(payload)
    if not team_project(root):
        return 0
    role = str(payload.get("agent_type") or "main")
    expected = role_model(root, role) if payload.get("agent_id") else os.environ.get("CLAUDE_EXPECTED_MODEL")
    event = payload.get("hook_event_name")
    record = {
        "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),  # noqa: UP017 (Python 3.10)
        "session_id": payload.get("session_id"),
        "event": event,
        "role": role,
        "model": model,
        "context_window_size": (payload.get("context_window") or {}).get("context_window_size"),
        "expected": expected or None,
        "mismatch": bool(expected and model) and not matches(expected, model),
    }
    log = root / LOG_FILE
    quiet = bool(payload.get("stop_hook_active")) or (
        event == "PostToolUse" and record["mismatch"]
        and seen(log, record, "session_id", "role", "model", mismatch=True))
    blind = model is None and not seen(log, record, "session_id", "model")
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(record) + "\n")
    if blind:
        json.dump({"systemMessage": BLIND}, sys.stdout)
    if not record["mismatch"] or quiet:
        return 0
    print(f"[model:sentinel] {role} is running on `{model}`, expected `{expected}`. The session was probably "
          "switched (overload or safety fallback). Tell the user now, and say which results of this session "
          "should be checked again with the expected model.", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
