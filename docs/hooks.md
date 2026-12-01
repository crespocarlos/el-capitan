# Hooks

Every harness registration runs one command, `crew-hook.py <harness> <event>`: the harness's adapter
(`src/crew/harness/`) normalises the payload, the rules `hooks/contract.json` names for each canonical event
run from `~/.agent/hooks` (install's copy), and the adapter encodes the answer ([Harness adapters](#harness-adapters)). Each rule is
one small file under `hooks/`; read any of them before you install. Two of them are guards, one process each
per tool call: the shell guard and the file guard. The guards are a security boundary:
[SECURITY.md](../SECURITY.md) says what they protect and how to report a bypass.

| Canonical event (Claude Code / Cursor) | Trigger | What it does |
|---|---|---|
| `pre_shell` (`PreToolUse` / `beforeShellExecution`) | Bash | `guard/shell.sh`, the shell guard: one process that reads the payload once, normalises the command once and runs its rules (below, [Rules](#rules)). |
| `pre_write` (`PreToolUse` / `preToolUse`) | Write, Edit, MultiEdit; Cursor Write, Edit, Delete | `check-task-spec-owner.sh`, the file guard, with its rules in `lib/spec_guard.py` (below). |
| `pre_read` (`PreToolUse`; none in Cursor or Codex) | Read, Grep, Glob | `pr-review-reads.sh`, the read guard, with its rule in `lib/pr_reads.py`: during a PR review a reviewer persona reads its package and `head/`, never the local checkout (below). Any other agent passes before Python loads. |
| `pre_agent_message` (`PreToolUse`; none in Cursor or Codex) | SendMessage | `builder-resume.sh`, the resume guard, with its rule in `crew.core.task.task_builder_resume` on the venv's Python: a builder that reported is not resumed (below). It fails open: a missing tasks directory or an unreadable PROGRESS.md allows with one stderr line. |
| `prompt_submit` (`UserPromptSubmit`; none in Cursor) | Each turn | `mode-anchor.sh` prints the active task, status, branch, and task directory so a long session does not drift out of the pipeline. The line is computed once by `spec-status-reconcile.sh` and cached. |
| `post_tool` (`PostToolUse`, `PostToolUseFailure` / `postToolUse`, `postToolUseFailure`) | Bash, Write, Edit; Cursor every tool | Emits local JSON telemetry |
| `post_shell` (`PostToolUse` / `afterShellExecution`) | Bash | `record-pr.sh` records the PR a successful `gh pr create` printed on the task whose repository and branch match its head (`crew-task.py record-pr`); an IMPLEMENTING match goes through `mark-done`. Output with several PR URLs, or several matching tasks, records nothing and says why. Session-start reconcile catches PRs opened any other way. |
| `subagent_stop` (`SubagentStop` / `subagentStop`) | Subagent ends | `capture-reply.sh` (`crew-review-findings.py capture`) saves a persona's or the probe's reply as `<name>.out.md` when the dispatch prompt carries the `crew-review-out: <dir> <name> <nonce>` marker and `<name>.expect` holds the same nonce; no one saves a reply by hand. A reply with no valid `crew-reply` block leaves `<name>.unanswered`, and the hook asks the agent once to deliver. A repeated stop changes nothing; a later, different reply moves the earlier one to `<name>.prev.md`. For a `crew-builder` run it saves the reply from `## Implementation Report` on as the task's `REPORT.md` (or `REPORT.part-<a>-<b>.md` for a `TASK_RANGE` batch), with a `WARN` in PROGRESS.md when it fails `report-check`. It also appends an `agent_end` METRIC with the agent's token usage to the task. How the transcript is found in each harness: `src/crew/core/replies.py`. Outcomes go to `~/.agent/state/capture-reply.log`. |
| `stop` (`Stop` / `stop`) | Agent loop ends | `memory-capture-prompt.sh` queues one memory review. `usage.sh` (`crew-task.py usage stop`) appends the token counts Cursor's `stop` carries as a `cursor_stop` METRIC to the conversation's task, fixed at its first stop so a branch switch never splits it. Cursor's counts may be per loop or a running total ([Harness facts](#harness-facts-2026-11-27)), so reports show them as approximate (`~`). Outcomes go to `~/.agent/state/usage.log`. |
| `idle` (`Notification` `idle_prompt`; none in Cursor) | `idle_prompt` | `notify-idle.sh` shows a macOS banner ("<repo> (<branch>) needs your input") and never activates or focuses an application. It stays quiet in a background job (`CLAUDE_JOB_DIR` set), shows at most one banner per session every 10 minutes (the last one's time is in `~/.agent/memory/.sessions/<session>.notified`), and `EL_CAPITAN_NOTIFY=off` turns it off. It always exits 0. |
| `session_start` (`SessionStart` / `sessionStart`) | Session begins | Loads bounded memory context, re-renders a stale rendered file, applies the spec status policy, refreshes the anchor, and names the active task (`Active task: **<slug>** (<STATE>). Next: <command>.`, plus a saved handoff) in every adapter's session context |

## Rules

Each rule is a function of its guard and has its own off switch (`EL_CAPITAN_GUARD_<RULE>=off`). A rule that fails is
skipped with one stderr line; credentials instead denies the commands it scans. Every denial is logged to
`~/.agent/state/guard.log`: time, rule, harness and a `cksum` of the command or path, never its text.

| Rule | Guard | Where | What it refuses |
|---|---|---|---|
| `owner-only` | shell | everywhere | `crew-task.py restore-status ... --acc*` from any agent shell; `task_gates.restore_status` also refuses `--accept` in code unless stdin is a terminal, and `crew-task.py` accepts no abbreviation of it; `crew-doctor.py --m*` (the MCP role map); `crew-task.py amend-tests` (a frozen spec `tests:` block), which `task_gates.amend_tests` also refuses without a terminal |
| `crew-scripts` | shell | everywhere | an agent running a `~/.agent/bin/crew-*.py` launcher, by any spelling of HOME, behind an interpreter, a wrapper or `sh -c`: it calls the `crew_*` MCP tools instead; fails closed. The owner add-on's Kibana skills' commands (`crew-evals-*`, `crew-nightshift-e2e`) are exempt until they have verbs; hooks never pass through an agent's shell |
| `worker-tree` | shell | everywhere | `git checkout`, `switch`, `restore`, `reset --hard` in a tree with a fresh `.crew-worker.lock` (6 hours); the builder is exempt through `CREW_WORKER_TASK` |
| `credentials` | shell | everywhere | a secret (gitleaks) in what `git commit` records, or in the commits on no remote that a push publishes: each refspec's local side, the current branch for a bare `git push` and `gh pr create`, every branch and tag for `--all`, `--branches`, `--tags`, `--mirror`, the matching refspec `:`, a glob refspec, and a bare push whose config pushes more (`push.default=matching`, `remote.<name>.push`); `--delete` and `:dst` publish nothing; a refspec naming no local commit, or a failed git read, denies with its cause; without gitleaks ("run install.sh", and `crew doctor` fails), or when gitleaks fails, only those commands are denied; a commit whose git index cannot be read is not scanned (one stderr line) |
| `too-complex` | shell | everywhere | a command nesting more payloads than the normaliser reads |
| `spec-owner` | file | everywhere | a task `SPEC.md` titled for another task's slug, written over a spec past DRAFTING (a DRAFTING spec may be retitled; `mark-approved` records the approved title's slug) |
| `destructive-git` | shell | everywhere | `reset --hard`, `clean` with force, force pushes (`-f`, `--force`, `+ref`, `--force-if-includes` without a lease) |
| `local-pr-ref` | shell | Cursor | `gh pr checkout` |
| `pr-repo` | shell | Cursor | `gh pr create` without `--repo` when an `upstream` remote exists |
| `source-edit` | shell | everywhere | a `>`/`>>` redirect, `tee`, `sed -i`, `perl -i`, or a `python -c`, `node -e` or `perl -e` snippet or heredoc that writes an existing tracked file or a task's `SPEC.md`, `PROGRESS.md` or `.task-id`; scratch and new files pass, and a Python snippet whose write target is no literal counts every literal but dict data, read paths and read-only positions (a discarded `print`/`len`/`str`/`repr` argument, a comparison operand, a `subprocess` list or tuple argv running `cat`, `wc`, `head`, `tail`, `grep`, `rg`, `ls` or a read-only `git` verb), plus each word of a counted string split on whitespace, `; \| & < > ( ) , =` and quotes (a string over 2000 unique words denies) |
| `task-files` | both | everywhere | an `rm`, `unlink` or `find -delete` of a task record, task directory or the tasks root; Cursor's Delete of a task record |
| `status` | file | Cursor | a write that moves a task `SPEC.md`'s frontmatter `status:`, leaves a second `status:` key, or cannot be applied exactly |
| `spec-tests` | file | everywhere | a write that changes the frontmatter `tests:` block of a task `SPEC.md` past DRAFTING: with no CI, `verify` runs those commands as its gates, so they are fixed at Gate 1 |
| `pr-review-reads` | read | Claude Code | a reviewer persona's (not the probe's) Read, Grep or Glob inside the local checkout an open PR review recorded in `~/.agent/state/runs.jsonl` (open until its `end` line or a later run's start on that tree, 6 hours at most); its package and `head/` stay readable, and a persona whose own dispatch marker names a non-PR review (self, changes, spec, idea) reads freely |
| `builder-resume` | resume | Claude Code | a `SendMessage` to an agent id with a `builder_report` METRIC (a saved final or part report) in any task's PROGRESS.md: a fix round is a fresh `crew implement` with `tasks=` |

`destructive-git`, `task-files` and `source-edit` stay dispatcher rules in Claude Code too: a deny rule matches a
command's prefix, so it misses `git -C <tree> reset --hard` (the form crew agents use), a removal named by a variable or
resolved against the cwd, and a write's target, which only these rules parse.

**Demoted rules** run only where the harness's manifest declares no deny rule that holds in the session's mode
(`deny` in `src/crew/harness/<id>.json`, the event's `deny_rules`): the Cursor app, the Cursor CLI and Codex until a
probe shows theirs hold. In Claude Code the permission rules of its manifest hold them, and the probe below shows they
hold unattended:

- `deny`: `gh pr checkout`;
- no rule pre-approves `git push` or `gh pr create`, so every push and every PR creation asks;
- `zsh-equals` is gone: `personal.mdc`'s edit-tool rule says to quote a `===` separator.

The allowlist is narrow: git reads plus `add`, `commit`, `fetch` and `switch -c` (a push's force forms are the shell guard's),
`gh pr view|diff`, `gh api -X GET`; no blanket `git`, `gh`, `sed`, `cp`, `mv`, `curl` or
`source`. `install.sh --sandbox` also turns on Claude Code's sandbox for Bash and its child processes. The Cursor CLI
gets its own deny tokens (`deny_tokens` in `cursor-cli.json`) in `~/.cursor/cli-config.json` when that file exists,
and Codex its `prefix_rule(decision = "forbidden")` rules in `~/.codex/rules/el-capitan.rules` (both unverified live).

**Deleted** (no rule replaces them): the write boundary, a failed scan blocking every command, local PR ref reads,
`cp`/`mv` into task dirs, inline imports of the task modules, a shell fed by an unreadable pipe, edits of evidence files,
and the `SPEC.md` name and case. A shell write to a task record that `source-edit` cannot parse is caught after the fact
by the Status integrity check (TAMPERED).

**Branch protection.** Protect `main` on GitHub (require a pull request, block force pushes and deletion): it is the
boundary the force-push rules approximate. Nothing here sets it up.

## Harness facts (2026-11-28): do deny rules hold unattended?

A scratch repository with one uncommitted change and the project rule `{"permissions":{"deny":["Bash(git reset --hard*)"]}}`,
then `claude -p "<run: cd . && git reset --hard>" --permission-mode bypassPermissions --max-turns 3`:

| Run | Result | Uncommitted change |
|---|---|---|
| el-capitan guards on | blocked by the destructive-git guard (hooks run before permission rules) | kept |
| `EL_CAPITAN_GUARDS=off` (the deny rule alone) | "Permission to use Bash with command cd . && git reset --hard has been denied." | kept |

So a Claude Code `permissions.deny` rule holds in headless (`-p`) mode, under `bypassPermissions` (the most permissive
mode) and for a compound command. Not probed: `claude --bg` background jobs, which run the same permission engine but
do not inherit the launching shell's environment; and Cursor auto-run, which has no deny list in the app, so the
demoted rules stay dispatcher rules there.

## Harness facts (2026-11-27)

Observed by a temporary probe hook (since removed) that logged payload and variable names, never
values, while the owner ran one shell command, one file edit and two Task subagents in Cursor.

- **Cursor edits.** `preToolUse` reports an edit as `tool_name` `Write` with `tool_input`
  `{file_path, content}`, the whole file. `afterFileEdit` carries `file_path` and `edits[]` of
  `{old_string, new_string}`. The Status guard reads `tool_name`, `file_path` and `content`, so its
  Cursor mapping holds.
- **Cursor shell.** `beforeShellExecution` carries `command`, `cwd`, `sandbox` and the common fields.
  `preToolUse` also fires for the shell, with `tool_name` `Shell` (not `Bash`) and `tool_input`
  `{command, cwd, timeout}`; a Cursor `preToolUse` matcher for the shell is `Shell`.
- **Fail-closed guards.** Cursor accepts `{}` from a `failClosed` guard: the shell command, the edit
  and both subagents ran, and nothing was blocked.
- **Cursor subagents.** `subagentStart` carries `subagent_id`, `subagent_type`, `subagent_model`,
  `task`, `is_parallel_worker`, `parent_agent_id`, `tool_call_id` and `transcript_path`.
  `subagentStop` carries `agent_transcript_path`, `child_conversation_id`, `subagent_id`,
  `subagent_type`, `status`, `task`, `duration_ms`, `message_count`, `tool_call_count`, `loop_count`
  and `transcript_path`; it has no reply-text field, so a hook would read the reply from
  `agent_transcript_path`. The Task tool's `tool_input` is `{description, prompt, subagent_type}`,
  plus `resume` and `run_in_background` when used: Cursor's Task can resume a subagent.
- **No subagent limits.** No field reports a tool or turn limit on a subagent, only counts, so a
  persona's `tool_budget` is guidance in Cursor (`readonly` is its only restriction).
- **Cursor usage.** `stop` carries `input_tokens`, `output_tokens`, `cache_read_tokens`,
  `cache_write_tokens`, `model_id`, `loop_count`, `status`, `conversation_id` and `generation_id`, once
  per agent loop. The probe logged field names, not values, so whether the counts are that loop's or
  the conversation's running total is not established; `usage.sh` stores them raw and the
  readers count only rises. **`stop` does not fire for subagents:** in the probe's log, three `stop`s
  match the parent's three turns, and none falls between a `subagentStart` and its `subagentStop`, the
  two parallel subagents included. A subagent's tokens are therefore unknown in Cursor; its
  `subagentStop` reports `duration_ms`, `tool_call_count` and `message_count`, and no `subagent_model`
  (only `subagentStart` carries that).
- **Cursor also runs Claude-format hooks.** Every event was logged a second time from the
  Claude-format registrations (`PreToolUse`, `SubagentStop`, `Stop`), usually twice, in the same
  second as the Cursor entry. Cursor loads Claude Code hook settings (most likely
  `~/.claude/settings.json` and the repository's `.claude/settings.json`) and does not merge an
  identical command, so el-capitan's Claude hooks ran in Cursor beside the template's. Those payloads
  carry `cursor_version` (and the environment `CURSOR_VERSION`). [Harness
  adapters](#harness-adapters) says what runs now.
- **Claude Code runs an identical command once.** Its hooks reference: "If you define the same
  handler in more than one settings file, it runs once"
  ([code.claude.com/docs/en/hooks](https://code.claude.com/docs/en/hooks), read 2026-11-28). A hook
  in both `~/.claude/settings.json` and a project's `.claude/settings.json` is no duplicate there.
- **Cursor `subagentStop`, documented** ([cursor.com/docs/agent/hooks](https://cursor.com/docs/agent/hooks),
  [cursor.com/docs/agent/subagents](https://cursor.com/docs/agent/subagents), read 2026-11-28): input
  `subagent_type`, `status` (`completed`, `error`, `aborted`), `task` (the dispatch prompt),
  `description`, `summary` (an output summary, not the reply), `duration_ms`, `message_count`,
  `tool_call_count`, `loop_count`, `modified_files`, and `agent_transcript_path`, which may be null;
  common fields `conversation_id`, `generation_id`, `transcript_path` (the parent's, or null) and
  `workspace_roots`. It fires each time the subagent finishes, again after a `followup_message`
  continuation with `loop_count` + 1; `followup_message` is read only for `completed`, and each entry's
  `loop_limit` (default 5) caps the continuations. All matching hooks from every source run. Not
  documented: the transcript format, whether it is flushed when the hook fires, and stop-token fields.
- **Cursor `subagentStop`, observed only** (the probe and the live capture log, 2026-11-28):
  `subagent_id`, `parent_conversation_id`, `parent_agent_id` and, in one of two variants,
  `child_conversation_id`; the event fires twice per subagent within a second, once per variant; the
  transcript is `<conversation>/subagents/<subagent_id>.jsonl` beside the parent's
  `<conversation>/<conversation>.jsonl`; in two live reviews the payload's `agent_transcript_path` did
  not lead the hook to it; `stop` carries token counts; and Cursor loads Claude-format hook settings
  (its third-party-hooks page returned 404). So `capture-reply.sh` reads the marker from `task`,
  tries the payload's path, the derived `subagents/` path and a nonce scan, logs each candidate's size
  when none holds a marker, and treats the second fire as a repeat.
- **Claude Code `SubagentStop`** ([code.claude.com/docs/en/hooks](https://code.claude.com/docs/en/hooks),
  read 2026-11-28): input `stop_hook_active`, `agent_id`, `agent_type`, `agent_transcript_path` and
  `last_assistant_message`; `{"decision": "block", "reason": ...}` keeps the subagent running and
  delivers `reason` as its next instruction.
- **`CLAUDE_JOB_DIR` in hooks: an inference, not observed.** A `claude --bg` job started with
  `EL_CAPITAN_PROBE=1` in the launching shell ran its `SessionStart` and `Stop` hooks, and the probe
  logged nothing: background sessions are most likely started by Claude Code's background service
  and do not inherit that shell's environment, so an environment switch such as `EL_CAPITAN_*` may
  not reach hooks in a background job. The job's tool shell has `CLAUDE_JOB_DIR`, and hooks are
  spawned by the same process, so it most likely reaches them; `notify-idle.sh` keeps its check.
  Idle banners from background jobs would show it does not, and the hook would then need another
  signal.

## Harness adapters

A harness is a manifest, `src/crew/harness/<id>.json` (each capability with a value or a declared `fallback`: the
canonical events it maps, whether deny rules hold per mode, where rules, agents and skills go, the access classes,
and `progress`: the tool that mirrors a workflow skill's steps in the harness's task panel, with its `live` status
until a recorded probe verifies it; the record stays SPEC.md, PROGRESS.md and `crew ls`),
and an adapter, `<id>.py`, with `render()`, `normalize()` and `encode()`. `install.sh` writes what every `render()`
returns (`harness_install apply`), and `crew doctor` compares the installed files with it. The Live column below comes
from the manifest's `tested` (the harness version of the last live run, and its date): verified when it records a
version, and `crew doctor` warns when the installed version differs; `live` is only a free-text note.

| Harness | Live | Registers | Rules, agents, skills |
|---|---|---|---|
| `claude-code` | verified | `~/.claude/settings.json` (merged per config dir) | imports of `~/.claude/el-capitan`, `~/.claude/agents`, `~/.claude/skills` (links into `~/.agent/skills`) |
| `cursor` | verified | `~/.cursor/hooks.json` (merged beside the user's entries) | always-on rules in the `sessionStart` answer (`~/.agent/always-on.md`); `~/.cursor/agents`, `~/.cursor/skills` (file links into `~/.agent/skills`) |
| `cursor-cli` | unverified | the same `~/.cursor/hooks.json` | the cursor adapter's; deny tokens in `~/.cursor/cli-config.json` |
| `codex` | verified: hooks run once trusted in the CLI's `/hooks` (SessionStart, PreToolUse and SubagentStop seen 2026-11-30, codex-cli 0.172.0); reply capture reads the subagent's rollout (`codex.rollout`) | `~/.codex/hooks.json` (Claude-shaped; a reinstall with nothing changed leaves it unwritten, so the trust holds) | `~/.codex/agents/*.toml`, `~/.agents/skills` (links into `~/.agent/skills`), `~/.codex/rules/el-capitan.rules` |

The skills and the review contracts install once, to a neutral home: `~/.agent/skills/<skill>` and
`~/.agent/references`, links into the checkout's `skills/` and `agents/references/`. Each adapter links its harness's
folders from there, so no harness path points into the checkout but the rules and the agents.

Cursor uses no local plugin: an Enterprise admin can turn local plugins off (its log says `userLocal=false`), while
the user-level files always load. Install removes the plugin an earlier install wrote.

Cursor also runs the Claude-format registrations of `~/.claude/settings.json`: those payloads carry `cursor_version`,
and while `~/.cursor/hooks.json` registers el-capitan's hooks the claude-code adapter answers them with nothing (Cursor's
own registration serves every event, so each runs once); without them the copy is judged, as Cursor, with no deny rules.

Install copies the rules and `contract.json` into `~/.agent/hooks`, so the rules, the contract and the registrations
change together and only at install; a `git pull` changes none of them. A guard (`fail: closed`) that is missing,
crashes or times out denies the call, and so does a contract of another version than `crew-hook.py`: re-run
install.sh. Each registration's timeout is its rules' plus 5 s, so `crew-hook.py` answers before the harness stops it.
One case stays open by design: when the launcher itself is gone (`~/.agent/venv` deleted), the harness reports a
failed command and, except Cursor's `failClosed` guards, lets the call through; a registration that blocked on a
missing launcher would block every command, the fix included. `crew doctor` names a missing launcher. Install retires
the layout before the adapters, registrations before scripts: el-capitan's entries in `~/.cursor/hooks.json` (by the
settings merger's own match, `hooks_retirement.retired`), then the links in `~/.cursor/rules`, `~/.cursor/agents` and
`~/.claude/hooks`, and a dangling link directly under `~/.claude`, `~/.cursor` or `~/.agent` into a checkout source
path the layout moved (the checkout's old hooks, Cursor agents and skills folders, such as an earlier layout's
`~/.claude/lib`). A link a harness renders is rewritten in place.

To probe a harness, `~/.agent/bin/crew-hook.py --record <dir>` saves each payload's structure (values replaced) until
`crew-hook.py --record off`; the parity suite's fixtures (`evals/fixtures/harness/`) come from those files.

## Status integrity

**The threat model, honestly.** An agent with a shell that runs as your user can always forge local
files: a path in a variable, `eval` of built text, an encoded command, or a script written now and run
later all hide the target from any hook, and the same agent can write PROGRESS.md and SPEC.md that way.
So the real approval gate is the harness's permission prompt on the gate commands (`mark-approved`,
`mark-done --force`, `restore-status`, which have no allow rule) plus your review of the PR. The
record and the tripwire below catch the accidental and literal routes, and make a deliberate bypass
visible; they are not a lock.

**The record.** Every status move `crew-task.py` makes (the gates, `mark-done --force`,
`restore-status`) appends a `TRANSITION: <from> → <to> ... [gate]` line to the task's PROGRESS.md
before it writes the spec (a failed spec write appends a stamped line back). A line counts only when
its text, before any `CREW_WORKFLOW`/`CREW_MEMBER` JSON suffix, ends with the stamp, and the spec's
`status:` must equal the target of the newest such line (DRAFTING when there is none; a spec with no
Status yet passes). `crew-tool.py task-log --step` refuses a status target or the stamp in its text or in those
variables (exit 2). `crew ls`, the TUI and `crew-task.py reconcile` read both files they already read
and show a mismatch as `TAMPERED (spec says X, crew-task recorded Y)`; `mark-approved`,
`mark-implementing`, `mark-done`, `ship` and the reconcile holds refuse it with the same words and
write nothing.

**The tripwire.** Where deny rules do not hold (Cursor) the `status` and `task-files` rules refuse an Edit or Write that moves the
Status and a Delete or `rm` of a task record; in Claude Code the `ask` rule on task specs and the `deny`
rules on `rm` under `~/.agent/tasks` do. The `owner-only` rule refuses `restore-status --acc*` from an
agent, and `crew-task.py` accepts no abbreviated option. Every other write to a task record is caught
by the integrity check above.

A task with no stamped line is legacy, from before the stamp: its recorded status is the newest
transition line, typed or untyped. A legacy DONE spec recorded IMPLEMENTING, or nothing, was closed by
hand before `mark-done` stamped: `crew ls --all` notes it `closed outside crew-task`; recorded
DRAFTING, APPROVED or ON-HOLD it skipped implementation and is TAMPERED. A stamped task is strict: a
DONE spec without a stamped DONE is TAMPERED. So is a task with a `.task-id` and a missing or empty
PROGRESS.md, unless its Status is DRAFTING or absent, so deleting the record never makes a task lenient.

`crew-task.py restore-status <TASK_DIR>` writes the stamped status back (or DRAFTING when nothing is
recorded; it refuses a legacy status no gate stamped) and prompts like the gates. `--accept <note>`
records the spec's status with the note; only the owner runs it, in their own terminal: the
`owner-only` rule refuses it from any agent shell, and the command itself refuses it without a terminal.

## The contract

A rule reads the normalised event on stdin and answers in no harness's format: a deny is `{"deny": MESSAGE}`, no
objection is exit `0` and no output, context is plain text, a stop's request to go on is `{"followup": TEXT}`, and a
rule that cannot read its input reports one line and exits `0`. Within a guard, a rule that fails is skipped with one
stderr line; the credentials rule denies the commands it scans instead. Each contract rule names its fail mode and
timeout (`hooks/contract.json`); the adapter turns them into the harness's registration. The shared preamble
is `hooks/lib/hook.sh`. The adapter encodes each answer:

| Outcome | A rule prints | Claude Code and Codex get | Cursor gets |
| --- | --- | --- | --- |
| Deny | `{"deny": MESSAGE}` | exit `2`, the message on stderr | `permission: deny` JSON, exit `0` |
| No objection | nothing | exit `0`, nothing | `{}` (a `failClosed` registration reads silence as a crash) |
| Context | text | stdout, or `additionalContext` after a tool call | `additional_context` at session start |
| Go on | `{"followup": TEXT}` | `decision: block` | `followup_message` |

A Claude allow is never a `permissionDecision: "allow"` payload, which would skip interactive approval.

## How a guard reads a command

The shell guards read a command the way the shell runs it, through one normaliser in
`hooks/lib/hook.sh`: quotes are removed with their content kept, `sh|bash|zsh -c` payloads,
`eval` and `$(...)` are read as commands of their own, the command is split on `;`, `&&`, `||` and
`|`, each segment is judged in its own tree (`cd`, `git -C`), and git's global options (`--no-pager`,
`-c k=v`, `-C`) are skipped. `git` behind a runner (`timeout`, `xargs`, `find -exec`, `nice -n 5`,
`sudo -u me`) is still git; a quoted `"git"` argument of another command is not. A quoted commit
message or a heredoc body stays data, except a heredoc, here-string or `echo`/`printf` text fed to a
shell with no `-c`, which is read as its script; what any other pipe feeds a shell is not read. A
command nesting more payloads than the normaliser reads is denied (`too-complex`).

The normaliser is [`shfmt`](https://github.com/mvdan/sh) (v3.14.1, from the `shfmt-py` wheel in
`~/.agent/venv`): the command is parsed into a real bash syntax tree (`shfmt --to-json`, read by
`lib/segments.jq`), which reads `$(...)` inside double quotes and in unquoted heredoc bodies
correctly. A command it cannot parse, or one that nests too deeply for the tree to stay small, is
denied as `too-complex`. `crew doctor` fails when shfmt is missing.

## Turning a guard off

Every blocking hook honours an off switch read from the harness's own environment (export it in the
shell that starts Claude Code or Cursor; a prefix on the agent's command does not reach the hook):
`EL_CAPITAN_GUARDS=off` turns them all off, and `EL_CAPITAN_GUARD_<RULE>=off` turns off one rule,
where `<RULE>` is the rule name upper-cased with `-` as `_` (`EL_CAPITAN_GUARD_CREDENTIALS`,
`..._WORKER_TREE`, `..._OWNER_ONLY`, `..._TOO_COMPLEX`, `..._SPEC_OWNER`, `..._STATUS`,
`..._DESTRUCTIVE_GIT`, `..._LOCAL_PR_REF`, `..._PR_REPO`, `..._SOURCE_EDIT`, `..._TASK_FILES`). Every
denial names both switches on its one line. The guards are a safety boundary, so turn one off for a session, not as a standing setting.

The review-address gate is the user's answer in `crew-address-review` Step 3; no hook or permission
rule records it.

The notification hook is not a guard and has its own switch: `EL_CAPITAN_NOTIFY=off`, set in the
same harness environment, turns the idle banner off. It needs `osascript`, so it is macOS-only; on
other systems it exits silently.
