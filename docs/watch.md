# Watch

`~/.agent/bin/elcap watch` shows the work of Claude Code, Codex and Cursor on one screen. Each of them lists only its own
sessions, and Claude Code lists each config folder apart. Here they are joined by branch.

- **Needs you:** every approval and question that holds an agent up in the middle of its turn, longest wait first.
- **Tasks:** the ongoing branches, grouped by whose move it is, with their state, pull request and cost. The details of a
  row add its sessions, their tokens, and the open findings of its last review.

A task is a repository and a branch, worked out from git and the session logs. el-capitan stores no tasks. The screen only
reads: it starts, answers, resumes and merges nothing.

## Use it

| Command | What you get |
|---|---|
| `elcap watch` | The screen, read again every 3 seconds |
| `elcap watch --once` | The same list as plain text. A pipe gets this too |
| `elcap watch --all` | The plain list with the finished and idle tasks too |

| Key | What it does |
|---|---|
| Arrow keys, mouse | Choose a row. Its details show below: tokens and cost per session, and the open review findings |
| `Tab` | Move to the next part: "Needs you", "Tasks", the details, the notes. The arrow keys scroll the last two |
| `Enter` | Check the session again, then say where it is open, or the command that opens it. It never runs that command. For a task with several sessions it takes the one the row's state is about |
| `a` | Show the finished and idle tasks too, or hide them again |
| `r` | Read again now |
| `q` | Quit |

It looks back 14 days. On a terminal under 90 columns it leaves out the cost, which the details still show.

## Which tasks are shown

| Group | What is in it |
|---|---|
| Your move | An agent needs you. Or no agent works there, and a turn failed, went quiet or ended with a question, the pull request is approved or has changes requested, or its last review has open findings |
| Running | An agent works on it, also when its pull request is merged |
| Open | Every other task with an open pull request, or with work in the last 3 days and no pull request yet |
| Finished or idle | The rest: merged, closed, or without a pull request and either deleted or not worked on for 3 days. Only counted until you ask for it |

The groups are worked out at every look. There is nothing to pin, close or keep up to date. While the pull requests of a
repository are read for the first time, its tasks stay hidden unless an agent works there, because they may be merged.

Only your own pull requests are read, per repository the newest 100 and the newest 30 open ones. A branch whose pull
request is not among them, such as one a colleague opened, counts as having none.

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
- **Codex** runs the hook only after you [trust it once](install.md#codex-trust-the-hooks-once). Until the hook has run
  after an install, the notes say that approvals may be missing.

## What the states mean

| State | Meaning | What to do |
|---|---|---|
| `needs you` | An approval or a question holds the turn up | Answer it. `Enter` says where |
| `working` | A turn is running | Nothing |
| `quiet` | A Codex or Cursor turn is open, but its log has gained nothing for 10 minutes | Look at it: a long command, a crash, or an approval that Cursor, or Codex without its hook, does not report |
| `asked you` | A Claude Code turn ended with a question, or on a usage limit. Nothing runs, and Claude Code keeps saying so for weeks | Go on with it, or leave it |
| `turn ended` | The agent finished and waits for your next message | Nothing, or go on |
| `turn failed`, `stopped` | The turn ended with an error, or was interrupted | Look at it |
| `moved on` | The session works on another branch now | Nothing here |
| `closed` | Claude Code does not list the session as running | `Enter` gives the command that opens it again |
| `not available` | The harness could not be asked, or its log does not say | See the notes |

With several sessions, a task shows the one that matters most: `needs you` first, `moved on` last. `2 open
findings` in place of a state means that el-capitan's last review of the branch has two findings without a recorded
decision, and nothing more urgent waits. Asking the agent to address the review clears them, except the questions it asks
you: each of those stays until you answer it.

`3 files unreviewed` means that three files of the branch differ from what its last review read, and no finding waits. It
only reminds you: it moves the task to no other group and stops nothing. A branch without a review shows nothing, and so does one
whose worktree is gone or on another branch.

## How tokens are counted

The details of a task say what the model wrote, and what it read: everything it was given, new input and the cache.

Every message counts once, for the checkout in use at that point. A session that moves from one worktree to another is
split between their branches, and a subagent starts where its parent was. The branch comes from git's own record of
switches, or, for a worktree that is gone, from the command that created it.

Work on `main` counts there only after something was changed on it. The rest, such as reading code before a branch exists,
is not guessed: the line above the tasks says which share was not assigned. Reading another repository moves nothing there
either, only a change does.

## What the cost means

`COST` is what those tokens cost at the API list prices of Anthropic and OpenAI. With a subscription it is not your bill,
but what the same work would have cost through the API.

- Every request is priced by its own model. Some models cost more for a long prompt, and that is counted.
- A `+` means that some tokens have no known price, or that a Cursor session took part, which reports no tokens. The
  details name them. `n/a` means that nothing could be priced.
- Not counted: web searches and other tools a provider bills apart. Fast mode in Claude Code has no price here, so it shows
  as a `+`. Codex requests count at the standard price, because the reader does not see their speed.
- The prices are in `src/core/prices.json`, checked on 2026-12-27. They do not update by themselves.

## What is saved and sent

- **Saved:** one file per open question in `~/.agent/state/questions/`, readable only by you. The `open-question`
  [hook rule](hooks.md) writes it, and it is deleted once the question is closed. It holds the harness, the folder, the
  session's id and log path, and the command, question or file path, cut to 300 characters. Secrets are masked as in
  [phone alerts](hooks.md#phone-alerts), with the same limits. It works with phone alerts off.
- **Sent:** nothing but `gh` reads of your own pull requests, at most every 3 minutes per repository. When one fails, the
  last answer stays with its age.
