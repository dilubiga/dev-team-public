# Canonical Agent Bodies

Each `<role>.body.md` is the **single source of truth** for that role's prompt.
`scripts/build-prompts.sh` assembles two outputs from each body:

- `agents/<role>.md` — Claude Code agent (with Claude frontmatter)
- `chatmodes/<role>.chatmode.md` — VS Code Copilot chat mode (with Copilot
  frontmatter; a `superpowers:<skill>` reference is expanded
  inline when `skills-inlined/<skill>.md` exists, else the prompt says where to read it)

## Editing

1. Edit `_body/<role>.body.md`.
2. Run `make build`.
3. Commit `_body/`, `agents/`, and `chatmodes/` together.

CI (`.github/workflows/ci.yml`) runs `make check`, which re-runs `make build`
and fails if the working tree changes — so a forgotten step 2 can't merge.

## Frontmatter is owned by the build script

Do **not** add frontmatter to body files. The wrapper frontmatter lives in
`scripts/build-prompts.sh` and is the only place tool-name (`tools:`) lists
should change.
