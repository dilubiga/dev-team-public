#!/usr/bin/env bats
# Tests for scripts/build-prompts.sh

setup() {
    REPO_ROOT="$(cd "$(dirname "$BATS_TEST_FILENAME")/../../.." && pwd)"
    SCRIPT="${REPO_ROOT}/agent-playbook/scripts/build-prompts.sh"
    TMPDIR="$(mktemp -d)"
    BODY_DIR="${TMPDIR}/agents/_body"
    SKILLS_DIR="${TMPDIR}/skills-inlined"
    AGENTS_OUT="${TMPDIR}/agents"
    CHATMODES_OUT="${TMPDIR}/chatmodes"
    mkdir -p "${BODY_DIR}" "${SKILLS_DIR}"
    cp "${REPO_ROOT}/agent-playbook/scripts/tests/fixtures/sample.body.md" \
       "${BODY_DIR}/sample.body.md"
    cp "${REPO_ROOT}/agent-playbook/scripts/tests/fixtures/sample.skill.md" \
       "${SKILLS_DIR}/sample.md"
}

teardown() { rm -rf "${TMPDIR}"; }

@test "build-prompts: emits a Claude wrapper with Claude frontmatter" {
    run bash "${SCRIPT}" \
        --body-dir  "${BODY_DIR}" \
        --skills-dir "${SKILLS_DIR}" \
        --agents-out "${AGENTS_OUT}" \
        --chatmodes-out "${CHATMODES_OUT}"
    [ "$status" -eq 0 ]
    [ -f "${AGENTS_OUT}/sample.md" ]
    grep -q '^name: sample$' "${AGENTS_OUT}/sample.md"
    grep -q '^tools: ' "${AGENTS_OUT}/sample.md"
    grep -q '^model: sonnet$' "${AGENTS_OUT}/sample.md"
    grep -q '^effort: low$' "${AGENTS_OUT}/sample.md"
    ! grep -q 'inherit' "${AGENTS_OUT}/sample.md"
    # The role guards live in settings.json: a plugin's agents ignore frontmatter hooks
    [ "$(grep -c '^hooks:' "${AGENTS_OUT}/sample.md")" -eq 0 ]
}

@test "build-prompts: emits a Copilot chatmode with Copilot frontmatter" {
    run bash "${SCRIPT}" \
        --body-dir "${BODY_DIR}" --skills-dir "${SKILLS_DIR}" \
        --agents-out "${AGENTS_OUT}" --chatmodes-out "${CHATMODES_OUT}"
    [ "$status" -eq 0 ]
    [ -f "${CHATMODES_OUT}/sample.chatmode.md" ]
    grep -q '^description: ' "${CHATMODES_OUT}/sample.chatmode.md"
    grep -q "^tools: \['" "${CHATMODES_OUT}/sample.chatmode.md"
    # Claude-only `name:` field must be absent in the Copilot variant
    ! grep -q '^name: ' "${CHATMODES_OUT}/sample.chatmode.md"
}

@test "build-prompts: inlines skill references in the Copilot variant only" {
    run bash "${SCRIPT}" \
        --body-dir "${BODY_DIR}" --skills-dir "${SKILLS_DIR}" \
        --agents-out "${AGENTS_OUT}" --chatmodes-out "${CHATMODES_OUT}"
    [ "$status" -eq 0 ]
    # Sentinel string lives inside fixtures/sample.skill.md
    grep -q 'INLINED-SKILL-MARKER' "${CHATMODES_OUT}/sample.chatmode.md"
    ! grep -q 'INLINED-SKILL-MARKER' "${AGENTS_OUT}/sample.md"
    # The Claude variant keeps the original skill reference
    grep -q 'superpowers:sample' "${AGENTS_OUT}/sample.md"
    ! grep -q 'git clone' "${AGENTS_OUT}/sample.md"
    # A skill without a snapshot: the Copilot variant says where to read it
    grep -q '~/superpowers/skills/<skill>/SKILL.md' "${CHATMODES_OUT}/sample.chatmode.md"
}

@test "build-prompts: is idempotent" {
    bash "${SCRIPT}" \
        --body-dir "${BODY_DIR}" --skills-dir "${SKILLS_DIR}" \
        --agents-out "${AGENTS_OUT}" --chatmodes-out "${CHATMODES_OUT}"
    sha1_a=$(sha1sum "${AGENTS_OUT}/sample.md" "${CHATMODES_OUT}/sample.chatmode.md")
    bash "${SCRIPT}" \
        --body-dir "${BODY_DIR}" --skills-dir "${SKILLS_DIR}" \
        --agents-out "${AGENTS_OUT}" --chatmodes-out "${CHATMODES_OUT}"
    sha1_b=$(sha1sum "${AGENTS_OUT}/sample.md" "${CHATMODES_OUT}/sample.chatmode.md")
    [ "${sha1_a}" = "${sha1_b}" ]
}

@test "build-prompts: turns rules/ into Copilot instructions (applyTo from paths)" {
    RULES_DIR="${TMPDIR}/rules"; COPILOT_OUT="${TMPDIR}/copilot-out"
    mkdir -p "${RULES_DIR}"
    printf -- '---\npaths:\n  - "**/*.py"\n  - "tests/**"\n---\n\n# Py rule\n\n- be typed\n' > "${RULES_DIR}/py.md"
    printf -- '# Always rule\n\n- ask when unsure\n' > "${RULES_DIR}/always.md"

    run bash "${SCRIPT}" --body-dir "${BODY_DIR}" --skills-dir "${SKILLS_DIR}" \
        --agents-out "${AGENTS_OUT}" --chatmodes-out "${CHATMODES_OUT}" \
        --rules-dir "${RULES_DIR}" --copilot-out "${COPILOT_OUT}"
    [ "$status" -eq 0 ]

    grep -qx "applyTo: '\*\*/\*.py,tests/\*\*'" "${COPILOT_OUT}/copilot/instructions/py.instructions.md"
    grep -qx "applyTo: '\*\*'" "${COPILOT_OUT}/copilot/instructions/always.instructions.md"
    ! grep -q '^paths:' "${COPILOT_OUT}/copilot/instructions/py.instructions.md"
    grep -q '^- be typed$' "${COPILOT_OUT}/copilot-instructions.md"
    grep -q '^- ask when unsure$' "${COPILOT_OUT}/copilot-instructions.md"
}
