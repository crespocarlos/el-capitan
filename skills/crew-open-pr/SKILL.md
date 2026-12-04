---
name: crew-open-pr
description: "Draft PR titles, descriptions, and labels, or open a pull request, from plain-language requests including `crew open pr`."
---

# Pull request title, description, and labels

Use this standalone skill for PR content, not a task, review, or release workflow.

1. Resolve the target from the remotes, preferring `upstream` over `origin`, and get its default branch rather than guessing. Read the target repository's applicable `AGENTS.md`, contribution guidance, and pull request template from the checkout. Follow its conventions instead of assuming a universal title format. Before drafting text to post under the user's name, load and apply the `voice` skill.
2. Derive the title from the actual changes. When repository guidance does not establish a title convention, read recent PRs that share changed paths with `crew_pr_read(kind="related", repo="OWNER/REPO", paths=[...])`. Use their titles only as style evidence; do not copy them or assume that a commit title is the PR-title convention. If history is unavailable, write a concise, accurate summary.
3. Use the repository's PR template and keep its headings. State only changes and checks supported by evidence; never claim a test passed unless it was run. If no template is available, use a concise summary, changes, tests, and risks without inventing project-specific sections.
4. Suggest labels only when required by repository guidance or when the same currently attached label appears on at least two path-related PRs returned by the history read. Use the exact label names. If evidence is insufficient, report that no label is supported rather than guessing.
5. Return the title, complete description, labels with brief evidence, and target repository/base. If asked only to draft, do not publish. Before opening, show that complete proposal and wait for the user's approval. After approval, always create the PR as a draft. Change it to ready only on a separate, explicit request. Do not push an unpublished branch unless the user also asks for that.
