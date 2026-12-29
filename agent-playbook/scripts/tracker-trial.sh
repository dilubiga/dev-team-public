#!/usr/bin/env bash
# tracker-trial.sh — Walk one test ticket through every state, on the tracker of this project.
#
# The unit tests use stand-ins for `gh` and `az`. This runs the same verbs against the real
# service: it creates one ticket titled "[tracker trial]", moves it through every state, blocks and
# unblocks it, closes it, and reads the answer back after each step. The ticket stays, closed.
#
# Usage, from the project's root:
#   bash <dev-team>/scripts/tracker-trial.sh           # says where it will write, and asks first
#   bash <dev-team>/scripts/tracker-trial.sh --pause   # also waits after each step, to look at the web page
#   bash <dev-team>/scripts/tracker-trial.sh --yes     # does not ask
#
# Exit codes: 0 every step was read back as expected, 1 a step was not, 2 not run.
set -uo pipefail

ask=1 pause=""
for arg in "$@"; do
    case "$arg" in
        --yes) ask="" ;;
        --pause) pause=1 ;;
        *) echo "tracker-trial: unknown option '$arg'" >&2; exit 2 ;;
    esac
done

if [[ -f .claude/env.sh ]]; then
    # shellcheck disable=SC1091
    source .claude/env.sh || exit 2
elif [[ -f .claude/project.env ]]; then
    # Plugin layout: the project keeps only its settings.
    DEV_TEAM_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
    # shellcheck disable=SC2034  # read by env.sh.template
    DEV_TEAM_PROJECT="$PWD"
    # shellcheck disable=SC1091
    source "${DEV_TEAM_ROOT}/templates/env.sh.template" || exit 2
else
    echo "tracker-trial: run it from the root of a project that has .claude/project.env" >&2
    exit 2
fi

case "${TRACKER_BACKEND}" in
    github-issues) where="GitHub ${GH_OWNER:-?}/${GH_REPO:-?}, board ${GH_PROJECT_NUMBER:-(none)}" ;;
    azure-boards)  where="Azure DevOps ${AZ_ORG:-?}, project ${AZ_PROJECT:-?}" ;;
    *)             where="files in ${TRACKER_FILE_ROOT:-tracker}/" ;;
esac
echo "This creates one ticket, moves it through every state and closes it."
echo "Where: ${where}"
if [[ -n "$ask" ]]; then
    read -r -p "Go on? [y/N] " answer
    [[ "$answer" == [yY]* ]] || { echo "Nothing was done."; exit 2; }
fi

failed=0
report() {  # Args: <what> <expected> <got>
    if [[ "$2" == "$3" ]]; then
        printf 'ok    %s\n' "$1"
    else
        printf 'KO    %s: expected "%s", got "%s"\n' "$1" "$2" "$3"
        failed=$((failed + 1))
    fi
}
field() { tracker_view_issue --id "$id" | sed -n "s/^$1: *//p" | head -n 1; }
listed() { tracker_list_issues --state "$1" | cut -f 1 | grep -cx -- "$id"; }

column() {
    # What the board itself shows, which is not what the labels or tags say.
    case "${TRACKER_BACKEND}" in
        github-issues)
            [[ -n "${GH_PROJECT_NUMBER:-}" ]] || { echo "(no board)"; return; }
            gh project item-list "${GH_PROJECT_NUMBER}" --owner "${GH_OWNER}" --limit 1000 --format json \
                | jq -r --argjson n "${id#\#}" '.items[] | select(.content.number == $n) | .pipeline // "(empty)"' ;;
        azure-boards)
            _tracker_azure_az boards work-item show --id "${id#\#}" --output json | jq -r '.fields["System.State"]' ;;
        *) echo "-" ;;
    esac
}

step() {  # Args: <expected state>
    report "state $1" "$1" "$(field STATE)"
    report "found in the queue $1" 1 "$(listed "$1")"
    echo "      board column: $(column)"
    [[ -z "$pause" ]] || read -r -p "      Look at the web page, then press Enter. " _
}

id="$(tracker_create_issue --title "[tracker trial] $(date +%Y-%m-%d) safe to delete" \
    --body $'First line of the trial.\n\n- a list item\n- another with <angle brackets>' \
    --type infra --priority low --role pm --state needs-grooming)" || { echo "KO    create"; exit 1; }
echo "ok    created ${id}"
step needs-grooming
report "priority" "low" "$(field PRIORITY)"
# A here-string, not a pipe: with pipefail, grep -q would stop the reader early.
body="$(tracker_view_issue --id "$id")"
report "body kept, brackets included" 1 "$(grep -c 'with <angle brackets>' <<<"$body")"

for state in ready-for-dev in-progress ready-for-qa rework-needed; do
    tracker_transition --id "$id" --to-state "$state" || failed=$((failed + 1))
    step "$state"
done
tracker_transition --id "$id" --to-state ready-for-qa --qa-cycle 2 || failed=$((failed + 1))
step ready-for-qa

tracker_comment_issue --id "$id" --body $'## Trial comment\nsecond line' || failed=$((failed + 1))
comments="$(tracker_view_issue_comments --id "$id")"
report "comment read back" 1 "$(grep -c 'second line' <<<"$comments")"

tracker_block_issue --id "$id" --comment "Trial question?" || failed=$((failed + 1))
step blocked
report "out of the queue ready-for-qa while blocked" 0 "$(listed ready-for-qa)"
tracker_unblock_issue --id "$id" || failed=$((failed + 1))
if [[ "${TRACKER_BACKEND}" != "file" ]]; then
    report "role restored" "qa" "$(field ROLE)"
fi

for state in ready-for-acceptance ready-for-docs; do
    tracker_transition --id "$id" --to-state "$state" || failed=$((failed + 1))
    step "$state"
done
tracker_close_issue --id "$id" --comment "End of the trial." || failed=$((failed + 1))
step "done"

echo
if (( failed )); then
    echo "tracker-trial: ${failed} check(s) failed. The ticket ${id} stays, for you to look at."
    exit 1
fi
echo "tracker-trial: every step was read back. On the web page, check that the board followed. ${id} can be deleted."
