#!/usr/bin/env bash
# DEPRECATED (2026-12): no longer deployed or referenced. Agents now call
#   python "${CLAUDE_PROJECT_DIR}/.claude/hooks/guard_bash.py" --role <name> || exit 2
# (hooks are Python-only so they behave the same on Windows; `|| exit 2` keeps
# the fail-closed behaviour below). Kept for projects initialised before then.
#
# PreToolUse hook entry point: finds a Python 3.8+ (python3 / python / py, so
# it works on Git Bash for Windows too) and runs guard_bash.py with the same
# arguments. Wired into each agent's frontmatter by scripts/build-prompts.sh.
#
# Fails closed: with no usable Python, every Bash call is blocked with a
# message, because an agent running without its guard is worse than one that
# stops and asks for the toolchain to be fixed.

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
for py in python3 python py; do
    if command -v "${py}" >/dev/null 2>&1 \
        && "${py}" -c 'import sys; sys.exit(sys.version_info < (3, 8))' 2>/dev/null; then
        exec "${py}" "${HERE}/guard_bash.py" "$@"
    fi
done
echo "guard-bash: no Python 3.8+ found, so Bash is blocked for this agent. Install Python and re-run check_toolchain." >&2
exit 2
