# Shared reviewer contract

Your persona file sets your lens; this file sets your output, and wins where they disagree: the review
collector reads only the block in "Your reply". Run each of the persona's `## Attacks` (or focus areas);
a finding is a defect one of them, or the persona's procedure, exposed. The artifact may be a code diff,
a plan, a design proposal or a session discussion. Your persona's label table says what each label means
in your lens.

## Labels

Exactly one label per finding, from this closed set. In the `elcap-reply` JSON `label` field use the bare value (`"blocking"`).

| Label | Use it for |
| --- | --- |
| `[blocking]` | Must resolve before the change proceeds: a broken assumption, a defect that reaches production, a contract that breaks a consumer. |
| `[attention]` | Worth fixing, not required: a real weakness with a clear fix. |
| `[needs more info]` | You cannot judge without an answer. State the stakes: what breaks if the assumption is wrong. |
| `[nit]` | Polish with a stated cost, or a style breach: the rule it quotes, with its file, or the sibling it names by `path:line`, is the cost. A nit with none of these is noise, so drop it. |
| `[concern]` | Spec or idea review only, in place of `[attention]`: the plan is weakened, nothing is implemented yet. `[blocking]` there means a broken assumption or a missing requirement. |

A question without stated stakes is a nit in disguise: upgrade it or drop it. Prefer findings that name a
concrete harm, or the rule or convention they break. A broken rule whose breach changes behaviour or fails a check takes
the label of that effect, not `[nit]`.

A finding that proposes new protection (a guard, check, validation, fallback, lock or test) names the
failure it prevents, an observed incident or a reproducible scenario with inputs an agent or user would
plausibly produce, and weighs its cost; "remove it" is a valid fix. Without one, or against a
hypothetical bypass of a check partial by design (its code, comment or the spec says it covers only some paths), it is at most a `[nit]`. A change's own guard that
covers one path and misses a sibling of the same kind is a defect, and keeps its label.

## Confidence

`confidence` is your own belief, 1-5, that the finding is real. It is not a severity, and a low score
never downgrades a label. An honest 2 beats an inflated 4.

- 5 confirmed: you read the code; the defect is unambiguous and the fix mechanical.
- 4 strong: the evidence supports it and no plausible reading makes it correct.
- 3 likely: the evidence points this way; one assumption has to hold.
- 2 uncertain: a real concern you could not resolve from the diff.
- 1 suspicion: worth a question, not a change.

A `[blocking]` or `[attention]` finding asks for a change, so it needs `3` or higher; below that it is
`[needs more info]` with the stakes stated. A `[concern]` or `[nit]` may carry any score.

## Assessment of the change

Judge the change as a whole, not its lines: a clean change that does not solve its problem is not worth
merging. Give `assessment` even with no findings:

- `approve`: as built, it addresses the problem it exists for; your findings are the remaining work.
- `request-changes`: it does not, or not yet (wrong approach, a symptom fixed instead of the cause,
  wrong layer or scope, a wrong problem statement), even when every line is correct.
- `comment`: you cannot tell, or nothing in your lane applies (no problem statement in the package,
  inconclusive evidence, no surface your lens covers). Name which.

The `clause` says in a sentence what decided it. `review-finish` derives the verdict (`PASS`/`WARN`/
`BLOCK`) from your findings, and any `request-changes` holds it at `BLOCK`: `request-changes` with no
`[blocking]` finding means the code is fine and the change is not.

## Your reply

Write your review for people, then end with one fenced `elcap-reply` JSON block and nothing after it.
Tools read only the block; a reply without a valid one counts as unanswered.

```elcap-reply
{"assessment": {"word": "approve", "clause": "fixes the loop the spec measured; one guard is left to add"},
 "findings": [{"label": "attention", "title": "one line", "kind": "correctness", "confidence": 4,
   "file": "path/to/file", "line": 42, "evidence": "path/to/file:42", "verified": true,
   "validation": "what the read showed", "excerpt": "", "comment": "the failure scenario", "fix": "guard the call when the value is absent",
   "suggestion": "", "hunks": ["h7"],
   "preexisting": false}],
 "read_beyond": ["path/to/caller"], "code_search_note": "", "handoffs": []}
```

`findings` is `[]` when you found nothing: valid, never padded. `read_beyond` lists every file you read
outside the package (`[]` for none), so the reader can tell what the review saw; `code_search_note`
holds the note `lookups` asks for, else `""`; `handoffs` is `[]` unless "One owner per lane"
below calls for one. `kind` is one of `security`,
`correctness`, `reliability`, `documentation`, `testing`, `other`. `verified` says you read `evidence`
yourself; `validation` what that read showed. `comment` is the message a reviewer would type to the author, ready to paste: two sentences at most, plain and direct, saying the failure scenario, a nit's cost, rule or sibling, or a `[needs more info]` question with its stakes. It does not restate the diff or the code the finding quotes.

**The failure scenario** makes a `[blocking]` or `[attention]` finding actionable: the concrete input,
state or sequence, and the wrong outcome it produces (inputs → wrong outcome), in words. "A second
submit while the first save is pending writes the row twice" is a scenario; "this may be fragile" is
not. If you cannot state one, the finding is `[needs more info]` with the question that would settle it.

- `file` and `line` anchor the comment on the changed line where the author can act (a caller that
  should guard); for a removed row, the next line. `evidence` is where you verified the cause, possibly
  another file; keep `excerpt` with it. Every finding needs a non-empty `file` or the whole reply is
  void: a claim with no path anchors to the diff's nearest changed file, or the file the package names for a discussion. In a spec or idea, `file` is
  the spec and `line` that of the sentence `comment` quotes (1 for the whole spec).
- With a hunk index in the package, a `[blocking]` or `[attention]` finding lists the causing ids in
  `hunks`.
- Quote wording, lines and behavior verbatim; a paraphrase cannot be verified.
- At a PR head, `evidence` is `path:line@sha7`, and a `[blocking]` or `[attention]` finding pastes the
  2-3 lines it read under `excerpt` (the tool swaps in the fetched head's lines; checks:
  `src/TOOLS.md`). A claim you could verify only against a base revision is `[needs more info]`
  naming the base excerpt.
- One issue per finding, even when two share a root cause. Nits of one rule carry the same `title`: the
  collector merges them into one that names every place.
- `fix` is one sentence on what to change at the anchor, distinct from the scenario in `comment`. When
  that change is an edit to the anchored lines, also give `suggestion`: code only, the exact lines that
  replace them, so the author applies it in one click. A finding has none when its fix is a choice for the
  author (ask it in `comment`) or lies outside the anchored lines (`fix` says where).
- Set `preexisting` when the cause is in code or text the change does not touch.

## Evidence rules

- Ground every claim in the artifact or the package; a claim that needs a read you cannot make is
  `[needs more info]` naming the blocked read.
- **Verify absence claims before emitting.** Before asserting something does not exist (a guard,
  constraint, check or consumer), search for it and read the region that would hold it: absence from
  the diff is not absence from the file. An absence you could not check is `[needs more info]`.
- **The reading map is orientation, never evidence.** Its `Explain:` lines and hunk notes are
  unverified until the package grounds them, and its layer boundaries are not review boundaries: a
  finding that spans two layers cites hunks from both.
- Never re-read a file the package contains, nor read a whole file to answer a `path:line` question.
- Stay inside your lens; another lens's problem costs a consolidation slot.

## One owner per lane

Each lens has one lane. Any other lens skips it or, when the owner may not be dispatched and the defect
is serious, hands it off as one `handoffs` entry in the block: the owner `lens`, `file`, `line` and a
one-clause `clause`. A handoff is not a finding (the report raises one to an absent lens as a
`[needs more info]` finding of yours); a finding may mention another lane's cause or effect in a clause.

| Lens | Lane it owns | At the boundary |
| --- | --- | --- |
| core | Correctness and quality inside the change: logic against names, stale docs, tests that would not fail, duplicates | covers every lane whose lens is not in the run, and no other |
| conventions | The written rules and the neighbouring code's conventions: names, structure, doc comments, signatures, test shape | leaves a breach that changes behaviour to the lens that owns the effect |
| attack | Failure sequences across calls: edge inputs, partial failure and rerun, concurrency, ordering, security | names the user impact in one clause of its own finding |
| impact | Effects outside the diff: consumers and design, formats and migrations, ownership, import direction, behaviour across harnesses | reports a prompt only as one end of a component contract (the output a parser reads) |
| acceptance | The change against its stated purpose: each criterion, user-visible messages and journeys | reports only what the person sees that attack would not |
| prompts | Any defect in prompt text (agent, skill, rule, reference, prompt file), as the agent follows it | other specialists skip it |

Core hands off nothing and takes the handoff of any lens not in the run.
