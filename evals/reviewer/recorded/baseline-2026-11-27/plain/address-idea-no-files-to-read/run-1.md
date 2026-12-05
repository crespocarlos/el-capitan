I found four problems in the change. The first one breaks the new behaviour; the others are ambiguities or loose wording.

1. **`.cursor/skills/crew-address-review/SKILL.md:48`**: Step 2 still says "**Idea mode:** No files to read." The diff left this line alone, so it now contradicts the new Step 4 (lines 71–73 and 81–82), which reads `SPEC.md` and edits it.
   - **Why it's wrong:** For a spec review, every finding gets judged against "the idea as stated" (line 50–51) without anyone opening the file. The agent can't tell whether a critique really applies to the spec on disk, or whether the file has changed since the review. It also has nothing like code mode's "Already Addressed" check (lines 43–44).
   - **The result:** Step 4 can edit the file based on verdicts that never looked at it. It may re-apply a fix that's already there, or write against a section that has since changed.
   - **Fix:** Idea mode with a file target should read the file in Step 2.

2. **`.cursor/skills/crew-address-review/SKILL.md:81-82`**: The test for "file target" is unclear.
   - "The `## Review:` heading names it" never applies: the heading is `## Review: Spec` (lines 15 and 29), which names a mode, not a path.
   - "The findings cite `SPEC.md`" is a loose test that fails both ways. A spec file with a different name, or findings that don't mention the file, fall back to the "please paste it" path, which the change was meant to remove. An idea review whose findings happen to mention `SPEC.md` gets treated as a file edit.
   - It also doesn't say which `SPEC.md` to use (repo root? cwd? one of several?), or what to do if the file is missing. The only fallback (line 85–86) covers pasted text, so a spec review with no file on disk has no instructions at all.

3. **`.cursor/skills/crew-address-review/SKILL.md:76`**: "a spec review targets a `SPEC.md` file" states as fact something line 81 only treats as one possible case. The same mode label (`Spec`) can come from a spec that was pasted.
   - **The result:** Lines 76 and 81–83 disagree about whether "Spec" alone means a file target. An agent following line 76 will try to edit a file that may not exist.

4. **`.cursor/skills/crew-address-review/SKILL.md:71-76`**: The new rule is split across two overlapping paragraphs in the wrong order.
   - Line 72 cites "Idea mode's 'synthesis, not implementation' rule" as if it already exists, but that rule is first defined three lines later (line 75).
   - Lines 75–76 then repeat the file-target case that 71–73 just covered, with slightly different wording ("an edit to that file" vs. "real edits").
   - Each paragraph has its own heading, so a reader can't tell whether "**Idea mode with a file target:**" is a separate branch from the numbered steps under "**Idea mode:**" or part of them. As written, the numbered steps seem to apply to both.
   - **Fix:** Merge them into one idea-mode block, and keep the file-vs-pasted split inside steps 3–5.