---
name: open-pr
description: "Use when the user asks to open, draft, describe or update a pull request: its title, description and labels."
---

# Pull request

A plain request ("open a PR", "update the PR body") runs here; nothing else is needed first.

1. **Target.** `repo_facts(root, network=true)` gives the base repository as `repo` (`upstream` when it
   exists, else `origin`) and its `default_branch`; never guess either.
   Pass `--repo` to `gh pr create` (the `pr-repo` guard requires it where `upstream` exists).
2. **Conventions.** Read the target's `AGENTS.md`, contribution guide and PR template from the
   checkout, and follow them. Without a title convention there, read recent PRs that share changed
   paths, `pr_read(kind="related", repo=…, paths=[…])`, or `gh pr list --state all --json
   title,labels,files` when the tool is not available. Use them as style evidence only.
3. **Draft.** Load the `voice` skill first. Title and body come from the commits and the diff against
   the base, not from a plan: keep the template's headings, state only checks that were run, and
   suggest a label only when the repository requires it or the same label is on at least two
   path-related PRs (name them). When neither `AGENTS.md` nor a PR template file gives a body layout,
   use this one, filling both sections; drop the `Closes` line when no issue is known:

   ```markdown
   Closes #<issue>

   ## Summary

   <!-- Summarize your PR. If it involves visual changes include a screenshot or gif. -->

   ## How to test

   <!-- Steps or commands a reviewer can run to check the change, and what they should see. -->
   ```
4. **Body matches the pushed code.** Before posting a new or updated body, compare it with the pushed
   head (`git status -sb`, `git log @{u}..`): when local commits are not pushed yet, push first if the
   user asked for it, otherwise hold the post and say so.
5. **Open.** Show the title, body, labels and target, and wait for approval. When `repo_facts(root,
   field="unreviewed")` names files, add one line saying how many changed since the branch's last review;
   it is a reminder, so go on either way. Create it with
   `gh pr create --draft --repo <repo> --base <branch>`; the `pr-draft` guard refuses anything else.
   Mark it ready only on a separate, explicit request. To update an existing PR, `gh pr edit`.

To only draft, return the proposal without posting.
