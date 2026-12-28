# Idea-mode synthesis

Items 2 to 4 of Step 3 for an idea or spec review. The artifact is a plan, not code: nothing in the code the planned
change describes is touched, but a spec review does write its spec file.

1. Locate the artifact, which Step 2 judges each finding against:
   - **Spec review** (`## Review: Spec`): the spec file the review named, unless a finding cites a
     different path. Do not ask the user to paste a file already on disk.
   - **Idea review** (`## Review: Idea`): the pasted text in the conversation, or the output of the
     prior idea review turn. If it is not recoverable from context, ask: `"I can't locate the original
     idea text in context — please paste it and I'll produce the revised version."` Then wait.
2. Draft the **revision** in memory with every fix. Match the original structure and heading levels;
   add no sections, and remove nothing unless a finding called it out. Add no direction of your own: only
   what the reviewer found and what the user has said. Leave the passage an open question is about as it was.
3. **Verify the draft:**
   - Each fix is reflected. Check it against the finding's `Fix:` field, or its title clause when it has none.
   - The same gap in a parallel step, branch or flow is fixed the same way, with no separate finding needed.
   - The revision introduces no new contradiction, and nothing a rejected finding asked for.
4. Append a `## Decisions` section with every rejected or deferred finding and a one-line reason:
   `- [rejected] <finding title>: <reason>` or `- [deferred] <finding title>: <reason>`. It is the
   next reviewer's log of prior decisions: a new section in a spec file, the end of a pasted text's revision.
5. **Self-review**, once and before writing, as reasoning only: does the revision add an assumption,
   gap or failure mode the original did not have (attack), or break a user journey or leave an empty or
   error state open (acceptance)? Fix what you find in the draft. What only the user can settle becomes one of the
   report's questions.
6. **Write or emit it.** Write a spec file in one pass, reading it immediately before, and show a diff of the changed
   sections rather than the whole file. Emit a pasted text's revision under `## Revised Idea`.
