---
name: crew-handoff
description: "Use when the user asks to save progress before clearing context or ending a session, or to pick up where an earlier session left off: writes or resumes the working-state handoff."
---

# Handoff

Preserve the state a fresh session needs, so it continues instead of re-deriving or redoing work.
Code, git, and the harness's own plan or task list stay authoritative; the handoff only points at them.

## Step 1: Location

`HANDOFF` is `/tmp/crew-handoff-<repo>/HANDOFF.md`, `<repo>` the last segment of `root`. Session start
does not announce it; resume needs the user to ask for it.

## Step 2: Save or resume

### Save (asked to save progress)

Write `$HANDOFF` (overwrite) from the current session and git state:

```markdown
# Handoff — <YYYY-MM-DD HH:MM>

## Goal
<one sentence: what this work is for>

## State
- Branch: <branch> @ <short sha>; uncommitted: <files or "none">
- Spec or issue: <path or URL, or "none">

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
is a workflow (a review, a resolve, a commit), the first `## Next` item names it in plain words.
Then output the path and the `## Next` list.

### Resume (asked to pick up earlier work)

Read `$HANDOFF`. If it is
missing, say so and stop. Verify the recorded state against `crew_repo_facts` (`branch`,
`head_short`, `dirty`) and report any drift before
acting. Read every file under `## Pointers`, restate the goal and next action, and ask the open
questions before starting work that depends on them.
