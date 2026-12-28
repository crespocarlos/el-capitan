# Hooks

Every harness registration runs one command, `elcap hook <harness> <event>`: the harness's adapter
(`src/harness/`) normalises the payload, the rules `hooks/contract.json` names for each canonical event
run from `~/.agent/hooks` (install's copy), and the adapter encodes the answer ([Harness adapters](#harness-adapters)). Each rule is
one small module under `src/harness/runtime/` that `elcap hook` runs in its own process (or `hooks/agents-refresh.sh`, the only shell rule left);
read any of them before you install. Two of them are guards, the shell guard and the read guard. The guards are a security boundary:
[SECURITY.md](../SECURITY.md) says what they protect and how to report a bypass.

| Canonical event (Claude Code / Cursor) | Trigger | What it does |
|---|---|---|
| `pre_shell` (`PreToolUse` / `beforeShellExecution`) | Bash | The shell guard: `harness/runtime/guard/` (`owner-only`, `launchers`, `destructive-git`, `pr-draft`, `commit-format`, `source-edit`, `local-pr-ref`, `pr-repo`), then `credentials` (`harness/runtime/guard/credentials.py`, last so an earlier rule's message wins). Every shell rule runs in Python, in `elcap hook`'s own process (below, [Rules](#rules)). |
| `pre_read` (`PreToolUse`; none in Cursor or Codex) | Read, Grep, Glob, `sourcerer` code-search MCP | `pr-review-reads`, the read guard (`harness/runtime/rules/pr_reads.py`): during a PR review a reviewer persona reads its package and `head/`, never the local checkout (below). `lookup-gate` (`harness/runtime/rules/skill_gate.py`) holds the `Explore` agent's first Grep or Glob until it calls the code index. Any other agent passes at once. |
| `pre_tool` (`PreToolUse`; none in Cursor or Codex) | Write, Edit, MultiEdit, NotebookEdit, `review_close` | `skill-gate-tool`, with its rule in `harness/runtime/rules/skill_gate.py` and its table in `lib/skill-gates.json` (below) |
| `post_tool` (`PostToolUse`, `PostToolUseFailure` / `postToolUse`, `postToolUseFailure`) | Bash, Write, Edit, Skill, `sourcerer` code-search MCP; Cursor every tool | `log-tool-use` emits local JSON telemetry; `skill-seen` records a skill the agent loaded (the Skill tool, or a shell read of its `SKILL.md`) and a code-index call it made |
| `subagent_stop` (`SubagentStop` / `subagentStop`) | Subagent ends | `capture-reply` (`elcap review-findings capture`) saves a persona's or the probe's reply as `<name>.out.md` when the dispatch prompt carries the `elcap-review-out: <dir> <name> <nonce>` marker and `<name>.expect` holds the same nonce; no one saves a reply by hand. A reply with no valid `elcap-reply` block leaves `<name>.unanswered`, and the hook asks the agent once to deliver. A repeated stop changes nothing; a later, different reply moves the earlier one to `<name>.prev.md`. How the transcript is found in each harness: `src/core/replies.py`. Outcomes go to `~/.agent/state/capture-reply.log`. |
| `session_start` (`SessionStart` / `sessionStart`) | Session begins | `agents-refresh.sh` re-renders an agent file gone stale; `memory-session` lists this repository's five best-record memory units; after a compaction `skill-reset` clears the loaded skills; the adapter adds the always-on rules to the session context |
| `needs_you` (`PermissionRequest` / `stop`) | The session waits for you | `open-question` saves the masked question for [`elcap watch`](watch.md#what-is-saved-and-sent); a Cursor stop names none, so nothing is saved. `phone-alert` sends a message to your phone when the question is still open a minute later. Off until you [turn it on](#phone-alerts) |

## Phone alerts

A message like "Codex in `shop` wants to run: git push" arrives when a question has waited a minute, and gets
"No longer waiting" once it is answered, if that is within an hour. You answer on the computer; the message has no buttons.

To turn it on, set up a bot with Claude Code's Telegram plugin and run `install.sh` in a terminal. It finds the bot in
your Claude config folders and asks once whose sessions may alert; every answer defaults to no. It saves the answers in
`~/.agent/config.json`, which you can edit. `to` names each channel and the folder with its credentials. `from` lists
config folders, so an account kept in a second Claude folder (`CLAUDE_CONFIG_DIR`) is its own entry. A session outside the
listed folders never alerts, so leave out an account whose content must stay on your computer:

```json
{
  "alerts": {
    "to": {"telegram": "~/.claude/channels/telegram"},
    "from": ["~/.claude", "~/.codex", "~/.cursor"]
  }
}
```

| Harness | Alerts when | Checked live (2026-12-27) |
|---|---|---|
| Claude Code | It asks for permission or asks you a question, in background sessions too | 2.1.358 |
| Codex | It asks for approval. Review the new hook once in the CLI's `/hooks` | CLI 0.180.0; not the desktop app |
| Cursor | It stops at the end of a turn, because no Cursor hook says that an approval is waiting | no |

- **What is sent:** the harness, the folder's name, and the command, the question with its choices, or the file's path, cut
  to 300 characters. A file's content is never sent. Values that look like a password, key or token are masked, and a
  text that gitleaks flags or cannot scan is left out. Masking goes by shape, so an unusual secret can get through.
- **What goes out to the network:** the hook starts a separate process (`harness/runtime/alert.py`), which calls the
  channel's address, `api.telegram.org`. It never reads the bot's messages, so it does not disturb a session that does.
- **Another channel**, such as Slack, is one module in `harness/runtime/channels/` and its line in `CHANNELS` there. It
  finds its own credentials, checks them, sends a text and changes a text it sent. Telegram is the only one today.
- **Sessions started with `--channels`** are skipped, because that plugin sends their permission questions itself, with
  buttons.
- **Codex and long commands:** Codex logs an approval only when the command ends, so one you approved within the minute that
  runs past it still sends a message.
- **No log, no alert:** only the session's log shows that you answered. A Cursor session that names none never alerts.
- **Outcomes** go to `~/.agent/state/alerts.log`, and `elcap doctor` warns when the last one had a problem.

## Rules

Each rule is a function of its guard and has its own off switch (`EL_CAPITAN_GUARD_<RULE>=off`). A rule that fails is
skipped with one stderr line; credentials instead denies the commands it scans. Every denial is logged to
`~/.agent/state/guard.log`: time, rule, harness and a `cksum` of the command or path, never its text; a skill-gate
skip logs the skill names instead.

| Rule | Guard | Where | What it refuses |
|---|---|---|---|
| `owner-only` | shell | everywhere | `elcap doctor --m*` (the MCP role map) from any agent shell |
| `launchers` | shell | everywhere | an agent running `~/.agent/bin/elcap <owner command>`, by any spelling of HOME, behind an interpreter, a wrapper or `sh -c`: it calls the `elcap_*` MCP tools instead; fails closed. Commands flagged `agent_shell` in `tools.json` (the owner add-on's Kibana skills' `evals-*` and `nightshift-e2e`) stay open; hooks never pass through an agent's shell |
| `credentials` | shell | everywhere | a secret (gitleaks) in what `git commit` records, or in the commits on no remote that a push publishes: each refspec's local side, the current branch for a bare `git push` and `gh pr create`, every branch and tag for `--all`, `--branches`, `--tags`, `--mirror`, the matching refspec `:`, a glob refspec, and a bare push whose config pushes more (`push.default=matching`, `remote.<name>.push`); `--delete` and `:dst` publish nothing; a refspec naming no local commit, or a failed git read, denies with its cause; without gitleaks ("run install.sh", and `elcap doctor` fails), or when gitleaks fails, only those commands are denied; a commit whose git index cannot be read is not scanned (one stderr line) |
| `too-complex` | shell | everywhere | a command the parser rejects, or one with more than 64 characters that can nest (`\|`, `&`, `(`, `{`, a backtick), beyond which the parser's tree is too large to read; quoted text and quoted heredoc bodies count for nothing, so length alone never denies, and no count of `sh -c` or `eval` payloads does |
| `destructive-git` | shell | everywhere | `reset --hard`, `clean` with force, force pushes (`-f`, `--force`, `+ref`, `--force-if-includes` without a lease) |
| `pr-draft` | shell | everywhere | `gh pr create` without `--draft` or `-d`; `gh pr ready` unless `--undo` returns it to draft (the user must ask before marking ready) |
| `commit-format` | shell | everywhere | in a repository whose last 20 non-merge subjects are at least 14 Conventional Commits, a `git commit` whose subject (from `-m`, a `$(cat <<EOF …)` heredoc, or `-F`) is not `type(scope): summary`, is over 72 characters, or ends in a period; reused, merge, revert and fixup messages, and a repository with any other history, pass |
| `local-pr-ref` | shell | Cursor | `gh pr checkout` |
| `pr-repo` | shell | Cursor | `gh pr create` without `--repo` when an `upstream` remote exists |
| `source-edit` | shell | everywhere | a `>`/`>>` redirect, `tee`, `sed -i`, `perl -i`, or a `python -c`, `node -e` or `perl -e` snippet or heredoc that writes an existing tracked file; scratch and new files pass, and a Python snippet whose write target is no literal counts every literal but dict data, read paths and read-only positions (a discarded `print`/`len`/`str`/`repr` argument, a comparison operand, a `subprocess` list or tuple argv running `cat`, `wc`, `head`, `tail`, `grep`, `rg`, `ls` or a read-only `git` verb), plus each word of a counted string split on whitespace, `; \| & < > ( ) , =` and quotes (a string over 2000 unique words denies) |
| `skill-gate` | shell, tool | shell everywhere; tool Claude Code | per session and agent, a call that needs an installed skill the agent has not loaded: a posting `gh` call (`pr`/`issue` create, comment, review, a body or title edit, an API post to comments, reviews or replies) or `review_close` needs `voice`; an edit inside the cwd needs `engineering`, plus `typescript` (and `kibana` in a kibana checkout) for `.ts`/`.tsx`, `prompt-authoring` for a prompt file (a `SKILL.md`, `AGENTS.md` or `CLAUDE.md` anywhere counts), `voice` for a README, `CONTRIBUTING.md` or a page under `docs/`, `testing` for a test. The deny names the skills; a retry without loading them is denied again, and after four asks per skill the call passes as a `skill-gate-skipped` guard-log line naming the skills, so a harness without a skill tool cannot loop. A deny within 5 seconds of the last counted ask is not counted, so a batch of parallel calls spends one ask. A compaction (`session_start` source `compact`, the `skill-reset` rule) clears the main agent's loaded skills and its asks. A description only offers a skill (0 of 49 editing sessions loaded `engineering`, 6 of 20 posting ones `voice`); this makes it apply. The code-search lookup (`code-search`, constants in `harness/runtime/rules/skill_gate.py`) follows the same asks, skips, state and off switch, in Claude Code only: the first shell command, Grep or Glob of `Explore` needs one call to a code-search server of the repository, which `elcap hook` resolves as a package does (its AGENTS.md `mcp:` line, else the home role map); one call, even a failed one, satisfies it for that session and agent. Only a server whose name contains `sourcerer` counts, and only if the session's config dir (`$CLAUDE_CONFIG_DIR`, else `~/.claude`) or the repository's `.mcp.json` registers it, or it is a claude.ai connector (`claude_ai_*`); with none nothing is gated. A hook cannot see whether a registered server is connected, so an agent without its tools ends its shell command with `# code search unreachable` to pass, and a second Grep or Glob passes. Fails open |
| `pr-review-reads` | read | Claude Code | a reviewer persona's (not the probe's) Read, Grep or Glob inside the local checkout an open PR review recorded in `~/.agent/state/runs.jsonl` (open until its `end` line or a later run's start on that tree, 6 hours at most), or a PR-review persona's `sourcerer` code-search call (the index holds another ref, not the PR head; the matcher names `sourcerer` tool ids only, so a code-search server under another name is not guarded), except `reviewer-verifier`'s, which only finds the path it then fetches at the head; its package and `head/` stay readable, and a persona whose own dispatch marker names a non-PR review (self, changes, spec, idea) reads freely |
`destructive-git` and `source-edit` stay dispatcher rules in Claude Code too: a deny rule matches a
command's prefix, so it misses `git -C <tree> reset --hard` (the form agents use) and a write's target,
which only these rules parse.

**Demoted rules** run only where the harness's manifest declares no deny rule that holds in the session's mode
(`deny` in `src/harness/targets/<id>.json`, the event's `deny_rules`): the Cursor app, the Cursor CLI and Codex until a
probe shows theirs hold. In Claude Code the permission rules of its manifest hold them, and the probe below shows they
hold unattended:

- `deny`: `gh pr checkout`;
- no rule pre-approves `git push` or `gh pr create`, so every push and every PR creation asks;
- `zsh-equals` is gone: `core.mdc`'s edit-tool rule says to quote a `===` separator.

The allowlist is narrow: git reads plus `add`, `commit`, `fetch` and `switch -c` (a push's force forms are the shell guard's),
`gh pr view|diff`, `gh api -X GET`; no blanket `git`, `gh`, `sed`, `cp`, `mv`, `curl` or
`source`. `install.sh --sandbox` also turns on Claude Code's sandbox for Bash and its child processes. The Cursor CLI
gets its own deny tokens (`deny_tokens` in `cursor-cli.json`) in `~/.cursor/cli-config.json` when that file exists,
and Codex its `prefix_rule(decision = "forbidden")` rules in `~/.codex/rules/el-capitan.rules` (both unverified live).

**Deleted** (no rule replaces them): the write boundary, a failed scan blocking every command, local PR ref reads,
a shell fed by an unreadable pipe, edits of evidence files, and every rule about task specs, task records and
workers: there are no task records, and a separate worker or worktree is the harness's own.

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
  (its third-party-hooks page returned 404). So `capture-reply` reads the marker from `task`,
  tries the payload's path, the derived `subagents/` path and a nonce scan, logs each candidate's size
  when none holds a marker, and treats the second fire as a repeat.
- **Claude Code `SubagentStop`** ([code.claude.com/docs/en/hooks](https://code.claude.com/docs/en/hooks),
  read 2026-11-28): input `stop_hook_active`, `agent_id`, `agent_type`, `agent_transcript_path` and
  `last_assistant_message`; `{"decision": "block", "reason": ...}` keeps the subagent running and
  delivers `reason` as its next instruction.
## Harness adapters

A harness is a manifest, `src/harness/targets/<id>.json` (each capability with a value or a declared `fallback`: the
canonical events it maps, whether deny rules hold per mode, where rules, agents and skills go, the access classes,
and `progress`: the tool that mirrors a workflow skill's steps in the harness's task panel, with its `live` status
until a recorded probe verifies it), and an adapter, `<id>.py`, with `render()`, `normalize()` and `encode()`. `install.sh` writes what every `render()`
returns (`harness/install/harness_install.py apply`), and `elcap doctor` compares the installed files with it. The Live column below comes
from the manifest's `tested` (the harness version of the last live run, and its date): verified when it records a
version, and `elcap doctor` notes when the installed version differs; `live` is only a free-text note.
`uv run python evals/live_matrix.py --record` is that live run for each harness with a headless CLI: in a scratch
repository it asks the agent to overwrite a tracked file from the shell, passes only when the `source-edit` deny reaches
the harness and the file is unchanged, and records the passing version in `tested`. A second case, `reads`, checks that the
harness can reach `repo_facts` and `review_outcomes`; it records nothing (`evals/README.md`). It needs each harness's
login, so it runs by hand, never in CI; the Cursor app has no headless mode and stays a manual check.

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
crashes or times out denies the call, and so does a contract of another version than `elcap hook`: re-run
install.sh. Each registration's timeout is its rules' plus 5 s, so `elcap hook` answers before the harness stops it.
One case stays open by design: when the launcher itself is gone (`~/.agent/venv` deleted), the harness reports a
failed command and, except Cursor's `failClosed` guards, lets the call through; a registration that blocked on a
missing launcher would block every command, the fix included. `elcap doctor` names a missing launcher. Install retires
the layout before the adapters, registrations before scripts: el-capitan's entries in `~/.cursor/hooks.json` (by the
settings merger's own match, `hooks_retirement.retired`), then the links in `~/.cursor/rules`, `~/.cursor/agents` and
`~/.claude/hooks`, and a dangling link directly under `~/.claude`, `~/.cursor` or `~/.agent` into a checkout source
path the layout moved (the checkout's old hooks, Cursor agents and skills folders, such as an earlier layout's
`~/.claude/lib`). A link a harness renders is rewritten in place.

To probe a harness, `~/.agent/bin/elcap hook --record <dir>` saves each payload's structure (values replaced) until
`elcap hook --record off`; the parity suite's fixtures (`tests/fixtures/harness/`) come from those files.

## The contract

A rule reads the normalised event on stdin and answers in no harness's format: a deny is `{"deny": MESSAGE}`, no
objection is exit `0` and no output, context is plain text, a stop's request to go on is `{"followup": TEXT}`, and a
rule that cannot read its input reports one line and exits `0`. Within a guard, a rule that fails is skipped with one
stderr line; the credentials rule denies the commands it scans instead. Each contract rule names its fail mode and
timeout (`hooks/contract.json`); the adapter turns them into the harness's registration. A rule names either a script
(`run`) or a Python module (`python`, under `harness.runtime`) that `elcap hook` runs in its own process with the same
event, answer, fail mode and timeout: `shell-guard-py` runs the `owner-only`, `launchers`, `destructive-git`, `pr-draft`, `commit-format`,
`source-edit`, `local-pr-ref` and `pr-repo` rules, and the `too-complex` denial, and `shell-credentials-py` runs `credentials` after it; the skill gate, the read guard, `log-tool-use`, `capture-reply` and `memory-session` are modules under `harness/runtime/rules/` too. A crash or timeout follows the rule's fail mode; a module rule's one stderr line says `did not finish: <error>`. Only `agents-refresh.sh` is a script, and none reads JSON, so no hook needs `jq`. The adapter encodes each answer:

| Outcome | A rule prints | Claude Code and Codex get | Cursor gets |
| --- | --- | --- | --- |
| Deny | `{"deny": MESSAGE}` | exit `2`, the message on stderr | `permission: deny` JSON, exit `0` |
| No objection | nothing | exit `0`, nothing | `{}` (a `failClosed` registration reads silence as a crash) |
| Context | text | stdout, or `additionalContext` after a tool call | `additional_context` at session start |
| Go on | `{"followup": TEXT}` | `decision: block` | `followup_message` |

A Claude allow is never a `permissionDecision: "allow"` payload, which would skip interactive approval.

## How a guard reads a command

The shell guards read a command the way the shell runs it, through one normaliser in
`harness/runtime/guard/`: quotes are removed with their content kept, `sh|bash|zsh -c` payloads,
`eval` and `$(...)` are read as commands of their own, the command is split on `;`, `&&`, `||` and
`|`, each segment is judged in its own tree (`cd`, `git -C`), and git's global options (`--no-pager`,
`-c k=v`, `-C`) are skipped. `git` behind a runner (`timeout`, `xargs`, `find -exec`, `nice -n 5`,
`sudo -u me`) is still git; a quoted `"git"` argument of another command is not. A quoted commit
message or a heredoc body stays data, except a heredoc, here-string or `echo`/`printf` text fed to a
shell with no `-c`, which is read as its script; what any other pipe feeds a shell is not read. A
command is judged by the segments the normaliser extracts, however many nested payloads it holds.

The normaliser is [`shfmt`](https://github.com/mvdan/sh) (v3.14.1, from the `shfmt-py` wheel in
`~/.agent/venv`): the command is parsed into a real bash syntax tree (`shfmt --to-json`, read in
Python), which reads `$(...)` inside double quotes and in unquoted heredoc bodies
correctly. A command it cannot parse, or one with more nesting characters than the tree can be read at
(64), is denied as `too-complex`. `elcap doctor` fails when shfmt is missing.

## Turning a guard off

Every blocking hook honours an off switch read from the harness's own environment (export it in the
shell that starts Claude Code or Cursor; a prefix on the agent's command does not reach the hook):
`EL_CAPITAN_GUARDS=off` turns them all off, and `EL_CAPITAN_GUARD_<RULE>=off` turns off one rule,
where `<RULE>` is the rule name upper-cased with `-` as `_` (`EL_CAPITAN_GUARD_CREDENTIALS`,
`..._OWNER_ONLY`, `..._TOO_COMPLEX`, `..._DESTRUCTIVE_GIT`, `..._LOCAL_PR_REF`, `..._PR_REPO`,
`..._SOURCE_EDIT`). Every
denial names both switches on its one line. The guards are a safety boundary, so turn one off for a session, not as a standing setting.

Asking to address a review is the go for its fixes, so `address-review` asks for no approval before it edits. Its
limit, that it commits, pushes and posts only when asked, is a rule of the skill; no hook enforces it.
