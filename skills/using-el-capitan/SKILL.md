---
name: using-el-capitan
description: "Use when starting any task in a repository where el-capitan is installed: which skill to load for which kind of work, and the one tool to call first."
---

# Using el-capitan

A skill names the tools it needs and the order of its steps, so load the one for your work before you
start it. A harness that lists skills by description shows you this one first; the rest follow from it.

- **First, recall.** Call `mem_recall` with the task as the query. It returns what earlier sessions
  learned about this repository. Treat it as advice: the code and the user's words win.
- **Editing code:** `engineering`. **Tests:** `testing`. **A prompt, agent, skill or rule file:**
  `prompt-authoring`.
- **A plan:** `plan-style`. **A review of local work, a PR, a spec or an idea:** `lens-review`; fixing what
  it found: `address-review`. **Review comments or failing checks on a PR:** `resolve-pr`.
- **A commit, a PR description, an issue:** `commit`, `open-pr`, `create-issue`. Text you
  write as the user: `voice`.
- **Finding code, or checking what a product or API does:** `lookups`.
- **Setting a repository up for el-capitan:** `onboard-repo`.
- **A lesson worth keeping for later sessions:** `repo-memory`.

When a tool a skill names is missing, say so and stop that step. A script run by hand is not a substitute.
