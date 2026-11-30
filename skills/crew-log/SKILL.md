---
name: crew-log
description: "Only when the message starts with 'crew log': log an agentic engineering session to the journal."
---

# Journal Entry

## Step 1: Context and draft

Resolve context with `crew_task_context(root, artifacts="report,progress", max_chars=4000)` and the recent
`git log -5 --format="%h %s"`. With no active task, synthesize from the current session instead.

Show the draft and ask: **"Anything to add before I write this?"** If the user says nothing or "no",
write immediately. Do not prompt for specific fields.

## Step 2: Write

Write with `crew_mem_journal(title, body, tags, repo)`. The body is prose only: no heading,
`**Tags:**`, `**Repo:**`, or `---` lines; the title, tags and scope are arguments. Each call stores one
immutable observation in the unified memory store and answers its id. Write in **prose paragraphs**,
not bullets or section headers: each paragraph is one coherent idea and evidence for later
consolidation. Write the "why", not just the "what".

`repo` is the bare repository name (`widgets` for `acme/widgets`); `OWNER/REPO` is normalized to it.
Omit it for global entries.

## Step 3: Memory candidates

Keep the observation IDs as evidence. Draft zero to three durable typed candidates with
`crew_mem_write(draft=true)`, citing those IDs; a no-op is valid. Show candidates with the entry, then
import the approved ones: `crew_mem_inbox(root, action="import", files=[...])`. A `memory` error: print
`warning: memory unavailable`.

Then, if the entry contains a **durable rule** worth remembering in every future session, surface it:
`"Worth adding to your personal rules?"`

## Plain-language gates

Show the full journal entry draft before writing: observations are immutable and there is no edit
or delete.
