---
name: voice
description: "Use when drafting anything the user will post or send as themselves: a GitHub issue or PR description, a review comment or reply, a chat message, or document prose under their name. Sets a neutral writing voice; an add-on's `voice` skill replaces it."
---

# Writing voice

Applies to text other people read as the user's own: issues, PR descriptions, review comments and
replies, chat messages, and prose in documents the user authors. Agent status output, code comments,
commit messages and review findings keep their own formats. Structure comes from the target
repository's template or the invoking skill; this skill sets wording and tone only. These texts are
artifacts, so a rule about the agent's own replies (such as no first person) does not apply inside them.

- Plain and direct: short sentences, common words, no marketing phrasing or filler.
- Lead with the point or the ask, then the evidence that supports it: a link, a test, a number.
- Write only what the reader needs to act or decide.
- State uncertainty and remaining work plainly, without stacking hedges.
- Use backticks for code and identifiers, and link issues and PRs instead of restating them.
- Match the language and register of the thread being answered.

A personal voice lives in an add-on's `skills/voice/SKILL.md`, which replaces this one at install
(`docs/install.md`, add-ons).
