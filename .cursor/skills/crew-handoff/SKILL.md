---
name: crew-handoff
description: "Only when the message starts with 'crew handoff' (save) or 'crew handoff resume': save or resume working state across a context reset or a new session."
---

**Workflow**: any | **Stage**: session boundary

# Handoff

Preserve the state a fresh session needs, so it continues instead of re-deriving or redoing work.
Code, git, and task files stay authoritative; the handoff only points at them.

## Step 1: Location

`crew_task_context(root, artifacts="task_id,spec,progress,report,review,deferred,handoff",
max_chars=4000)` answers `TASK_DIR` and the task's artifacts. `HANDOFF` is `$TASK_DIR/HANDOFF.md`, or
without a task `/tmp/crew-handoff-<repo>/HANDOFF.md`, `<repo>` the last segment of `root`.

Without a task, session start does not announce the handoff; resume needs an explicit `crew handoff
resume`. Use available task artifacts as context; do not assume a resolved task contains a spec,
review, report, or prior handoff.

## Step 2: Save or resume

### Save (`crew handoff`)

Write `$HANDOFF` (overwrite) from the current session, git state, and task files:

```markdown
# Handoff — <YYYY-MM-DD HH:MM>

## Goal
<one sentence: what this work is for>

## State
- Branch: <branch> @ <short sha>; uncommitted: <files or "none">
- Task: <TASK_DIR or "none">; spec status: <status or "n/a">

## Done
- <completed step with its evidence: command result, file, or commit>

## Next
1. <the very next action, concrete enough to run without re-reading the session>

## Open questions
- <decision the user still owes, with the options>

## Decisions made
- <decision> — <why>

## Pointers
- <path:line or command that a resumed session must read first>
```

Keep it under 60 lines. Record only facts with evidence; leave out narrative. When the next action
belongs to a `crew` workflow (`crew-router.mdc`), the first `## Next` item is that command. Then
output the path and the `## Next` list; when there is a `crew` command, end with the one-line
handoff trailer that names it (`agent-output.mdc`).

### Resume (`crew handoff resume`)

Take the handoff from the returned `handoff` artifact (without a task, read `$HANDOFF`). If it is
missing, say so and stop. Verify the recorded state against `crew_repo_facts` (`branch`,
`head_short`, `dirty`) and report any drift before
acting. Read every file under `## Pointers`, restate the goal and next action, and ask the open
questions before starting work that depends on them.
