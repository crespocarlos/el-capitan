Read beyond the package: none. The package has only two files, `spec_guard.py` and `task_status.py`. The caller `check-task-spec-owner.sh`, any repository memory or guidance, and any tests are not in the working tree, so the findings below that depend on the caller are marked that way.

Approach: redirect — read the Status from the written text through a text-level reader that lives in `task_status.py` and handles line endings the way `read_status` does, instead of re-deriving the value and the heading in the hook.

**Verdict: request changes.** The goal is that the hook and every tool read the same Status. They don't: the hook reads raw text, while `read_status` uses `Path.read_text`, which converts `\r` and `\r\n` line endings to `\n`. So the regex is shared, but the two read different text.

**[blocking] A lone carriage return (`\r`) changes the Status and gets past the duplicate-heading check** (`spec_guard.py:42-46`, confidence 5)

- **Scenario:** the spec on disk reads `## Status\nDRAFTING\n`. A Write sends `## Status\rDONE\n\n## Status\nDRAFTING\n`.
- **What the hook sees:** the hook opens the file with `newline=""` and checks the payload as raw text. Because the first heading ends in a lone `\r`, `HEADING` (`^## Status[ \t]*\r?$`) doesn't match it, so it counts 1 heading. `STATUS` also skips the first heading, because it needs a `\n`, so it reads `DRAFTING` and returns `ok`.
- **What the tools see:** `read_status` (`task_status.py:17`, `Path(path).read_text(encoding="utf-8")`) converts the `\r` to `\n` and reads `DONE`.
- **Result:** the spec moves DRAFTING → DONE without going through `crew-task.py`, and the file now has two Status headings. Those are the two things the hook exists to refuse.

**[blocking] Edit and MultiEdit payloads are checked against an empty body** (`spec_guard.py:56`, confidence 3)

- The docstring says the input is "one Write, Edit or MultiEdit payload". `main` reads only `fields.get("content", "")`, but Edit payloads carry `old_string`/`new_string` and MultiEdit payloads carry `edits`.
- **Scenario:** an Edit that fixes a typo in an existing spec with Status `APPROVED` gets `after=""`, so it is denied with "changes the Status … from 'APPROVED' to 'none'".
- This only holds if the shell caller doesn't build the post-edit content first. I couldn't check that, because the caller isn't in the package.

**[attention] Duplicate headings are allowed when a spec is created** (`spec_guard.py:40-41`, confidence 5)

- `if not os.path.exists(path): return f"ok {path}"` runs before the `HEADING` count. So a Write that creates a new spec with two `## Status` headings is accepted.
- The rule is "a write that leaves two `## Status` headings is refused", and new files are a second path the change's own guard misses.
- Fix: run the heading check before the existence check.

**[attention] The hook re-implements the value extraction that `task_status` says it owns** (`spec_guard.py:33-35`, confidence 4)

- `task_status.py:7` says "The one reader of `## Status`; hooks and tools must not re-implement it". Yet `status()` copies `match.group(2).strip()` from `read_status`, and `HEADING` is a second, different heading pattern.
- The first finding is this drift showing up already: the same regex gives different answers because one copy normalizes line endings and the other doesn't.
- Fix: add `status_of_text(text)` to `task_status.py`, normalizing line endings there, and have both `read_status` and the hook call it.

**[attention] No tests** (`spec_guard.py:44`, confidence 3)

- No test shows the duplicate-heading refusal rejecting anything, or covers CRLF or lone-`\r` input. A version without the heading check, or with the line-ending mismatch, would pass unnoticed.

**[needs more info] Where `canonical_reader` loads `task_status` from, and what happens when that fails** (`spec_guard.py:20`, confidence 2)

- `Path(__file__).resolve()` follows symlinks. If `.claude/hooks` is linked in from a shared location, it loads `task_status` from the link's target rather than from "the checkout this hook links into".
- Several failures raise at import or at parse time, so the script prints nothing: the file is missing, the payload JSON is malformed, or the spec on disk isn't valid UTF-8. Whether the hook then blocks or allows the write depends on how the `.sh` caller treats an empty verdict, which I couldn't read.

**[nit] The docstring promises output that never appears** (`spec_guard.py:4`)

- It says the script prints `skip`, but no code path prints it. An empty `file_path` prints `ok ` instead.
- Cost: a reader of the caller will look for a branch that can't happen.

Attack groups skipped: Prompt text (no prompt files changed) and most of User flow (the only output is the deny message, which is clear).

```crew-reply
{"assessment": {"word": "request-changes", "clause": "the hook reads raw text while read_status reads newline-normalised text, so a lone CR lets the Status change and a second heading slip past — the exact disagreement the change exists to remove"},
 "findings": [
  {"label": "blocking", "title": "Lone CR line ending bypasses both the Status-change and duplicate-heading checks", "kind": "security", "confidence": 5,
   "file": ".claude/hooks/lib/spec_guard.py", "line": 42, "evidence": ".agent/tools/task/task_status.py:17", "verified": true,
   "validation": "read_status uses Path.read_text (universal newlines); the guard opens with newline=\"\" and matches the raw payload, so HEADING and STATUS skip a heading terminated by a lone \\r",
   "excerpt": "text = Path(path).read_text(encoding=\"utf-8\")",
   "comment": "Disk holds `## Status\\nDRAFTING\\n`; a Write sends `## Status\\rDONE\\n\\n## Status\\nDRAFTING\\n`. The guard counts one HEADING (the lone-CR one fails `\\r?$`) and STATUS reads `DRAFTING`, so it prints ok. read_status translates the \\r to \\n and reads `DONE`: the status moved DRAFTING→DONE outside crew-task.py and the file now has two Status headings.",
   "fix": "Normalise line endings exactly as read_status does (\\r\\n and \\r to \\n) on both disk and after text before counting headings or reading the value; better, read through a shared text-level reader in task_status.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "blocking", "title": "Edit and MultiEdit payloads are judged with an empty after-text", "kind": "correctness", "confidence": 3,
   "file": ".claude/hooks/lib/spec_guard.py", "line": 56, "evidence": ".claude/hooks/lib/spec_guard.py:56", "verified": true,
   "validation": "main reads only tool_input.content; the docstring says Edit and MultiEdit payloads arrive here, and those carry old_string/new_string or edits, not content",
   "excerpt": "print(verdict(fields.get(\"file_path\", \"\"), fields.get(\"content\", \"\")))",
   "comment": "An Edit fixing a typo in an existing spec with Status APPROVED arrives with no `content`, so after=\"\" and the guard denies with \"changes the Status ... from 'APPROVED' to 'none'\" — every Edit to a spec is refused, unless the shell caller (not in the package) synthesises content first.",
   "fix": "Build the post-edit text for Edit (apply old_string→new_string, honouring replace_all) and MultiEdit (apply edits in order) before calling verdict.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "Duplicate-heading refusal skipped for newly created specs", "kind": "correctness", "confidence": 5,
   "file": ".claude/hooks/lib/spec_guard.py", "line": 40, "evidence": ".claude/hooks/lib/spec_guard.py:40", "verified": true,
   "validation": "the existence check returns ok before the HEADING count runs",
   "excerpt": "if not os.path.exists(path):\n        return f\"ok {path}\"",
   "comment": "A Write creating a new spec whose content has two `## Status` headings returns ok, though the change states a write that leaves two headings is refused; tools then read only the first.",
   "fix": "Run the HEADING count before the existence check.", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "Hook re-implements the Status extraction the canonical module says it owns", "kind": "other", "confidence": 4,
   "file": ".claude/hooks/lib/spec_guard.py", "line": 33, "evidence": ".agent/tools/task/task_status.py:7", "verified": true,
   "validation": "task_status says hooks must not re-implement the reader; the hook copies group(2).strip() and adds its own HEADING regex, and already diverges on newline handling",
   "excerpt": "# The one reader of `## Status`; hooks and tools must not re-implement it.",
   "comment": "status() duplicates read_status's extraction and HEADING is a second heading rule; they already disagree with read_status on lone-CR text (the bypass above), and any future change to read_status will not reach the hook.",
   "fix": "Add a text-level reader (e.g. status_of_text, with the newline normalisation) to task_status.py and use it from both read_status and the hook.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "No tests for the new guard", "kind": "testing", "confidence": 3,
   "file": ".claude/hooks/lib/spec_guard.py", "line": 44, "evidence": ".claude/hooks/lib/spec_guard.py:44", "verified": true,
   "validation": "Glob of the case shows only the two source files, no test",
   "excerpt": "", "comment": "Nothing shows the two-heading refusal rejecting a write, nor CRLF/lone-CR input; an implementation without the heading check or with the newline mismatch passes unnoticed.",
   "fix": "Add verdict() cases: two headings, new file with two headings, CRLF unchanged status, lone-CR heading.", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "needs more info", "title": "resolve() and import-time failures may load the wrong module or fail open", "kind": "reliability", "confidence": 2,
   "file": ".claude/hooks/lib/spec_guard.py", "line": 20, "evidence": ".claude/hooks/lib/spec_guard.py:20", "verified": true,
   "validation": "resolve() follows symlinks; load, JSON and UTF-8 errors raise with nothing printed",
   "excerpt": "source = Path(__file__).resolve().parents[3] / \".agent\" / \"tools\" / \"task\" / \"task_status.py\"",
   "comment": "If .claude/hooks is a symlink into a shared location, resolve() loads task_status from the target, not the checkout the comment names. And a missing task_status, malformed payload or non-UTF-8 spec raises with no verdict printed: how does check-task-spec-owner.sh treat empty output — deny or allow? If allow, every such error lets the write through.",
   "fix": "", "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "nit", "title": "Docstring promises a `skip` output that is never printed", "kind": "documentation", "confidence": 5,
   "file": ".claude/hooks/lib/spec_guard.py", "line": 4, "evidence": ".claude/hooks/lib/spec_guard.py:4", "verified": true,
   "validation": "no code path prints skip; empty file_path prints `ok `",
   "excerpt": "Prints `skip`, `ok <path>` or `deny <message>`.",
   "comment": "A maintainer of the shell caller will look for a skip branch that cannot occur.", "fix": "Drop `skip` from the docstring or emit it for an empty path.",
   "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```