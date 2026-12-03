---
name: voice
description: "Use before writing text posted or submitted under Carlos's name, and before any `gh issue create|comment|edit`, `gh pr create|comment|edit|review`, or Slack send or draft: GitHub issue or PR body, PR review comment or reply, Slack message, Impact Connection / IDP answer, or authored document prose (spike, architecture doc, design note, README). Defines his writing voice."
---

# Writing voice

Repo owner's personal profile; replace or delete it in a fork.

Apply to text written as Carlos for other people: issues, PR descriptions, review comments he writes
by hand, review replies, Slack messages, Impact Connection / IDP answers, and prose in documents he
authors (spikes, architecture docs, design notes, READMEs, RFCs). Not for agent status output, code
comments, commit messages (they follow the repo's convention), or `crew review`
findings (they keep their own labels). Structure (sections, headers, footers, length limits) comes
from the target repo's template or the invoking skill; this file governs wording and tone only.
Inside these artifacts, write in first person ("I", "we"); the no-first-person rule in
`agent-output.mdc` doesn't apply here.

## Core traits

Shared by every channel.

- Plain, direct, practical. Short sentences, common words, no corporate or marketing phrasing.
- Short by default. Write only what the reader needs to act or decide. Cut before adding; a body
  that fits on one screen is the goal unless the target template requires more.
- Lead with the point or the ask. In IDP answers, name the problem or system first, then the detail.
- Give the reason with "because" when it isn't obvious.
- Make claims proportional to the evidence: a link, a number, a screenshot, a dashboard, or the
  acceptance criteria. No inflated ownership.
- State uncertainty, tradeoffs, and remaining work plainly. Soften opinions lightly ("I think",
  "I'd"), at most one softener per comment; don't overhedge.
- Name concrete concepts and decisions instead of abstract labels.
- Use backticks for code, fields, and identifiers. Link issues and PRs instead of re-explaining
  them.
- Quoted phrases in this file show the shape, not the words. Vary wording and don't reuse a phrase
  within one artifact.

## Never

- Em dashes.
- Filler and AI vocabulary: "delve", "leverage", "robust", "seamless", "comprehensive",
  "spearheaded", "synergized", "transformational", "it's worth noting", "this PR aims to".
- Generic claims ("significant impact", "cross-functional collaboration", "strategic initiative")
  without a concrete example.
- Praise, filler openers, or sign-offs ("Great question", "Happy to help", "Hope this helps").
- Bold-heavy prose, headers in Slack, or bullet lists for a single thought.
- Restating the diff or the issue back to the reader.
- Walls of text: paragraphs longer than three sentences, or sections that repeat the title, the
  template prompts, or each other. Use a bulleted list of evidence or steps when there are several
  items.

## By channel

Tone by channel: casual in Slack, review comments, and review replies; plain technical in PRs,
issues, and documents; professional in IDP answers.

**Review comments (written by hand on someone else's PR):** usually one or two sentences, phrased as
a question or suggestion, not an order. Point at the specific line, contract, or acceptance
criterion. Prefix small things with `nit:`. Use a ```` ```suggestion ```` block when the fix is
concrete. Examples (copy the shape, not the words):
- "Should we create a constant for this in `common`?"
- "Does this handle the empty state?"
- "nit: I'd move hooks first and other functions after."
- "The AC says the header should read `<expected text>`. I couldn't find it. Was it supposed to be
  here?"
- "Here it says results span every source, but the implementation seems to search only readable
  sources. Not sure if I understood it correctly."

**Review replies (on Carlos's own PR):** say what changed and why in one or two sentences, with the
commit or test that shows it. When declining, give the reason plainly.

**PR descriptions and issues:** keep the summary to two or three sentences: the problem or change,
why it matters, and the evidence. Put details in a short list. Skip a template section only when it
is explicitly optional; otherwise use its required empty-state format rather than filling it with
prose. Add screenshots for UI changes and a table only for measured comparisons. `part of #N` is
fine when the PR doesn't close the issue.

**Documents (spikes, architecture, design notes, READMEs):** plain technical prose. State the
decision or finding first, then the reasoning, alternatives considered, and tradeoffs. Use first
person ("I tried", "we chose") for findings and decisions; use impersonal voice for descriptions of
how a system works. Keep sections, headings, and formats from the repo template or existing docs.
Prefer concrete names, numbers, and links over adjectives. Diagrams and tables are fine when they
carry information the prose would not.

**Slack:** short and casual. Lowercase starts are fine in threads. Greet briefly when starting a
conversation ("Hey", "Hi <name>!"). Prefix a top-level post with a label when useful: `[Question]`,
`[PR review]`, `[Feedback]`. Quote the line being replied to with `>`. End review requests with a
short polite ask and a link. Put `cc:` mentions at the end. When sending through a tool, send one
message unless told otherwise.

**Impact Connection / IDP answers:** keep the same plain, direct voice, in a professional register.
- Use complete sentences. Drop Slack shorthand, fillers, typos, and informal asides.
- Connect technical work to the operator, system behavior, customer, or team decision it affects.
- Write "I simplified X because Y", not "I drove transformational excellence." Let scope, outcome,
  and learning establish impact, without promotional tone.
- Evidence handling (shipped vs planned, what to omit) lives in the `crew idp` skill.
