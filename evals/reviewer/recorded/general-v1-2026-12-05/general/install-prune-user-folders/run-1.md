I read `install.sh` once. Every finding below is based on that read.

Read beyond the package: none (the working tree has only `install.sh`, which is the changed fragment)

Approach: endorse — sweeping each skill folder for broken links that point into this checkout is the right fix for references deleted at any depth. But the cleanup of empty folders afterwards removes far more than "the folders that pruning left empty".

Attack groups skipped: Prompt text (no prompt files). Design has little surface beyond the ownership boundary covered in finding 1.

**1. `[blocking]` The empty-folder cleanup deletes the user's own empty folders** (`install.sh:27`)

`find "$d" -depth -type d -empty -delete` deletes every empty folder in the skill folder, not only the ones the prune emptied. The comment on line 11 says the opposite: what the user owns stays.

Failure scenario:
- The user has made `~/.cursor/skills/foo/drafts/` and left it empty, or has an empty folder nested inside their own subtree.
- A reference file in `foo` is deleted from the repo, and the user runs `install.sh`.
- Line 18 sets `pruned=1`, so line 27 runs and silently deletes `drafts/`.
- Nothing is printed for it, and `--dry-run` never mentions it.

This is data loss in exactly the folder the change says the user may share.

Fix: remember the parent of each link you remove. Then walk only those parents upwards with `rmdir` (which fails harmlessly on a folder that isn't empty), stopping at `$d`'s parent. Example:

```
dir=$(dirname "$link"); while [ "$dir" != "${d%/}" ] && rmdir "$dir" 2>/dev/null; do dir=$(dirname "$dir"); done; rmdir "${d%/}" 2>/dev/null || true
```

**2. `[attention]` Dry-run does not show the folders a real run would delete** (`install.sh:26`)

The `&& [ "$DRY_RUN" -eq 0 ]` guard skips folder removal completely in dry-run, and nothing is echoed in its place. So the preview lists the broken links and nothing else.

Failure scenario: a whole skill is deleted from the repo, and the operator runs `--dry-run` to see what will happen. The output shows only `remove broken symlink: .../SKILL.md`. The real run then also deletes the skill folder, plus any of the user's empty folders (finding 1), and none of that was previewed.

The old code printed `remove stale skill dir: $d`, so this is a regression in what the preview reports.

Fix: in dry-run, print the folders that would be removed. That means computing the same set as the real run, which is easier once finding 1 limits it to the parents of pruned links.

**3. `[attention]` No test covers the new pruning** (`install.sh:12`)

Neither this change nor the package has a test for pruning. A test would need:
- a temporary `HOME`
- a stale link nested inside `references/`
- a link to somewhere other than this checkout
- a regular file and an empty folder belonging to the user

Without that, either version of line 27 passes, so the bug in finding 1, the case the comment on line 11 promises to protect, could come back unnoticed. I could not confirm whether a test harness exists anywhere, because the working tree contains only this file.

```crew-reply
{"assessment": {"word": "request-changes", "clause": "the per-link prune is right, but the empty-folder sweep deletes user-owned empty folders in the same skill folder the change says users share"},
 "findings": [
  {"label": "blocking", "title": "Empty-dir sweep deletes the user's own empty folders, not only those pruning emptied", "kind": "correctness", "confidence": 5,
   "file": "install.sh", "line": 27, "evidence": "install.sh:27", "verified": true,
   "validation": "line 27 runs `find \"$d\" -depth -type d -empty -delete` over the whole skill dir whenever any link was pruned; nothing restricts it to the pruned links' parents",
   "excerpt": "    if [ \"$pruned\" -eq 1 ] && [ \"$DRY_RUN\" -eq 0 ]; then\n      find \"$d\" -depth -type d -empty -delete",
   "comment": "The user keeps an empty folder such as ~/.cursor/skills/foo/drafts/. A reference in `foo` is deleted from the repo and install.sh runs: pruned=1, so line 27 deletes drafts/ along with any other empty folder in the tree, silently and without any dry-run preview. The comment on line 11 promises that what belongs to the user stays.",
   "fix": "Record the dirname of each removed link and rmdir only those, walking upwards to $d (rmdir fails harmlessly on a non-empty folder), instead of sweeping every empty folder.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "Dry-run no longer reports the folders a real run would remove", "kind": "correctness", "confidence": 4,
   "file": "install.sh", "line": 26, "evidence": "install.sh:26", "verified": true,
   "validation": "folder removal is gated on DRY_RUN -eq 0 and has no dry-run echo; the removed code printed 'remove stale skill dir: $d'",
   "excerpt": "", "comment": "A whole skill is deleted from the repo and the operator runs --dry-run. The output lists only the broken SKILL.md link. The real run then also deletes the skill folder, plus any of the user's empty folders, none of which was previewed.",
   "fix": "In dry-run, echo the folders that would be removed, using the same set the real run uses.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "No test covers the prune's user-content boundary", "kind": "testing", "confidence": 3,
   "file": "install.sh", "line": 12, "evidence": "install.sh:12", "verified": false,
   "validation": "the package and working tree contain no tests; I could not check whether a harness exists elsewhere",
   "excerpt": "", "comment": "No test sets up a stale nested reference link, a link to somewhere other than this checkout, a regular file and an empty folder belonging to the user. So line 27's over-broad deletion (finding 1) passes unnoticed, and so would a future regression that removes user links or files.",
   "fix": "Add a test that runs install.sh with a temporary HOME holding those fixtures and asserts that only the stale link and the folders it emptied are gone.",
   "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```