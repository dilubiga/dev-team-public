#!/usr/bin/env bash
# scripts/build-prompts.sh — assemble Claude agents and Copilot chatmodes
# from canonical role bodies in _body/.
#
# Usage:
#   bash build-prompts.sh
#     [--body-dir <dir>]       Default: agent-playbook/agents/_body
#     [--skills-dir <dir>]     Default: agent-playbook/skills-inlined
#     [--agents-out <dir>]     Default: agent-playbook/agents
#     [--chatmodes-out <dir>]  Default: agent-playbook/chatmodes
#
# For each <role>.body.md found in --body-dir:
#   - writes <agents-out>/<role>.md            (Claude frontmatter + body)
#   - writes <chatmodes-out>/<role>.chatmode.md
#       (Copilot frontmatter + body with skill references inlined)
#
# Frontmatter and tool lists per role are defined in the FRONTMATTER_* tables
# below. Editing tool sets is the only reason to touch this script under
# normal use.

set -euo pipefail

# ── Defaults ─────────────────────────────────────────────────────────────────
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PLAYBOOK_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"

BODY_DIR="${PLAYBOOK_ROOT}/agents/_body"
SKILLS_DIR="${PLAYBOOK_ROOT}/skills-inlined"
AGENTS_OUT="${PLAYBOOK_ROOT}/agents"
CHATMODES_OUT="${PLAYBOOK_ROOT}/chatmodes"
RULES_DIR="${PLAYBOOK_ROOT}/rules"
COPILOT_OUT="${PLAYBOOK_ROOT}"   # copilot-instructions.md + copilot/instructions/

while [[ $# -gt 0 ]]; do
    case "$1" in
        --body-dir)      BODY_DIR="$2"; shift 2 ;;
        --skills-dir)    SKILLS_DIR="$2"; shift 2 ;;
        --agents-out)    AGENTS_OUT="$2"; shift 2 ;;
        --chatmodes-out) CHATMODES_OUT="$2"; shift 2 ;;
        --rules-dir)     RULES_DIR="$2"; shift 2 ;;
        --copilot-out)   COPILOT_OUT="$2"; shift 2 ;;
        *) echo "Unknown arg: $1" >&2; exit 2 ;;
    esac
done

mkdir -p "${AGENTS_OUT}" "${CHATMODES_OUT}"

# ── Per-role frontmatter tables ──────────────────────────────────────────────
# Keep these in sync with what each agent actually needs.
# Format: associative arrays keyed by role name.

declare -A CLAUDE_DESCRIPTION=(
    [product-manager]="Grooms raw tasks into agent-ready specs (Job 1) AND performs final user-perspective acceptance review before any code is committed (Job 2). The PM is the first and last gate in the pipeline."
    [software-engineer]="Implements code and writes tests according to groomed specifications. Follows the project coding standards without exception. Never decides whether a task is complete — that is QA's and PM's job."
    [tester]="Independently verifies implementation against groomed specs and domain-specific QA standards. Never fixes code — only reports failures with precision. A partial pass is a fail."
    [technical-writer]="Produces reference / theory / user-facing documentation for every implemented feature that warrants it. Runs after PM acceptance, before the issue is fully closed. Writes to _docs/ — uses LaTeX-friendly Markdown when the feature involves domain math."
    [oncall-engineer]="Two jobs — (1) diagnoses and fixes CI/CD/infra failures, never touching feature logic; (2) initialises a new project repo (git init + remote setup + tracker bootstrap). Read the invocation to know which job applies."
    [refactoring-reviewer]="Reviews existing code against the project's coding standards and produces a prioritized refactoring plan. Never changes code directly — produces a structured report that feeds into the normal PM→SWE→QA pipeline as a set of refactoring tasks."
    [qa-reviewer]="Read-only reviewer of an implemented diff (bugs, numerical issues, edge cases, missing tests). No style remarks. Cannot write files or run commands. Returns its findings as its final message for the orchestrator to post."
    [sample]="Sample agent used only by the build-prompts.sh test suite."
)

declare -A CLAUDE_TOOLS=(
    [product-manager]="Read, Edit, Write, Glob, Grep, Bash"
    [software-engineer]="Read, Edit, Write, Bash, Glob, Grep"
    # Tester writes tests from the spec (Write/Edit confined to test files by
    # guard_write_scope.py) and gives the verdict. Never touches source code.
    [tester]="Read, Write, Edit, Bash, Glob, Grep"
    # QA reviewer reads only: no Write, no Edit, no Bash (cannot execute anything).
    [qa-reviewer]="Read, Grep, Glob"
    [technical-writer]="Read, Edit, Write, Glob, Grep, Bash"
    [oncall-engineer]="Read, Edit, Write, Bash, Glob, Grep"
    # Reviewer creates new report/task files but never edits existing code: no Edit.
    [refactoring-reviewer]="Read, Write, Bash, Glob, Grep"
    [sample]="Read, Bash"
)

# Model per role (Claude Code alias), always explicit: "inherit" made cost and
# quality depend on whoever launched the session. Rationale per role in
# docs/best-practices-rollout.md (Phase 3).
declare -A CLAUDE_MODEL=(
    [product-manager]="opus"
    [software-engineer]="opus"
    [tester]="sonnet"
    [qa-reviewer]="haiku"
    [technical-writer]="sonnet"
    [oncall-engineer]="sonnet"
    [refactoring-reviewer]="opus"
    [sample]="sonnet"
)

# Effort per role (frontmatter `effort:` — low, medium, high, xhigh, max).
# Replaces "think hard"-style wording in prompts: the reasoning budget is a
# setting, not a phrase. Overridden by CLAUDE_CODE_EFFORT_LEVEL if set.
declare -A CLAUDE_EFFORT=(
    [product-manager]="high"
    [software-engineer]="high"
    [tester]="high"
    [qa-reviewer]="low"
    [technical-writer]="medium"
    [oncall-engineer]="medium"
    [refactoring-reviewer]="high"
    [sample]="low"
)

# Isolation per role (frontmatter `isolation:`). The SWE edits code in its own
# git worktree; scripts/worktree_handoff.py brings the diff back (see /execute).
# Needs `worktree.baseRef: "head"` in settings.json, otherwise the worktree
# starts from the default branch instead of the current branch.
declare -A CLAUDE_ISOLATION=(
    [software-engineer]="worktree"
)

# Extra PreToolUse guards on Write|Edit, per role: allowed path globs.
declare -A CLAUDE_WRITE_SCOPE=(
    [tester]="tests/** **/test_*.py **/*_test.py **/conftest.py"
)

# Copilot tools are passed as a JSON-like inline array in YAML.
# Initial set chosen to match the Claude tool capabilities.
declare -A COPILOT_TOOLS=(
    [product-manager]="['codebase', 'editFiles', 'search', 'terminal', 'runCommands']"
    [software-engineer]="['codebase', 'editFiles', 'search', 'terminal', 'runCommands']"
    [tester]="['codebase', 'editFiles', 'search', 'terminal', 'runCommands']"
    [technical-writer]="['codebase', 'editFiles', 'search', 'terminal']"
    [oncall-engineer]="['codebase', 'editFiles', 'search', 'terminal', 'runCommands']"
    [refactoring-reviewer]="['codebase', 'search', 'terminal']"
    [qa-reviewer]="['codebase', 'search']"
    [sample]="['codebase', 'terminal']"
)

# ── Helpers ──────────────────────────────────────────────────────────────────

# Inline every `${SUPERPOWERS_SKILLS_DIR}/<skill>/SKILL.md` reference in the body
# by appending an "## Inlined Skill: <skill>" section with the contents of
# skills-inlined/<skill>.md. Unknown skill names are left as-is with a warning.
inline_skills() {
    local body_file="$1"
    local skills_dir="$2"
    # Collect referenced skill names, deduplicated, preserving order
    local skills
    skills=$( { grep -oE '\$\{SUPERPOWERS_SKILLS_DIR\}/[a-zA-Z0-9_-]+/SKILL\.md' "${body_file}" || true; } \
             | sed -E 's|.*/([a-zA-Z0-9_-]+)/SKILL\.md|\1|' \
             | awk '!seen[$0]++')
    cat "${body_file}"
    if [[ -n "${skills}" ]]; then
        echo
        echo "---"
        echo
        echo "# Inlined Superpowers Skills"
        echo
        echo "These are the bodies of the superpowers skills referenced above, inlined for environments (Copilot) that cannot load them at runtime."
        echo
        local skill
        while IFS= read -r skill; do
            local skill_file="${skills_dir}/${skill}.md"
            if [[ -f "${skill_file}" ]]; then
                echo "## Inlined skill: ${skill}"
                echo
                cat "${skill_file}"
                echo
            else
                echo "## Inlined skill: ${skill} (NOT FOUND)" >&2
                echo "<!-- WARNING: skills-inlined/${skill}.md missing; see _body/README.md -->"
                echo
            fi
        done <<< "${skills}"
    fi
}

emit_claude_wrapper() {
    local role="$1" body_file="$2" out="$3"
    local desc="${CLAUDE_DESCRIPTION[${role}]:-Agent: ${role}}"
    local tools="${CLAUDE_TOOLS[${role}]:-Read, Bash}"
    local model="${CLAUDE_MODEL[${role}]:-inherit}"
    {
        echo "---"
        echo "name: ${role}"
        echo "description: ${desc}"
        echo "tools: ${tools}"
        echo "model: ${model}"
        echo "effort: ${CLAUDE_EFFORT[${role}]:-medium}"
        if [[ -n "${CLAUDE_ISOLATION[${role}]:-}" ]]; then
            echo "isolation: ${CLAUDE_ISOLATION[${role}]}"
        fi
        local scope="${CLAUDE_WRITE_SCOPE[${role}]:-}"
        if [[ "${tools}" == *Bash* || -n "${scope}" ]]; then
            echo "hooks:"
            echo "  PreToolUse:"
        fi
        if [[ "${tools}" == *Bash* ]]; then
            # Per-agent Bash guard (hooks/guard_bash.py). The role decides the
            # policy: e.g. only oncall-engineer may call gh/az directly or push.
            # `|| exit 2` keeps it fail-closed: no Python means Bash is blocked
            # (a missing interpreter would otherwise be a non-blocking error).
            echo "    - matcher: \"Bash\""
            echo "      hooks:"
            echo "        - type: command"
            echo "          command: 'python \"\${CLAUDE_PROJECT_DIR}/.claude/hooks/guard_bash.py\" --role ${role} || exit 2'"
        fi
        if [[ -n "${scope}" ]]; then
            # Write/Edit confined to the role's globs (hooks/guard_write_scope.py).
            # read -a splits on spaces without glob expansion (tests/** must stay literal).
            local glob args="" globs=()
            read -r -a globs <<< "${scope}"
            for glob in "${globs[@]}"; do args+=" --allow '${glob}'"; done
            echo "    - matcher: \"Write|Edit\""
            echo "      hooks:"
            echo "        - type: command"
            echo "          command: \"python \\\"\${CLAUDE_PROJECT_DIR}/.claude/hooks/guard_write_scope.py\\\"${args} || exit 2\""
        fi
        echo "---"
        echo
        cat "${body_file}"
    } > "${out}"
}

emit_copilot_chatmode() {
    local role="$1" body_file="$2" skills_dir="$3" out="$4"
    local desc="${CLAUDE_DESCRIPTION[${role}]:-Agent: ${role}}"
    local tools="${COPILOT_TOOLS[${role}]:-['codebase', 'terminal']}"
    {
        echo "---"
        echo "description: ${desc}"
        echo "tools: ${tools}"
        echo "---"
        echo
        inline_skills "${body_file}" "${skills_dir}"
    } > "${out}"
}

# ── Main ─────────────────────────────────────────────────────────────────────
shopt -s nullglob
count=0
for body in "${BODY_DIR}"/*.body.md; do
    role="$(basename "${body}" .body.md)"
    emit_claude_wrapper  "${role}" "${body}" "${AGENTS_OUT}/${role}.md"
    emit_copilot_chatmode "${role}" "${body}" "${SKILLS_DIR}" "${CHATMODES_OUT}/${role}.chatmode.md"
    count=$((count + 1))
done

echo "build-prompts: assembled ${count} role(s) → ${AGENTS_OUT} + ${CHATMODES_OUT}"

# ── Rules → Copilot instructions ─────────────────────────────────────────────
# rules/<name>.md is the single source of the coding standards. Claude Code
# reads it as .claude/rules/<name>.md (frontmatter `paths:` scopes it). Copilot
# gets the same text twice: path-scoped .instructions.md files (applyTo), and
# one global copilot-instructions.md concatenating every rule.

# Print a rule's body (everything after a leading --- frontmatter block).
rule_body() {
    awk 'NR==1 && $0=="---" {fm=1; next} fm && $0=="---" {fm=0; next} !fm' "$1" \
        | awk 'NF {found=1} found'   # drop leading blank lines
}

# Print a rule's paths as a comma-separated applyTo value ("**" if none).
rule_apply_to() {
    local globs
    globs="$(awk 'NR==1 && $0=="---" {fm=1; next} fm && $0=="---" {exit}
                  fm && /^[[:space:]]*-[[:space:]]*/ {
                      sub(/^[[:space:]]*-[[:space:]]*/, ""); gsub(/"/, ""); print }' "$1" \
             | paste -sd, -)"
    echo "${globs:-**}"
}

if [[ -d "${RULES_DIR}" ]]; then
    mkdir -p "${COPILOT_OUT}/copilot/instructions"
    rules_count=0
    {
        echo "---"
        echo "applyTo: '**'"
        echo "---"
        echo
        echo "<!-- GENERATED by scripts/build-prompts.sh from rules/*.md — edit the rules, not this file. -->"
        echo
        echo "# Copilot Instructions (applies globally)"
        for rule in "${RULES_DIR}"/*.md; do
            echo
            rule_body "${rule}"
        done
    } > "${COPILOT_OUT}/copilot-instructions.md"
    for rule in "${RULES_DIR}"/*.md; do
        name="$(basename "${rule}" .md)"
        {
            echo "---"
            echo "applyTo: '$(rule_apply_to "${rule}")'"
            echo "---"
            echo
            rule_body "${rule}"
        } > "${COPILOT_OUT}/copilot/instructions/${name}.instructions.md"
        rules_count=$((rules_count + 1))
    done
    echo "build-prompts: ${rules_count} rule(s) → copilot-instructions.md + copilot/instructions/"
fi
