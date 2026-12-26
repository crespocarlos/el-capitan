---
name: onboard-repo
description: "Use when the user asks to set up or onboard a repository for el-capitan, or when `elcap doctor` or `repo_facts` shows a repository has none of the blocks: drafts the AGENTS.md settings el-capitan reads, from what the repository already contains."
---

# Onboard a repository

A repository tells el-capitan four things in its root `AGENTS.md`: which MCP servers to use, which
paths always get a full review, how to set a worktree up, and how to test. Nothing else reads the
repository for them, so a repository without them is reviewed and verified on defaults. This skill
drafts the four from the repository's own files and writes them after the user approves.

Every command written is one seen in the repository (a README line, a CI step, a script or manifest
entry). A command not found there is left out and named as missing; a guessed one is run by every
later agent.

## Step 1: Read

- `repo_facts` for `root`, and `repo_facts(field="mcp")` for the servers per role now in force.
- The root `AGENTS.md` (or `CLAUDE.md`), if any: keep its text, and note which of the four it holds.
- The README, the CI workflows, and the manifest or task runner that holds commands (`package.json`,
  `Makefile`, `pyproject.toml`, `justfile`, a `scripts/` directory).
- The directory listing at depth two, to find prompt files, hooks, auth, migrations, secrets handling
  and other code where a slip is costly.

## Step 2: Draft

The format of each block, with examples, is in [blocks](references/blocks.md). Draft only what the
evidence supports:

1. `mcp:` — only servers `repo_facts(field="mcp")` lists and `elcap doctor` reports as available
   (its `mcp` lines). Without a listed server, omit the line and say how the owner adds one
   (`elcap doctor --mcp`).
2. `full_review:` — regexes for the directories from Step 1 that need a full review.
3. `## Bootstrap` — the real setup command from the README or CI, or `None` when the repository has
   no setup step.
4. `## Tests` — the real test, lint and type-check commands, from CI first, then the manifest.

## Step 3: Approve, then write

Show the draft as the text to add, beside what the repository already has, and name each source
(`README.md:12`, `.github/workflows/ci.yml`). Write nothing until the user approves; apply their
edits first. Then add the blocks with the edit tool, leaving existing text as it is. When a block
exists, propose a change to it instead of a second copy.

## Step 4: Confirm

Run `elcap doctor` and `repo_facts(field="mcp")`. Report each setting now read, and each doctor
line that still warns about this repository with its cause. Leave warnings about the machine to the
owner. A check that did not run is reported as unverified.
