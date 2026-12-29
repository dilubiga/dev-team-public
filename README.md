# dev-team-public

A team of seven AI agents for [Claude Code](https://code.claude.com/docs), driven by one command. You write a ticket in plain words; the team turns it into a specification, tests, code, a review and documentation. You approve the tests before the code is written, and the commit at the end.

```
your ticket → PM: spec → QA: acceptance tests → you approve
            → engineer: code → review → QA: verdict → PM: acceptance → docs → you approve the commit
```

**What makes it more than prompts:** Python hooks limit what each role can write, a role cannot say "done" without a green test run on the final code, and each run has a dollar ceiling.

## Start here

| You want to | Read |
|---|---|
| Start a project, step by step, no experience needed (in French) | [docs/demarrer-un-projet.md](docs/demarrer-un-projet.md) |
| The same, shorter, in English; GitHub and Azure trackers | [agent-playbook/README.md](agent-playbook/README.md#quick-start) |
| Upgrade a project that has an older version (in French) | [docs/upgrade-existing-project.md](docs/upgrade-existing-project.md) |
| Know every value to fill in | [agent-playbook/USER-INPUTS.md](agent-playbook/USER-INPUTS.md) |
| Understand the pipeline | [agent-playbook/process/PROCESS.md](agent-playbook/process/PROCESS.md) |

## What is in this repository

| Folder | Content |
|---|---|
| `agent-playbook/` | The framework: agents, skills, hooks, scripts, templates |
| `examples/bs-demo/` | A small Black-Scholes pricer the team is tried on |
| `docs/` | Guides, design decisions, demo reports. Mostly in French |

## State

Version 0.9. One complete ticket has been through the pipeline with real agents, on Linux with the file tracker. Not tried yet: a complete ticket on Windows, with a GitHub or Azure tracker, or several tickets at once. The details are in [docs/HANDOFF.md](docs/HANDOFF.md).

GitHub Copilot gets the same instructions, but not the hooks: the limits above only hold in Claude Code.

## Work on the framework

From `agent-playbook/`: `make deps-ci` once, in a virtual environment, then `make lint`, `make test` and, after the commit, `make check`. None of them calls a paid model. `bats` and `shellcheck` must be installed. `main` only takes pull requests with a green CI.

## License

[MIT](LICENSE)
