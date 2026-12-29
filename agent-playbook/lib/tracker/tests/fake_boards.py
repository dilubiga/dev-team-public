#!/usr/bin/env python3
"""Stand-ins for `gh` and `az` that remember tickets and refuse what the real tools refuse.

Installed on PATH as `gh` or `az`; the tickets live in $FAKE_BOARDS (JSON). The options are the
documented ones: an unknown option fails, as in the real tool. That is the point: the first
versions of these stand-ins accepted anything, and hid commands that could never work.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import unquote, urlparse

STORE = Path(os.environ["FAKE_BOARDS"])
LABELS = {f"role-{r}" for r in ("pm", "swe", "qa", "oncall", "techwriter", "human")} | {
    "needs-grooming", "ready-for-dev", "in-progress", "ready-for-qa", "ready-for-acceptance", "ready-for-docs",
    "rework-needed", "backlog", "blocked", "priority-high", "priority-medium", "priority-low",
    "type-feature", "type-bugfix", "type-refactor", "type-infra", "qa-cycle-1", "qa-cycle-2", "qa-cycle-3"}
AZURE_STATES = {"New", "Active", "Resolved", "Closed"}
DEVOPS = "499b84ac-1321-427f-aa17-267ca6975798"


def options(command: str, *names: str, **extra: dict) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog=command, allow_abbrev=False)
    for name in names:
        parser.add_argument(f"--{name}", **extra.get(name.replace("-", "_"), {}))
    return parser


def die(message: str) -> None:
    print(message, file=sys.stderr)
    raise SystemExit(1)


def show(data: object, args: argparse.Namespace) -> None:
    """Print the fields asked with --json, through --jq when it is given."""
    picked = args.json.split(",")

    def pick(item: dict) -> dict:
        return {name: item[name] for name in picked}

    text = json.dumps([pick(i) for i in data] if isinstance(data, list) else pick(data))
    if args.jq:
        text = subprocess.run(["jq", "-r", args.jq], input=text, capture_output=True, text=True, check=True).stdout
    sys.stdout.write(text if text.endswith("\n") or not text else text + "\n")


def gh(argv: list[str], db: dict) -> None:
    issues, board = db.setdefault("issues", {}), db.setdefault("board", {})
    group, command, rest = argv[0], argv[1], argv[2:]
    if group == "project":
        if command == "item-add":
            args = options("gh project item-add", "owner", "url", "format").parse_args(rest[1:])
            number = args.url.rsplit("/", 1)[1]
            board[number] = {}
            print(json.dumps({"id": f"ITEM_{number}"}))
        elif command == "item-list":
            args = options("gh project item-list", "owner", "limit", "format").parse_args(rest[1:])
            items = [{"id": f"ITEM_{n}", "content": {"number": int(n)}, "pipeline": c.get("FIELD_PIPELINE")}
                     for n, c in board.items()]
            print(json.dumps({"items": items[:int(args.limit or 30)]}))
        else:
            args = options("gh project item-edit", "id", "project-id", "field-id", "single-select-option-id",
                           "number").parse_args(rest)
            board[args.id.removeprefix("ITEM_")][args.field_id] = args.single_select_option_id or args.number
        return
    if command == "create":
        args = options("gh issue create", "repo", "title", "body", "label").parse_args(rest)
        labels = args.label.split(",")
        if set(labels) - LABELS:
            die(f"could not add label: {set(labels) - LABELS}")
        number = str(len(issues) + 1)
        issues[number] = {"number": int(number), "title": args.title, "body": args.body, "state": "OPEN",
                          "labels": [{"name": n} for n in labels], "comments": []}
        print(f"https://github.com/{args.repo}/issues/{number}")
        return
    if command == "list":
        args = options("gh issue list", "repo", "limit", "json", "jq", "label", "search", "state").parse_args(rest)
        wanted = set(args.label.split(",")) if args.label else set()
        # With a label, the real gh asks the search index, which lags: it still shows the previous labels.
        found = [i for i in issues.values() if i["state"] == (args.state or "open").upper()
                 and wanted <= {label["name"] for label in i.get("indexed", [])} and (args.search or "") in i["title"]]
        show(found[::-1][:int(args.limit or 30)], args)
        return
    issue = issues.get(rest[0]) or die("GraphQL: Could not resolve to an issue")
    rest = rest[1:]
    if command == "view":
        parser = options("gh issue view", "repo", "json", "jq")
        parser.add_argument("--comments", action="store_true")
        args = parser.parse_args(rest)
        if args.jq and not args.json:
            die("cannot use `--jq` without specifying `--json`")
        if not args.json:
            die("GraphQL: Projects (classic) is being deprecated (repository.issue.projectCards)")
        show(issue, args)
    elif command == "comment":
        args = options("gh issue comment", "repo", "body").parse_args(rest)
        issue["comments"].append({"author": {"login": "someone"}, "createdAt": "2026-01-01", "body": args.body})
    elif command == "edit":
        args = options("gh issue edit", "repo", "add-label", "remove-label").parse_args(rest)
        add, remove = (set(filter(None, (v or "").split(","))) for v in (args.add_label, args.remove_label))
        if (add | remove) - LABELS or add & remove:
            die(f"failed to update: labels {(add | remove) - LABELS or add & remove}")
        issue["indexed"] = issue["labels"]
        names = [label["name"] for label in issue["labels"] if label["name"] not in remove]
        issue["labels"] = [{"name": n} for n in names + sorted(add - set(names))]
    elif command == "close":
        options("gh issue close", "repo", "comment").parse_args(rest)
        issue["state"] = "CLOSED"
    else:
        die(f"unknown command {command}")


def az(argv: list[str], db: dict) -> None:
    items = db.setdefault("items", {})
    many = {"fields": {"nargs": "*", "default": []}, "only_show_errors": {"action": "store_true"}}
    common = ("org", "output", "only-show-errors")

    def write(item: dict, pairs: list[str]) -> None:
        for pair in pairs:
            name, value = pair.split("=", 1)
            if name == "System.State" and value not in AZURE_STATES:
                die(f"TF401320: Rule Error for field State. Value '{value}' is not in the list of supported values")
            if name == "System.Tags":
                value = "; ".join(sorted(filter(None, (t.strip() for t in re.split("[;,]", value)))))
            item["fields"][name] = int(value) if name.endswith(".Priority") else value

    if argv[0] == "rest":
        args = options("az rest", "method", "resource", "uri", "headers", "body", "output", "only-show-errors",
                       **many).parse_args(argv[1:])
        if args.resource != DEVOPS:
            die("Can't derive appropriate Azure AD resource from --url to acquire an access token")
        found = re.fullmatch(r"/testorg/([^/]+)/_apis/wit/workItems/(\d+)/comments", urlparse(args.uri).path)
        if not found or unquote(found[1]) != "Test Project" or " " in args.uri:
            die(f"Not Found({args.uri})")
        comments = items[found[2]]["comments"]
        if args.method == "POST":
            comments.append({"text": json.loads(args.body)["text"], "createdDate": "2026-01-01",
                             "createdBy": {"displayName": "Someone"}})
        else:
            print(json.dumps({"comments": comments[::-1]}))
        return
    command = " ".join(argv[1:3]) if argv[1] == "work-item" else argv[1]
    rest = argv[len(command.split()) + 1:]
    if command == "query":
        args = options("az boards query", "wiql", "project", *common, **many).parse_args(rest)
        if "CONTAINS WORDS" in args.wiql:
            die("TF51005: the operator CONTAINS WORDS cannot be used with the field System.Tags")
        tags = re.findall(r"\[System\.Tags\] CONTAINS '([^']+)'", args.wiql)
        state = re.search(r"\[System\.State\] (=|<>) '([^']+)'", args.wiql)
        title = re.search(r"\[System\.Title\] CONTAINS '([^']+)'", args.wiql)
        found = [i for i in items.values() if all(t in i["fields"]["System.Tags"] for t in tags)
                 and (not title or title[1] in i["fields"]["System.Title"])
                 and (i["fields"]["System.State"] == state[2]) == (state[1] == "=")]
        if found:  # az prints nothing for an empty answer
            print(json.dumps(found))
    elif command == "work-item create":
        args = options("az boards work-item create", "type", "title", "description", "area", "iteration", "fields",
                       "project", *common, **many).parse_args(rest)
        number = len(items) + 1
        item = items[str(number)] = {"id": number, "comments": [], "fields": {
            "System.Title": args.title, "System.Description": args.description, "System.State": "New"}}
        write(item, args.fields)
        print(json.dumps(item))
    elif command == "work-item show":
        args = options("az boards work-item show", "id", *common, **many).parse_args(rest)
        print(json.dumps(items.get(args.id) or die("TF401232: Work item does not exist")))
    elif command == "work-item update":
        args = options("az boards work-item update", "id", "fields", *common, **many).parse_args(rest)
        write(items[args.id], args.fields)
    else:
        die(f"'{command}' is misspelled or not recognized by the system.")


if __name__ == "__main__":
    database = json.loads(STORE.read_text(encoding="utf-8")) if STORE.exists() else {}
    log = os.environ.get("FAKE_BOARDS_LOG")
    if log:
        with open(log, "a", encoding="utf-8") as stream:
            stream.write(json.dumps(sys.argv[1:]) + "\n")
    {"gh": gh, "az": az}[Path(sys.argv[0]).name](sys.argv[1:], database)
    STORE.write_text(json.dumps(database), encoding="utf-8")
