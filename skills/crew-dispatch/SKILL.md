---
name: crew-dispatch
description: "How el-capitan's workflows dispatch subagents (reviewer personas, spec critics and explorers, the probe, crew-builder, crew-pr-resolver): by agent type, in the background, prompts verbatim, replies saved by the hook, one resume, messages that arrive mid-run."
---

# Dispatching personas

Orchestrators run inline. Dispatch personas only from the main session, with Cursor's Task or Claude
Code's Agent tool. A harness with neither cannot run a review: stop and say so.

**Dispatch a persona by its agent type.** In Claude Code, pass `subagent_type: reviewer-<name>` (the
critics and explorers by their own names), so the persona's frontmatter applies: its `tools:`
allowlist grants the read tools and the docs and code-search MCP servers install rendered into it,
and nothing else. A generic agent told to read the persona file gets every session tool instead, so
never dispatch that way. When the agent type is not registered in this session, stop: tell the user
the agents are not installed for this config dir and to re-run `install.sh`.

**Send each prompt the tools return verbatim** to its agent (`crew_review_dispatch`,
`crew_spec_agents`, `crew_review_finish` for the probe): line one is the marker the hook saves the
reply by.

**PR mode:** the package is the only repository evidence a persona may use. Every code excerpt must
identify `path:line@headSHA7` and come from the PR head. A persona must not use the local checkout (no
file reads, repository search, code-index search, or Explorer output, whatever the harness names those
tools) to verify a PR claim. It may return `[needs more info]` only when it names the missing PR-head
path or excerpt. The one exception, repository guidance the orchestrator collects, is in
`crew-review`'s PR review mode.

**The hook saves the reply; you never do.** The hook saves the agent's last `crew-reply` block with its
harness, agent id and model, read from the transcript when the final message has none; a resume's
reply supersedes the earlier one. The tools say which dispatches are answered: `crew_review_finish`
for a review, `crew_spec_agents(action="replies")` for a spec. Never write, copy or edit a saved reply
yourself.

**A persona or spec critic dispatch that ends with no reply is resumed once, never re-dispatched.**
One stopped by its turn limit still holds what it read; a relaunch starts cold. The subagent-stop
hook resumes it once with `deliver now: write your findings (a critic: your critique) from what you
have read, and name what you did not check`. Still pending: if `crew_review_finish` says capture is
not running, stop the run as that error says. Otherwise resume it yourself once with that line and
the tool's reason (a spec critic always: it gets no such signal); a harness that cannot resume
re-dispatches once, the same prompt with those two lines after it. Still unanswered, finish names the lens (`crew-spec`: name the
lens and what it could not check).

**Workers run in the background.** `crew-builder` and `crew-pr-resolver` are launched asynchronously
(Cursor's synchronous turn limit, about 30 seconds, ends a healthy run), with no `model` in their
frontmatter, so they inherit the session's. Without native dispatch, stop and say so. A worker run that ends without its durable result
(the saved report, or a resolver reply without its plan table) is retried once, asynchronously; a run
that produced one is never restarted or resumed, since its context is a finished run's; a builder's
fix round goes through crew-address-review's task route.

**A message that arrives during a run** goes to the worker or persona, not to you; say so only when
the harness reports a run in flight. In the first reply after it, start with one line:
`Your message reached worker <id>, not me; I will re-apply it at the next stage.` (`<id>` is the agent
id the harness reported), then act on the message at the next stage. No file is written for it.
