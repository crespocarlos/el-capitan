I found 10 defects. The most serious are #1–#3: the gate can be bypassed through Bash, and nothing in this change ever writes the `pending` marker.

1. **.claude/settings.json:19**: The gate only matches `Edit|Write|MultiEdit`. During `review address` the model can still change files through Bash (`sed -i`, `cat > file`, `git apply`, `perl -pi`) or through NotebookEdit. The Bash matcher at line 13 runs only `credentials.sh`. So the gate stops the tools that are easiest to stop, not edits in general.

2. **.claude/hooks/review-address-approval.sh:2**: The comment says "the model cannot write `approved` itself." That is false. Bash is not gated, so the model can run `jq -n ... > ~/.agent/review-address/approved` or `rm ~/.agent/review-address/pending` and open the gate. Because the model can create and remove both markers, the gate depends on the same model cooperation that the prose rule depended on.

3. **Missing file (the skill)**: The description says "the skill writes a `pending` marker," but the diff has no skill change. Nothing creates `~/.agent/review-address/pending`, so `review-address-gate.sh:17` always runs `hook_allow` and the gate never turns on.
   - Even with a skill change, the marker must hold the exact `session_id` that hooks receive. The model has no reliable way to know that value. If it writes a wrong or empty value, line 19 allows every edit.

4. **.claude/hooks/review-address-gate.sh:18-19**: If anything goes wrong, the gate allows edits instead of blocking them:
   - `pending` is malformed or not JSON;
   - `jq` is missing;
   - `.session` is absent.

   In each case `armed_session` is empty and line 19 allows. A gate meant to enforce approval should deny when `pending` exists but can't be read.

5. **.claude/hooks/review-address-gate.sh:14 / review-address-approval.sh:6**: There is one global `pending` file and one global `approved` file shared by all sessions. If two sessions run `review address` at once, the second overwrites the first's `pending`. The first session's gate then sees a different session ID and allows all edits (line 19). That is the opposite of the scoping the comment at line 7 promises.

6. **.claude/hooks/review-address-gate.sh:22-24**: An old approval still counts. Writing a new `pending` doesn't clear `approved`, and the check doesn't confirm the approval came after the current `pending`. If the skill shows a second verdict table for the same review directory in the same session, the earlier "all" still matches and edits are allowed with no new answer.

7. **.claude/hooks/review-address-approval.sh:16-17 with gate.sh:26**: Answering "none" writes nothing (by design), but nothing clears `pending` either. Every later Edit or Write in that session is then denied with a message asking for an answer that was already given. The only way out is for the model to `rm` the marker through Bash, which is the bypass in #2. The gate's own deny message lists "none" as a valid reply, which leads to this state.

8. **.claude/hooks/review-address-approval.sh:17**: `grep` matches line by line, so the `^…$` anchors check each line, not the whole message. Any multi-line prompt with a line that is just a number, or just `ok` or `yes`, counts as approval. Examples include pasted logs, a numbered list, or a stack trace with a bare line number.

9. **.claude/hooks/review-address-approval.sh:17**: The regex is wrong in both directions.
   - **Approves too easily:** `ok`, `yes`, or a bare number given in reply to any other question the model asks while `pending` exists counts as approving fixes.
   - **Misses real answers:** ordinary replies such as "apply 1 and 3", "1-3", "fix 2", or "all except 4" match nothing, so a real approval is ignored and edits stay blocked.

10. **.claude/hooks/review-address-gate.sh:22-24**: The approval is all or nothing. The hook stores the selected numbers (`prompt`), but the gate only checks that some approval exists. Answering "2" allows every edit in the session, including fixes the owner rejected. The gate enforces "the owner answered," not "only the chosen fixes are applied."

`lib/hook.sh` (`hook_field`, `hook_allow`, `hook_deny`) isn't in the diff or the checkout, so I couldn't check it. The gate is only correct if `hook_allow` and `hook_deny` exit, and if `hook_field` reads stdin without failing under `set -euo pipefail`.