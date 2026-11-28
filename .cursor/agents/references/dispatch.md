# Shared dispatch instructions

Run orchestrators inline. Dispatch personas only from the main session: use Cursor Task or Claude
Agent. A harness with neither cannot run a review: stop and say so.

**Dispatch a persona by its agent type.** In Claude Code, pass `subagent_type: reviewer-<name>` (the
critics and explorers by their own names), so the persona's frontmatter applies: its `tools:`
allowlist grants the read tools and the docs and code-search MCP servers install rendered into it,
and nothing else. A generic agent told to read the persona file gets every session tool instead, so
never dispatch that way. When the agent type is not registered in this session, stop: tell the user
the agents are not installed for this config dir and to re-run `install.sh`.

**Send each prompt `crew_review_dispatch` returns verbatim** to its agent: line one is the marker the
hook saves the reply by, and the rest names the package file the persona reads.

**PR mode:** the package is the only repository evidence a persona may use. Every code excerpt must
identify `path:line@headSHA7` and come from `gh api` at that head. A persona must not use the local
checkout — no file reads, repository search, code-index search, or Explorer output, whatever the
harness names those tools — to verify a PR claim. It may return `[needs more info]` only when it
names the missing PR-head path or excerpt. The one exception, repository guidance the orchestrator
collects, is in [PR review mode](~/.cursor/agents/crew-reviewer/references/pr-mode.md).

**The hook saves the reply; you never do.** Each dispatch carries a marker line (a review's prompts
already hold it; a spec agent's comes from `crew-review-findings.py expect`). The hook saves the
agent's last `crew-reply` block with its harness, agent id and model, read from the transcript when
the final message has none. The latest reply to a marker is the reply: a resume's becomes
`<persona>.out.md`, the earlier one `<persona>.prev.md`. A dispatch is answered when
`<persona>.out.md` exists and no `<persona>.unanswered` sits beside it; otherwise it is pending.
Never write, copy or edit an `.out.md` yourself; a name collision (an `.out.md` answering another
marker) is re-dispatched under a free name or directory.

**A dispatch that ends with no reply is resumed once, never re-dispatched.** This holds for every
persona and spec critic: a persona stopped by its turn limit still holds what it read, and a relaunch
starts cold. The subagent-stop hook continues it once itself (Cursor's `followup_message`, Claude
Code's `decision: block`) with `deliver now: write your findings (a critic: your critique) from what
you have read, and name what you did not check`. When it is still pending after that, resume it
yourself once with that line and the error its `.unanswered` file holds. If it stays unanswered,
`crew_review_finish` names the lens (`crew-specwriter`: name the lens and what it could not check).
Only a harness that cannot resume re-dispatches once, the same prompt with those two lines after it.

**The handoff trailer is one line** at the very end of a reply, `> Next: …`, naming `crew <verb>`
commands and nothing else: no summary of the work, no reassurance, no second sentence. A PR review's
trailer names a person's action instead: paste the bodies from `comments.md`. Authoring rule, for
editing this repository's prompts: the shape `crew-lint` enforces is in `src/crew/AGENTS.md`.
