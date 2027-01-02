# MS-Skills: rules for agent sessions

This repo is the `ms-skills` plugin: a library of short Markdown skills. These rules bind every session that changes it.

## Writing a skill

- Follow [CONTRIBUTING.md](./CONTRIBUTING.md) and [docs/authoring-guide.md](./docs/authoring-guide.md) for every skill change: layout, frontmatter, naming and the PR checklist.
- Use the `skill-creator` skill when writing or reworking a skill.

## What goes under `skills/`

Everything under `skills/` installs as a live skill. Only `SKILL.md`, its UPPERCASE reference files and, where the skill runs code, a flat `scripts/` folder of standard-library Python go there.

- No code dependencies: no dependency manifest (`requirements.txt`, `pyproject.toml`, `package.json`, `setup.py`), no third-party packages, no build output. The one exception, approved by the owner: `skills/engineering/dfx-review/scripts/draw_pages.py` may import `pypdf` and `reportlab` when they are already there. It installs nothing, and every other script stays standard library only.
- Tests for a skill's scripts live outside `skills/`, in `tests/<skill-name>/`.
- Engine code belongs in its own repo. The `visualize` skill's engine lives in `matheus-sancha/MS-Visualize`.

## Before opening a PR

Run `bash scripts/validate.sh` and `bash scripts/test.sh`. Both must pass; CI runs the same checks on every PR.

## This repo is public

Nothing goes into a file, commit, issue or PR here that shouldn't be public:

- no team-internal details (other repos' contents, issues or workflows),
- nothing about Matheus's employer,
- no finance data,
- no secrets: keys and tokens live in environment settings, never in the repo.
