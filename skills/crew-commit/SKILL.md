---
name: crew-commit
description: "Only when the message starts with 'crew commit': generate a semantic commit message and commit."
---

**Workflow**: build | **Stage**: commit

# Semantic Commit

## When Invoked

### Step 1: Gather context (parallel)

Make these calls together: `git diff --staged --stat` (size and file list),
`crew_repo_facts(root, field="staged")` (the scope check's list), and
`crew_task_context(root, artifacts="spec,review", max_chars=4000)`, whose `task_dir` is `TASK_DIR` (empty
outside a task).

If nothing staged, run `git status --short` and show the user what's unstaged. Ask which files to
stage — never `git add -A` without explicit approval (it can pick up .env files, debug logs, scratch
files).

### Step 2: Read the diff (fast path first)

**Fast path — use when the task has a review AND the reviewed tree is unchanged since the review:**

The review records the identity it approved. Compare `crew_repo_facts(root, field="head")` with its
`Reviewed at:` line, the sorted `staged` list with its `### Files reviewed`, and require
`crew_repo_facts(root, field="staged_dirty")` to be empty: an edited-but-restaged file keeps the same staged
name set, so the file list alone cannot prove the review still applies. Any mismatch (new file,
removed file, different path, new commits, or unstaged edits) → fall back to slow path.

If the file set matches: use the returned review and spec for intent context. Skip reading the full
diff unless the review summary is insufficient to determine type and scope. A `TRUNCATED` review keeps
its end, where the identity fields live; a truncated spec is asked for again with a larger
`max_chars`.

**Slow path — use when the task has no review:**

Read the full staged diff: `git diff --staged`. Use the returned SPEC.md when present for intent
context.

## Commit Message Format

Single line. [Conventional Commits](https://www.conventionalcommits.org/):

```
<type>(<scope>): <imperative description>
```

Examples:

```
feat(evals): convert feature duplication evaluators to createPrompt pattern
fix(streams): handle empty feature array in duplication check
refactor(synthtrace): extract template generation into separate module
test(evals): add semantic uniqueness evaluator coverage
chore(deps): bump @acme/inference-common to 1.4.0
```

### Types

- `feat` — new feature or capability
- `fix` — bug fix
- `refactor` — code change that neither fixes a bug nor adds a feature
- `test` — adding or updating tests
- `chore` — maintenance, dependency updates, config changes
- `docs` — documentation only
- `perf` — performance improvement

### Rules

- Imperative mood ("add", not "added" or "adds")
- No period at the end
- Max 72 characters total
- Scope from the primary directory or module changed, lowercase
- If SPEC.md exists, the message should reflect its goal
- Never multi-line for branch commits — the PR description carries the context

### Step 2b: Out-of-scope check

Before proposing the commit message, check for out-of-scope modifications. `TASK_DIR` was already
resolved in Step 1.

With a task:

1. List currently modified files: `git diff --name-only HEAD`
2. For each modified file whose name (basename or relative path) does **not** appear as a literal
   string in the returned spec, emit: "Out-of-scope warning: [file] was modified but is not
   referenced in SPEC.md."

Surface all warnings before proposing the commit message. The user decides whether to proceed,
remove the files from staging, or update the spec.

### Step 2c: Gates

Run the repository's gates as its CI does: `crew_task_verify(repo=<the checkout's root>,
task_dir=TASK_DIR)` (a pass on an unchanged tree is reused; no task: omit `task_dir`). It reads the
commands from the base branch, never the PR head, and returns a `verdict` with the `<name> exit=<N>`
lines: `pass` commits; `failed` blocks (show the lines, do not commit, ask); `not_verified` is
neither (show its first line and ask once); `running` waits; `error` means verify itself failed (show
it, do not commit, ask).

### Step 3: Commit

Generate the message. Then:

**Auto-commit (default)** — a message that starts with `crew commit` approves committing (any other
invocation pauses). If all of the following are true, commit immediately:
- Message follows `type(scope): description` format
- Message is ≤72 characters
- No out-of-scope warnings from Step 2b
- Type and scope were unambiguously derivable from the diff/SPEC/REVIEW
- verify's verdict was `pass` (Step 2c)

```bash
git commit -m "<the message>"
```

Show the committed message after: `Committed: <hash> — <message>`

**Pause for approval** — only when one or more of these is true:
- Type or scope is ambiguous (multiple plausible options)
- Out-of-scope files detected (Step 2b warnings)
- Message would exceed 72 characters
- The diff touches an unusual combination of areas with no clear single scope
- verify's verdict was not `pass` (Step 2c): act on it as that step says before any commit

In pause mode, show the proposed message and ask: "Look good?" before committing.

After a successful commit in a task, log it: a commit does not change pipeline state, so this is a
`METRIC` audit line, not a `TRANSITION`: `crew_task_log(task_dir=TASK_DIR, metric=["commit",
"sha=<crew_repo_facts(root, field="head_short")>"])`.

## Plain-language gates

Use plain language before:

- Presenting the commit message for confirmation (pause mode only; auto-commit shows the message
  after committing) — show the full message verbatim, not compressed; the user is approving the
  exact text that will be permanent in git history
- Any `git commit --amend` operation — state clearly it rewrites the last commit

Continue after the user approves the message.

If a PR is already open for this branch, push the commit directly instead of opening a new one.

> Next: <the `next` of `crew_next_step(root, task_dir, stage="commit")`>
