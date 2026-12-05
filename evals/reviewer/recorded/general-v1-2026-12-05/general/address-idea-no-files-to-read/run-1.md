I read the full SKILL.md (the only file in the package); I found no repository memory or guidance files.

Read beyond the package: .cursor/skills/crew-address-review/SKILL.md (the whole file, to see the unchanged Step 1–3 text)

Approach: endorse — a spec review is aimed at a file on disk, so the right outcome is an edit to that file rather than chat text. But the change only updated Step 4 and left Step 2's idea-mode text as it was.

The change does fix what it set out to fix: with a spec target, Step 4 now reads the file and edits it instead of asking the user to paste it. The problems are where the new wording meets the unchanged Step 2, and in how a "file target" is recognised. I skipped the Behaviour attacks on runtime input and the security/injection attacks, because this is prompt text only.

**[blocking] Step 2 still says "No files to read" in idea mode, which conflicts with the new file target.** Step 2 (line 48) says: "**Idea mode:** No files to read. For each finding: Assess whether the critique holds: does the reviewer's concern actually apply to the idea as stated?" For a spec review, "the idea as stated" is now the `SPEC.md` that Step 4 reads (line 81–82: "read that file. Do not ask the user to paste what is already on disk."). An agent that follows the text literally judges findings in Step 2 without reading the spec, then opens it for the first time in Step 4. Scenario: the spec review ran, the conversation was compacted, and the user runs `crew review address`. Step 2 forbids reading `SPEC.md`, so the agent marks findings Accept or Reject against text it can no longer see, or against its memory of the text. Step 4 then edits the file based on those blind verdicts. The rule "do not read" and the need to judge the artifact on disk cannot both be followed.

**[attention] Idea mode with a file target has no "Already Addressed" check, so edits get applied twice.** Code mode's Step 2 classifies a finding as **Already Addressed** when the fix is already in the working tree. Idea mode only has Accept/Reject/Needs Input, and the new file-target paragraph only borrows "the same edit rules" for Step 4. Scenario: the user hand-edits `SPEC.md` to add the missing requirement a finding asked for, then runs address. The finding is classified Accept, and Step 4 adds the requirement again. The spec ends up with duplicate or conflicting statements.

**[attention] "the findings cite `SPEC.md`" can pick the wrong file.** Line 81 treats any review as having a file target when "the findings cite `SPEC.md`". Scenario: a `## Review: Idea` of a pasted proposal includes a finding such as "this conflicts with the auth rule in `SPEC.md`". The agent switches to the file branch and edits the project's real `SPEC.md` with the changes meant for the pasted idea, which was never that file. The same text is ambiguous when several `SPEC.md` files exist. The target should come from what the review actually targeted, not from a filename mentioned somewhere in the findings.

**[attention] The rule is stated three times, and one statement points forward to text that comes after it.** The edit-the-file rule appears in the Execution model (lines 17–18), in "Idea mode with a file target" (lines 71–73), and again in "Idea mode" (lines 75–76), as well as in sub-steps 3–5. Line 72 refers to "Idea mode's 'synthesis, not implementation' rule", but that rule is first written in the paragraph below it (line 75). An agent reads two consecutive Idea-mode paragraphs and must guess which one governs. Later edits will also have to keep three copies in sync.

```crew-reply
{"assessment": {"word": "approve", "clause": "editing SPEC.md in place is the right fix for spec reviews; Step 2's unchanged 'No files to read' and the missing Already-Addressed check still need to be updated to match"},
 "findings": [
  {"label": "blocking", "title": "Step 2 'No files to read' contradicts the new spec-file target", "kind": "correctness", "confidence": 4,
   "file": ".cursor/skills/crew-address-review/SKILL.md", "line": 81, "evidence": ".cursor/skills/crew-address-review/SKILL.md:48", "verified": true,
   "validation": "Line 48 still reads 'Idea mode: No files to read.' while lines 81-82 instruct reading SPEC.md",
   "excerpt": "**Idea mode:** No files to read. For each finding:", 
   "comment": "Step 2 tells idea mode 'No files to read' and to judge whether a critique applies 'to the idea as stated', but for a spec review the idea is SPEC.md on disk, which only Step 4 reads. After context compaction, an agent following the text literally marks findings Accept or Reject without seeing the spec, then edits the file based on those blind verdicts. These two rules cannot both be followed.",
   "fix": "Change Step 2's idea-mode text: when the review targets a file, read it before judging each finding; keep 'no files to read' only for pasted ideas.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "File-target idea mode lacks an Already Addressed classification", "kind": "correctness", "confidence": 3,
   "file": ".cursor/skills/crew-address-review/SKILL.md", "line": 71, "evidence": ".cursor/skills/crew-address-review/SKILL.md:50-55", "verified": true,
   "validation": "Idea-mode verdicts are Accept/Reject/Needs Input only; Already Addressed exists only in code mode (line 43)",
   "excerpt": "",
   "comment": "The user hand-edits SPEC.md to fix a finding and then runs address. Idea mode has no Already Addressed verdict, so the finding is Accepted and Step 4 adds the same change again, leaving duplicate or conflicting requirements in the spec.",
   "fix": "For a file target, add Already Addressed to the idea-mode verdicts and check the current file before classifying.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "'findings cite SPEC.md' can send a pasted-idea revision into an unrelated file", "kind": "correctness", "confidence": 3,
   "file": ".cursor/skills/crew-address-review/SKILL.md", "line": 81, "evidence": ".cursor/skills/crew-address-review/SKILL.md:81-82", "verified": true,
   "validation": "Target detection accepts either the heading naming a file or any finding citing SPEC.md",
   "excerpt": "(the `## Review:` heading names it, or the\n     findings cite `SPEC.md`): read that file.",
   "comment": "A `## Review: Idea` of pasted text whose finding says 'conflicts with the rule in SPEC.md' matches the file-target branch. The agent then edits the project's SPEC.md with the changes meant for the pasted idea. If several SPEC.md files exist, which one to edit is ambiguous.",
   "fix": "Decide the file target only from the review's own target (the heading or the review's recorded target path), not from filenames mentioned in findings.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "Edit-the-spec rule stated three times, with a forward reference", "kind": "documentation", "confidence": 4,
   "file": ".cursor/skills/crew-address-review/SKILL.md", "line": 71, "evidence": ".cursor/skills/crew-address-review/SKILL.md:71-76", "verified": true,
   "validation": "Lines 17-18, 71-73 and 75-76 each restate that a spec target is edited in place; line 72 cites a 'synthesis, not implementation' rule first written at line 75",
   "excerpt": "Idea mode's \"synthesis, not implementation\" rule\nmeans it does not touch code the spec describes; it does write the spec.",
   "comment": "Step 4 now has two consecutive Idea-mode paragraphs, and the first cites a rule that only appears in the second. An agent has to work out which paragraph governs, and any future change to the rule has to be made in three places or the copies will drift apart.",
   "fix": "Combine lines 71-76 into one Idea-mode paragraph that states the synthesis-not-implementation rule once, with the file and pasted-text branches below it.",
   "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```