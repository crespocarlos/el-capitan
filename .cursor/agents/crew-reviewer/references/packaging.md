# Package assembly and dispatch evidence

Step 5–6 detail for `crew-reviewer`. The tool owns composition; this file says what to write, what
to check, and how the evidence reaches a persona. `REVIEW_ROOT` is the review directory.

## Layer map (diff modes only)

`prepare` (crew-reviewer Step 2) writes `diff.patch`, `paths.txt` (the changed paths, one per line,
which the `--files` gates need; no other step writes it) and the hunk files below. In self and changes
mode it also writes `manifest.json`, the per-file content id that tells two rounds at one `HEAD`
apart, and sets `assemble.json` `prior_review_dir` to the earlier round, so every package gains its
findings under `## Already reported in an earlier round`: that block stops a reworded re-raise. A PR
review has no task-level round. Its summary line names the prior round and how many files are
unchanged since; more than half is what makes `--since-last-review` worth offering, carried in the
report's `### Reviewers` line. No prior round is a success, not a gap.

`hunks.json` holds the ids the coverage gate checks, `hunks.md` the index plus bodies for the mapping
pass only, `hunks.index.md` the index alone for persona packages, and `package.diff` the diff with
each generated file's hunks collapsed to one note line. Packages embed `package.diff`, never
`diff.patch`. With `--since-last-review --reviewed <prior>/manifest.json`, `crew-review-hunks.py`
also collapses every file whose bytes the earlier round already read, naming its ids in the note;
that flag is opt-in because a hunk unchanged since the last round can still be newly wrong.

Dispatch `reviewer-layers` with `hunks.md` and save its reply verbatim as `layers.reply.md`;
`review-dispatch` validates its block, writes `layers.json` and checks that every hunk lands in one
layer. On its refusal, re-dispatch `reviewer-layers` once with the error text; if it still fails,
delete `layers.reply.md` and dispatch without a map. It reports no findings and is not a persona. In
PR mode the diff comes only from `gh pr diff`, never the local checkout.

**A map assertion must be grounded in its own hunks.** `reviewer-layers` sees hunk bodies and no
repository, so an explainer about anything outside them is a guess that three personas then restate
as a `[needs more info]`. When reading the map, drop any
explainer or `hunkNotes` claim its hunks do not show, and when reviewing a map that reached a real
run, verify such a claim against the diff before quoting it.

Without a map, personas get their normal size-gated package with no `## Reading map` section, and
`review-finish` names the skipped coverage gate in the report; with one, it rejects a hunk left out.

## Hunk reference

The tool appends each id, file and changed-line range from `hunks.index.md` under `## Hunk
reference`, with the hunk-citation sentence ([context tiers](context-tiers.md)), so every persona
can cite the ids `review-finish` requires, in the `path:line (h7)` form.

## assemble.json

`prepare` writes `$REVIEW_ROOT/assemble.json` with `repo`, `mode`, `size_gate`, `selected`,
`prompt_files` (the changed prompt files), `prior_review_dir`, `mode_kind`, and `pending`: the keys
you write (`questions`, a spine `size_gate`); edit it, then run `~/.agent/bin/crew-tool.py review-dispatch "$REVIEW_ROOT"`. Other keys:
`consumers` (`[[path, start, end, label], …]`) and `guidance_keep` (`{persona: [level-2 heading
prefix, …]}`, optional). `mode_kind: "pr"` refuses `consumers` and `prompt_files`, which would come
from the local checkout. Exact shapes: the `assemble.json` section of `src/crew/TOOLS.md`.

Two settings keep the size honest. The prompt tier elides the regions `package.diff` already quotes
and keeps every unchanged line, so a rule that collides with surrounding text stays visible.
Guidance is ranked per lens and capped by default (`task_guidance_kinds.py`), and the package names
what the cap dropped. `guidance_keep` overrides a lens (`["*"]` keeps all); a prefix matching no section
fails the run and lists the available ones.

## Questions for each lens

Every package ends with `## Questions for this lens`: 2 to 5 questions you write for that persona from
the diff and the spec's risks. Each names a concrete input, path or claim and asks what happens, in the
persona's lens: an input that breaks the change (Adversarial), the approach against its alternatives
and a consumer (Architecture), the user's next step (Product Flow), a rule that collides or fires
too late (Prompt Quality), a test a wrong implementation would pass (Code Quality). A question the
diff answers wastes the budget.

Diff modes write them in `assemble.json` `questions` (assembly refuses an empty list); the tool renders
them last, after the evidence. Spec and idea packages append them by hand. `prepare` and the tool stamp
the run in `manifest.json`, and `review-dispatch` refuses a stamped package without the section or
with other than 2 to 5 unindented list items under its last copy.

## Why the tool, not the hand

The tool writes the shared contract, `lookups.md`, mode block, hunk reference and memory first, then
`package.diff` in full, then the per-persona material — size gate, spec, reading map, guidance,
prior-round block, consumers, and prompt extras — in one fixed order, listed in
[context tiers](context-tiers.md#package-section-order). The shared head and the diff come first
because every persona receives them byte for byte: a harness that caches a prompt prefix then pays
for them once per run instead of once per persona. A subagent loads only its own
persona file, so a rule living in a reference file reaches it only if the package carries it.
Composing by hand can deliver a prebuilt header instead of the contract, which the package checks
cannot see: they check the rules whose absence is detectable, not that two reviewers read the same
evidence. `evals/tools/test_assemble_packages.py` checks that every
package opens with the same contract and hunk reference.

In spec and idea reviews there is no diff, so the tool does not apply: compose by hand in the same
order, the contract (`reviewer-contract.md`, one blank line, `reviewer-reads.md`) and `lookups.md`
first. A PR review appends excerpts from `head/files/` ([PR review mode](pr-mode.md)).

## The reply marker

Each prompt `review-dispatch` and `review-finish` return already opens with its marker line: send it
unchanged. With a task, add `crew-task: <TASK_DIR>` as the next line, so the hook records usage.
