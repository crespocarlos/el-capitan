---
name: crew-commit
description: "Use when the user asks to commit, write or fix a commit message, or split changes into commits."
---

# Commit

A plain request ("commit this", "commit and push") runs here; nothing else is needed first.

1. **Scope.** Read `git status` and the staged diff. Stage only the files of the change the user
   means; when an unrelated file is modified, leave it out and name it, rather than ask. Ask only when
   the intended scope itself is unclear.
2. **Format.** Follow the repository's own convention: its `AGENTS.md` or contribution guide, else its
   recent `git log --format=%s`. When that history is Conventional Commits, the `commit-format` guard
   enforces `<type>(<optional scope>): <imperative summary>`, at most 72 characters, no trailing
   period; a denial names the rule, so rewrite the subject and commit again.
3. **Subject and body.** Say what changed, from the diff, not the branch or task name. Add a body only
   for the why or a behavior the subject cannot carry; `BREAKING CHANGE:` only for an intentional
   break; issue references only when the repository asks for them.
4. **Commit.** Pass a multi-line message as a heredoc (`git commit -m "$(cat <<'EOF' … EOF)"`) and
   check `git log -1 --format=%s` after. Do not amend or push unless asked; "commit and push" asks
   for both.

To only draft a message, return it without committing.
