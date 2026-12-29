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

# The desktop app starts without `source .venv/bin/activate`.
venv() {
    mkdir -p "$1/.venv/$2"
    printf '#!/bin/sh\necho "venv python: $*"\n' > "$1/.venv/$2/python"
    chmod +x "$1/.venv/$2/python"
}

python_from() {
    bash -c "source '$1/.claude/env.sh' >/dev/null 2>&1; run_pytest -q; printf '%s' \"\${VIRTUAL_ENV:-none}\""
}

@test "env.sh: the project's .venv is used without being activated" {
    venv "${MAIN}" bin
    run python_from "${MAIN}"
    [ "${lines[0]}" = "venv python: -m pytest -q" ]
    [ "${lines[1]}" = "${MAIN}/.venv" ]
}

@test "env.sh: a .venv made on Windows is found too" {
    venv "${MAIN}" Scripts
    run python_from "${MAIN}"
    [ "${lines[0]}" = "venv python: -m pytest -q" ]
}

@test "env.sh: a worktree uses the main checkout's .venv" {
    venv "${MAIN}" bin
    run python_from "${WORK}/wt"
    [ "${lines[0]}" = "venv python: -m pytest -q" ]
}

@test "env.sh: a space in the project's path is fine" {
    mv "${MAIN}" "${WORK}/my project"
    venv "${WORK}/my project" bin
    run python_from "${WORK}/my project"
    [ "${lines[0]}" = "venv python: -m pytest -q" ]
}

@test "env.sh: a broken .venv is reported and skipped" {
    mkdir -p "${MAIN}/.venv/bin"
    run bash -c "source '${MAIN}/.claude/env.sh' 2>&1 >/dev/null; run_py --version"
    [[ "${output}" == *"no working Python"* ]]
    [[ "${output}" == *"Python 3"* ]]
}

@test "env.sh: sourced twice, PATH gets .venv once" {
    venv "${MAIN}" bin
    run bash -c "source '${MAIN}/.claude/env.sh' >/dev/null 2>&1; source '${MAIN}/.claude/env.sh' >/dev/null 2>&1; echo \"\$PATH\" | tr ':' '\n' | grep -c '/.venv/bin\$'"
    [ "${output}" = "1" ]
}
