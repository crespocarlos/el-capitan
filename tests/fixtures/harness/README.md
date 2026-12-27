# Harness payload fixtures

One JSON file per harness and native hook event (`<event>.json`, or `<event>-<tool>.json` for a tool event), in the
structure the harness sends; `tests/test_harness_parity.py` fills the `{placeholder}` values and runs each
through `elcap hook`'s normalize, dispatch and encode in process (the launcher's own tests run `elcap hook`). A value `"<string>"` is a field whose value no rule reads, as `elcap hook --record` writes it.

| Harness | Source | Live |
|---|---|---|
| `claude-code` | the Claude Code hooks reference (input fields per event) | verified |
| `cursor` | the Cursor hooks reference, the key lists in `~/.agent/state/capture-reply.log` and the 2026-11-27 probe log (field names only) | verified |
| `cursor-cli` | the same sources as `cursor`; the CLI loads the same local plugin | unverified: the CLI is not installed |
| `codex` | the Codex hooks docs: Claude-shaped events, `SubagentStop.last_assistant_message`; `rollout-subagent.jsonl` is the structure of a forked reviewer's rollout from a live review (2026-11-30, codex-cli 0.172.0), every text value synthetic, read by `test_capture_all_agents.py` | payloads unverified; rollout verified |

`PermissionRequest.json` has the structure recorded live on 2026-12-27 (Claude Code 2.1.358, codex-cli 0.180.0). `stop.json`
is built from the field names of the 2026-11-27 probe log, unverified live.

To refresh them from a live harness: `~/.agent/bin/elcap hook --record <dir>`, use the harness, then
`elcap hook --record off`; `<dir>/<harness>/` holds one redacted payload per event and tool. Copy the structure here
and put the placeholders back where the test fills a value.
