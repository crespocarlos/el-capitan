I found six defects. The diff's main claim is wrong: the hook and the tools can still disagree about a spec's Status, and that disagreement can be used to slip a Status change through.

1. **`.claude/hooks/lib/spec_guard.py:42`** — The hook reads the file differently from the canonical reader, so they can disagree. The hook opens the file with `newline=""`, which keeps lone `\r` characters as they are. `task_status.read_status` (`.agent/tools/task/task_status.py:17`) uses `read_text()`, which turns `\r` and `\r\n` into `\n`. Both `STATUS` (`\r?\n`) and `HEADING` (`\r?$`) only recognise a line end that contains `\n`. So with a lone CR, the hook sees no heading where the tool sees one. Example: writing `"## Status\rDONE\r\n## Status\nDRAFTING\n"` over a DRAFTING spec:
   - The hook counts 1 heading, reads `DRAFTING`, and allows the write.
   - `read_status` sees two headings and reads `DONE`.
   
   This gets around the guard. It is also why reusing only the regex isn't enough: the hook copies `read_status`'s logic in `status()` (lines 33–35) instead of calling it, despite the "must not re-implement it" rule at `task_status.py:7`. The fix is to normalise newlines the same way (or call `read_status` / `read_text` semantics) for both the disk text and `after`.

2. **`.claude/hooks/lib/spec_guard.py:56`** — Only `tool_input.content` is read, and only Write sends that field. Edit sends `old_string`/`new_string` and MultiEdit sends `edits[]`, so for both `after` is `""` and `status("")` is `""`. As a result:
   - Every Edit or MultiEdit to a spec that has a Status is refused as "changes the Status … to 'none'".
   - An Edit to a spec with no Status is passed without checking what the edit would produce.
   
   The docstring says it handles Write, Edit and MultiEdit. It needs to apply the edits to the disk text to get the real result.

3. **`.claude/hooks/lib/spec_guard.py:40-44`** — The `os.path.exists` early return comes before the duplicate-heading check. A Write that creates a new spec is passed with any Status (such as `DONE`) and with any number of `## Status` headings. The heading-count check at least needs to move above the existence check. The bigger question is whether a new spec should be allowed to start in any state other than an initial one.

4. **`.claude/hooks/lib/spec_guard.py:2-6, 38-50`** — The docstring promises that the hook prints `skip` for payloads outside the task directory, but no path ever returns `skip`, and there's no task-directory filter at all. Every file in the repo gets checked. If `check-task-spec-owner.sh` uses `skip` to decide what to do, that branch never runs. Also, a payload with no `file_path` gives `ok ` with an empty path, because `os.path.exists("")` is `False`.

5. **`.claude/hooks/lib/spec_guard.py:20`** — `.resolve()` follows symlinks. If `.claude/hooks` (or this file) is linked into a checkout from somewhere shared, `parents[3]` points at the link target's tree, not "the checkout this hook links into" as the docstring says. The hook would then load another checkout's `task_status.py`, or crash if that tree has none. To get the linking checkout, use the path without resolving it (for example `Path(__file__).absolute()`) or `CLAUDE_PROJECT_DIR`.

6. **`.claude/hooks/lib/spec_guard.py:29, 42, 54`** — Several things can raise an uncaught exception, leaving no verdict:
   - loading the reader at import time (`ImportError` or a missing file)
   - non-UTF-8 content on disk (`UnicodeDecodeError`)
   - a malformed payload (`json.JSONDecodeError`)
   
   The process then exits non-zero and prints nothing. The calling shell script isn't in this change, so I can't tell whether it treats that as deny or allow. If it allows, the guard fails open. These errors should be caught and turned into an explicit `deny`.