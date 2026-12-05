Read beyond the package: install.sh (the full changed file; nothing else is in the case)

**Approach: endorse.** Pruning every dangling link that points into this checkout, at any depth, is the smallest change that covers files deleted or moved anywhere in a skill. The links pointing into this checkout are the ones install itself made.

**Alternatives considered:**
- **Keep the old check, which only pruned a skill whose SKILL.md link was dead.** It still leaves a dead link behind whenever a single reference file is deleted or renamed, and fixing that is the whole point of the change. It loses.
- **Keep a manifest file listing every link install created, and remove whatever drops off it.** This would know exactly what install owns, including links that still resolve but are no longer shipped. But it adds a file on disk that needs migrating and can drift out of step with the real folders. "A dangling link that points into `$SCRIPT_DIR`" already identifies install's own links without any stored state, so the chosen approach wins.

**Next likely changes:**
- Linking new kinds of skill files beyond `references/` costs nothing here, because pruning is no longer tied to particular paths.
- Supporting a second link target (another harness folder) means copying this loop. Pulling it into a helper that takes a folder would make that cheap.

**One finding.** The cleanup of empty folders doesn't stick to install's own folders. Line 27 runs `find "$d" -depth -type d -empty -delete` over the whole skill folder. That deletes every empty folder in it, not only the ones that removing links emptied, and the change description itself says the user may keep their own folders there.

**Example:** a user makes an empty `~/.cursor/skills/foo/drafts/` folder. Later a reference in `foo` is renamed in the repo. The next install removes the dead link, which sets `pruned=1`, and the sweep then deletes `drafts/` too. The user never sees it happen: the run only prints a "Removing" line for links, and a dry run doesn't mention folders at all.

**Fix:** after each `rm -f "$link"`, walk up from that link's parent folder and `rmdir` each folder until you reach the skill folder or hit one that isn't empty. Then `rmdir` the skill folder itself only if it is now empty. That way only folders the pruning actually emptied get removed.

```crew-reply
{"assessment": {"word": "approve", "clause": "pruning dangling links into $SCRIPT_DIR at any depth is the right way to clean up deleted or moved skill files; the empty-folder sweep just needs to be limited to folders that pruning emptied"},
 "findings": [{"label": "attention", "title": "Empty-folder sweep deletes the user's own empty folders, not only the ones pruning emptied", "kind": "correctness", "confidence": 5,
   "file": "install.sh", "line": 27, "evidence": "install.sh:26-27", "verified": true,
   "validation": "Once any link in the skill folder is pruned, find runs over the whole skill folder ($d) with -type d -empty -delete, and nothing limits it to the parent folders of the removed links.",
   "excerpt": "    if [ \"$pruned\" -eq 1 ] && [ \"$DRY_RUN\" -eq 0 ]; then\n      find \"$d\" -depth -type d -empty -delete",
   "comment": "The change says users may keep their own folders in ~/.cursor/skills/<skill>/, but this sweep deletes every empty folder there. Example: a user has an empty ~/.cursor/skills/foo/drafts/. A reference in foo is renamed in the repo, so the next install prunes its dead link (pruned=1). find then deletes drafts/ as well. Nothing is printed for it, and a dry run doesn't list it, so the user never learns their folder is gone.",
   "fix": "After each rm -f \"$link\", walk up from dirname \"$link\" and rmdir each folder until you reach ${d%/} or rmdir fails because the folder isn't empty. Then rmdir \"$d\" only if it is now empty. Report the removed folders in both the normal and dry-run output.",
   "suggestion": "", "hunks": [], "preexisting": false}]}
```