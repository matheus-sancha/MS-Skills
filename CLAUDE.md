# MS-Skills: rules for agent sessions

This repo is the `ms-skills` plugin: a library of short Markdown skills. These rules bind every session that changes it.

## Writing a skill

- Follow [CONTRIBUTING.md](./CONTRIBUTING.md) and [docs/authoring-guide.md](./docs/authoring-guide.md) for every skill change: layout, frontmatter, naming and the PR checklist.
- Use the `skill-creator` skill when writing or reworking a skill.
- Refer to another skill by name, never as a bare slash command.

## What goes under `skills/`

Everything under `skills/` installs as a live skill. Only `SKILL.md` and its UPPERCASE reference files go there.

- No code dependencies, no `package.json`, no build output.
- Engine code belongs in its own repo. The `visualize` skill's engine lives in `matheus-sancha/MS-Visualize`.

## Before opening a PR

Run `bash scripts/validate.sh`. It must pass; CI runs the same check on every PR.

## This repo is public

Nothing goes into a file, commit, issue or PR here that shouldn't be public:

- no team-internal details (other repos' contents, issues or workflows),
- nothing about Matheus's employer,
- no finance data,
- no secrets: keys and tokens live in environment settings, never in the repo.
