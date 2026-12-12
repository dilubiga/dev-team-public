#!/usr/bin/env bats
# env.sh: TRACKER_FILE_ROOT must point at the main checkout from a worktree.

setup() {
    PLAYBOOK="$(cd "${BATS_TEST_DIRNAME}/../.." && pwd)"
    WORK="$(mktemp -d)"
    MAIN="${WORK}/main"
    mkdir -p "${MAIN}/.claude"
    cp "${PLAYBOOK}/templates/env.sh.template" "${MAIN}/.claude/env.sh"
    git -C "${MAIN}" init -q
    git -C "${MAIN}" -c user.name=t -c user.email=t@example.invalid commit -q --allow-empty -m init
    git -C "${MAIN}" add .claude/env.sh
    git -C "${MAIN}" -c user.name=t -c user.email=t@example.invalid commit -q -m env
    git -C "${MAIN}" worktree add -q "${WORK}/wt" -b wt
    unset TRACKER_FILE_ROOT
    export SUPERPOWERS_SKILLS_DIR="${PLAYBOOK}"   # silence the skills warning
}

teardown() {
    rm -rf "${WORK}"
}

resolve_from() {
    bash -c "unset TRACKER_FILE_ROOT; source '$1/.claude/env.sh' >/dev/null 2>&1; printf '%s' \"\${TRACKER_FILE_ROOT}\""
}

@test "env.sh: main checkout resolves its own tracker/" {
    run resolve_from "${MAIN}"
    [ "$status" -eq 0 ]
    [ "$output" = "$(cd "${MAIN}" && pwd -P)/tracker" ] || [ "$output" = "${MAIN}/tracker" ]
}

@test "env.sh: a worktree resolves the MAIN checkout's tracker/" {
    run resolve_from "${WORK}/wt"
    [ "$status" -eq 0 ]
    [ "$output" = "$(cd "${MAIN}" && pwd -P)/tracker" ] || [ "$output" = "${MAIN}/tracker" ]
}

@test "env.sh: an exported TRACKER_FILE_ROOT is respected" {
    run bash -c "export TRACKER_FILE_ROOT=/custom; source '${WORK}/wt/.claude/env.sh' >/dev/null 2>&1; printf '%s' \"\${TRACKER_FILE_ROOT}\""
    [ "$output" = "/custom" ]
}
