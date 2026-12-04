---
name: crew-commit
description: "Write a commit message or make a commit from a plain-language request, including `crew commit`."
---

# Commit message

Use this standalone skill for commit-message format, not a task, review, or release workflow.

1. Read the actual staged changes and relevant repository commit guidance. Base the message on the diff, not only on a task or branch name.
2. Unless the repository defines another format, use a Conventional Commit subject:

   `<type>(<optional-scope>): <imperative summary>`

   Choose the narrowest accurate type (`feat`, `fix`, `refactor`, `perf`, `test`, `docs`, `build`, `ci`, or `chore`). Keep the subject at or below 72 characters, omit a period, and use a scope only when it clarifies the affected area.
3. Add a body only when it explains motivation or behavior not clear from the subject. Add `BREAKING CHANGE:` only for an intentional compatibility break. Include issue references only when requested or required by repository guidance.
4. Return the complete proposed message when asked to draft one. When asked to commit, use it for the intended staged changes; do not amend or push unless separately requested. If the staged scope is unclear, stop and ask rather than including unrelated changes.

Template:

```text
<type>(<optional-scope>): <imperative summary>

<optional explanation of why or behavior>

<optional issue reference or BREAKING CHANGE footer>
```
