# Watch

`~/.agent/bin/elcap watch` shows the work of Claude Code, Codex and Cursor on one screen. Each of them lists only its own
sessions, and Claude Code lists each config folder apart. Here they are joined by branch.

- **Needs you:** every question and approval that waits, longest wait first.
- **Tasks:** one row per branch, with its sessions, their state, its pull request, the findings of its last review that
  nobody decided on, and its tokens.

A task is a repository and a branch, worked out from git and the session logs. el-capitan stores no tasks. The screen only
reads: it starts, answers, resumes and merges nothing.

## Use it

| Command | What you get |
|---|---|
| `elcap watch` | The screen, read again every 3 seconds |
| `elcap watch --once` | The same list as plain text, newest 20 tasks. A pipe gets this too |
| `elcap watch --all` | The plain list with every task |

| Key | What it does |
|---|---|
| Arrow keys, mouse | Choose a row. Its details show below: tokens per session, and the undecided findings |
| `Tab` | Move between "Needs you" and "Tasks" |
| `Enter` | Check the session again, then say where it is open, or the command that opens it. It never runs that command |
| `r` | Read again now |
| `q` | Quit |

It looks back 14 days. On a narrow terminal it keeps the task, state, pull request and last activity.

## What each harness can report

| | Claude Code | Codex | Cursor |
|---|---|---|---|
| Approval waits | yes | yes, once its `PermissionRequest` hook has run | no: no Cursor hook or log says so |
| Question waits | yes | yes, from its log | no |
| State now | its own list, `claude agents --json` | its log: turn open or ended | its log: turn ended or failed |
| Tokens | yes | yes | no |

What cannot be seen is named under the list ("Not seen here"), so an empty "Needs you" never means more than it says. A log
whose format is not recognised is named with the harness's version, and never counted as zero tokens.

- **Codex approvals** stay listed until the approved command ends, because Codex logs the approval only then.
- **`quiet`** means that a turn is open but its log has gained nothing for 10 minutes. It may be a long command or a crash.
- **Codex** runs the hook only after you [trust it once](install.md#codex-trust-the-hooks-once).

## How tokens are counted

`WRITTEN` is what the model wrote. `READ` is everything it was given: new input and the cache.

Every message counts once, for the checkout in use at that point. A session that moves from one worktree to another is
split between their branches, and a subagent starts where its parent was. The branch comes from git's own record of
switches, or, for a worktree that is gone, from the command that created it.

Work on `main` counts there only after something was changed on it. The rest, such as reading code before a branch exists,
is not guessed: the line above the tasks says which share was not assigned.

## What is saved and sent

- **Saved:** one file per open question in `~/.agent/state/questions/`, readable only by you. The `open-question`
  [hook rule](hooks.md) writes it, and it is deleted once the question is closed. It holds the harness, the folder, the
  session's id and log path, and the command, question or file path, cut to 300 characters. Secrets are masked as in
  [phone alerts](hooks.md#phone-alerts), with the same limits. It works with phone alerts off.
- **Sent:** nothing but `gh` reads of your own pull requests, at most every 3 minutes per repository. When one fails, the
  last answer stays with its age.
