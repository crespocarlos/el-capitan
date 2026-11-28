# Shared dispatch instructions

Run orchestrators inline. Dispatch personas only from the main session: use Cursor Task or Claude
Agent, and preserve inherited model selection. `REVIEW_ROOT` is the review directory `crew-reviewer`
resolved.

**Dispatch a persona by its agent type.** In Claude Code, pass `subagent_type: reviewer-<name>` (the
critics and explorers by their own names), so the persona's frontmatter applies: its `tools:`
allowlist grants the read tools and the docs and code-search MCP servers install rendered into it,
and nothing else. A generic agent told to read the persona file gets every session tool instead, so
never dispatch that way. When the agent type is not registered in this session, stop: tell the user
the agents are not installed for this config dir and to re-run `install.sh`.

**The `claude -p` fallback** is only for a harness with no native subagent dispatch at all. It runs a
top-level session that does not read the persona's frontmatter, so the persona gets that session's
tools, not its allowlist; name that in the report's `### Reviewers` section.

Reviewer personas may run read-only, and the `claude -p` fallback returns only stdout, so a persona
never writes its own artifact. **Send each prompt `review-dispatch` returns verbatim**: it carries the
marker, then the package inline, or past 120,000 bytes its path (`delivery: path`), which a run with
no file access (the `claude -p` fallback) cannot read; embed the `.in.md` there instead.

**PR mode:** the package is the only repository evidence a persona may use. Every code excerpt must
identify `path:line@headSHA7` and come from `gh api` at that head. A persona must not use the local
checkout — no file reads, repository search, code-index search, or Explorer output, whatever the
harness names those tools — to verify a PR claim. It may return `[needs more info]` only when it
names the missing PR-head path or excerpt. The one exception, repository guidance the orchestrator
collects, is in [PR review mode](~/.cursor/agents/crew-reviewer/references/pr-mode.md).

**Only the final message's `crew-reply` block counts.** A Cursor Task persona can end with a summary
pointing at an earlier turn; that reply has no block, so the hook marks it `.unanswered`. Resume it
once (a resume keeps the conversation, a relaunch does not) with one instruction: end this message
with the complete `crew-reply` block. If the resume has none either, `review-finish` names the lens.

**A dispatch that ends with no reply is resumed once, never re-dispatched.** This holds for every
persona and spec critic. A persona stopped by its turn limit still holds what it read; a relaunch
starts cold and spends the budget again. The subagent-stop hook continues it once itself (Cursor's
`followup_message`, Claude Code's `decision: block`) with `deliver now: write your findings (a
critic: your critique) from what you have read, and name what you did not check`. Resume it yourself
with that line (Cursor's Task `resume` too) only when the dispatch is still pending after that. If it
again returns nothing, persist the failure artifact and name the gap (`crew-specwriter`: the lens and
what it could not check). Only a harness that cannot resume re-dispatches once, with the `deliver
now` line before the same prompt, as its one retry.

**The hook saves the reply, in Claude Code and Cursor.** Each dispatch carries a marker line (a
review's prompts already hold it; a spec agent's comes from `crew-review-findings.py expect`), and
the hook saves the reply with its harness, agent id and model. The latest
reply to a marker is the reply: a resume's becomes `<persona>.out.md`, the earlier one
`<persona>.prev.md`. A dispatch is answered when `<persona>.out.md` exists and no
`<persona>.unanswered` sits beside it; otherwise it is pending (rule above). The hook keeps an
`.out.md` that answers another marker (a name collision): re-dispatch under a free name or
directory, never `save-out` over it. `--degraded` stays a manual flag.

**Saving replies with `save-out`** (an `.out.md` still missing after the agent stops, Codex, the
`claude -p` fallback). Never retype a reply: the tool stores the raw bytes and a provenance record.
With the agent's transcript (Cursor: `<conversation>/subagents/<id>.jsonl`), pass it; the tool
extracts the reply as the hook does and checks its marker against `.expect`:

```bash
~/.agent/bin/crew-review-findings.py save-out --review-dir "$REVIEW_ROOT" --persona <persona> \
  --harness <cursor|claude-code|codex> [--agent-id <id>] [--model <id>] [--resume] [--degraded] \
  --from-transcript <transcript.jsonl>   # or, with no transcript: < <reply file>
```

- Without a transcript, pipe a file the harness already holds for the final message (a Task or
  background-agent output file); `persist` lists that `manual` save under `### Reviewers`. Never a
  digest or a hand-edited copy: `persist` refuses a digest and a reply whose hash no longer matches.
- Record the agent id and model the harness reports; leave a flag out when it reports nothing (stored
  as `null`, never guessed). `--resume` marks the one allowed re-emission of the same persona.
- Fewer agents than lenses (one fork playing every lens, or two personas answered by one agent id)
  is a degraded review: pass `--degraded` when you played the lens yourself. The review then opens
  with `Degraded: 1 agent, N lenses` and its verdict is capped at `WARN`; `BLOCK` stays `BLOCK`.

**The handoff trailer is one line** at the very end of a reply, `> Next: …`, naming `crew <verb>`
commands and nothing else: no summary of the work, no reassurance, no second sentence. A PR review's
trailer names a person's action instead: paste the bodies from `comments.md`. Authoring rule, for
editing this repository's prompts: the shape `crew-lint` enforces is in `src/crew/AGENTS.md`.
