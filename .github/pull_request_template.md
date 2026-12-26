<!-- Title: a Conventional Commit (`feat: ...`, `fix: ...`); release-please builds the changelog from it. -->

## What and why

## How it was checked

<!-- The commands you ran (CONTRIBUTING.md lists the CI checks) and anything you verified by hand. -->

- [ ] `bash evals/test.sh -n auto`
- [ ] `uv run elcap-lint.py --budget`
- [ ] Tests follow the testing policy (`skills/testing/SKILL.md`)
- [ ] A removed or renamed command has no caller or doc left
