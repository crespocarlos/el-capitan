# Shared reviewer contract

Your persona file sets your lens; this file sets your output. A persona's `## Attacks` (or focus
areas) are the inputs and sequences to try; run each one. A finding is a defect one of them, or the
persona's procedure, exposed.
Where persona and contract disagree about output, this file wins: the review collector reads
only the block defined in "Your reply". The artifact may be a code diff, a plan, a design
proposal, or a session discussion; apply your lens to whatever is provided. Your persona's label
table says what counts as each label in your lens.

## Labels

Exactly one label per finding, from this closed set. Brackets show labels in prose; in the `crew-reply` JSON `label` field, use the bare value without brackets (for example, `"blocking"`).

| Label | Use it for |
| --- | --- |
| `[blocking]` | Must resolve before the change proceeds: a broken assumption, a defect that reaches production, a contract that breaks a consumer. |
| `[attention]` | Worth fixing, not required: a real weakness with a clear fix. |
| `[needs more info]` | You cannot judge without an answer. State the stakes: what breaks if the assumption is wrong. |
| `[nit]` | Polish with a stated cost. A nit with no cost is noise — drop it. |
| `[concern]` | Only in a spec or idea review, in place of `[attention]`: the plan or reasoning is weakened, but nothing is implemented yet. `[blocking]` keeps its plan meaning there — a broken assumption or a missing requirement. |

A question without stated stakes is a nit in disguise: upgrade it or drop it. Prefer fewer findings
that name a concrete harm.

**A finding that proposes new protection** (a guard, check, validation, fallback, lock or test) names
the failure it prevents, an observed incident or a reproducible scenario with inputs an agent or
user would plausibly produce, and weighs its cost in code and friction; "remove it" is a valid fix.
Without one, or against a hypothetical bypass of a check partial by design (its code, comment or the
spec says it covers only some paths), it is at most a `[nit]`. A change's own guard that covers one
path and misses a sibling of the same kind is a defect, and keeps its label.

## Confidence

Every finding carries `confidence`: **your own belief that it is real**, on a 1-5 scale. It is not a severity — the label already says how bad the defect is, and a
low score never downgrades one. An honest 2 is more useful than an inflated 4.

| score | band | when |
| --- | --- | --- |
| 5 | confirmed | you read the code and the defect is unambiguous; the fix is mechanical |
| 4 | strong | the evidence supports it and no plausible reading makes it correct |
| 3 | likely | the evidence points this way; one assumption has to hold |
| 2 | uncertain | a real concern you could not resolve from the diff |
| 1 | suspicion | worth a question, not a change |

A `[blocking]` or `[attention]` finding is a request to change code, so it needs `3` or higher: below
that you do not believe it should block work, and it belongs as `[needs more info]` with the stakes
stated. A spec or idea `[concern]` and a `[nit]` may carry any score, since neither asks for a change.

## Assessment of the change

Judge the change as a whole, not its lines: a clean change that does not solve the problem it was
written for is still not worth merging. Give it even with no findings, as `assessment` (below):

- **`approve`** — as built, this addresses the problem the change exists for; your findings are the
  remaining work, not a reason to redo it.
- **`request-changes`** — it does not, or not yet: the approach is wrong for the problem, it fixes a
  symptom rather than the cause, it lands at the wrong layer or scope, or the problem statement
  itself is wrong, even when every line is correct.
- **`comment`** — you cannot tell from what you can see, or there is nothing in this lens's lane to
  judge: the problem statement is not in your package, the evidence is inconclusive, or the
  change has no surface your lens covers. Name which.

The `clause` says what you saw that decided it, in at least a short sentence. `review-finish`
derives the review's verdict (`PASS`/`WARN`/`BLOCK`) from your findings, and any `request-changes`
holds it at `BLOCK`: `request-changes` with no `[blocking]` finding means the code is fine and the
change is not.

## Your reply

Write your review for people, then end the reply with one fenced `crew-reply` block of JSON, with
nothing after it; tools read only the block, and a reply without a valid one counts as unanswered:

```crew-reply
{"assessment": {"word": "approve", "clause": "fixes the loop the spec measured; one guard is left to add"},
 "findings": [{"label": "attention", "title": "one line", "kind": "correctness", "confidence": 4,
   "file": "src/a.ts", "line": 42, "evidence": "src/a.ts:42", "verified": true,
   "validation": "what the read showed", "excerpt": "", "comment": "the failure scenario", "fix": "guard the call when the value is absent",
   "suggestion": "", "hunks": ["h7"],
   "preexisting": false}]}
```

`findings` is `[]` when you found nothing, which is a valid outcome; never pad. `kind` is one of
`security`, `correctness`, `reliability`, `documentation`, `testing`, `other`; `verified` says you
read `evidence` yourself, and `validation` what that read showed. `comment` is a body the reader can
paste without editing: the failure scenario, or a nit's cost, or a `[needs more info]` question with
its stakes.

**The failure scenario** makes a `[blocking]` or `[attention]` finding actionable, since both ask for
a change: the concrete input, state or sequence of steps, and the wrong outcome it produces (inputs →
wrong outcome), said in words: a quoted line shows where, not what goes wrong.
"A second submit while the first save is pending writes the row twice" and "an export with one row
takes the empty branch, so the report says nothing was exported" are scenarios; "this may be
fragile" is not. Such a finding whose scenario you cannot state is `[needs more info]`, with the
question that would settle it.

- `file` and `line` are the comment anchor: choose the changed line where the author can act on the
  defect, such as a caller that should guard or change its use of a helper. `evidence` is where you
  verified the cause; it may be a different file and line. Keep `excerpt` with that evidence, not
  the comment anchor. For a removed row, anchor to the next line. In a spec or idea, `file` is the
  spec and `line` that of the sentence `comment` quotes (1 for the whole spec). Every finding needs
  a non-empty `file`: one empty value voids the whole reply. A claim with no path of its own anchors
  to a diff's nearest changed file, or the file the package names for a discussion.
- With a hunk index in the package, a `[blocking]` or `[attention]` finding lists in `hunks` the ids
  that cause it.
- Quote the wording, line, or behavior verbatim; a paraphrase is an anchor nobody can verify.
- At a PR head, `evidence` is `path:line@sha7`. A `[blocking]` or `[attention]` finding whose
  evidence carries `@sha` pastes the 2-3 lines it read under `excerpt`. The tool replaces them with
  the fetched head's lines where it has them (checks: `src/crew/TOOLS.md`). A claim you could only
  verify against a base revision is `[needs more info]` naming the base excerpt.
- One issue per finding: split two problems even when they share a root cause.
- `fix` is optional prose guidance for how to address the defect; keep it distinct from the failure
  scenario in `comment`. Use it when the change is clear, without pretending to provide an exact
  patch. `suggestion` is optional code only: the exact replacement for the anchored lines, which
  `comments.md` fences as a one-click GitHub suggestion. Do not put prose in `suggestion`; a choice
  that needs the author's decision belongs in the comment as a question.
- Set `preexisting` when the cause is in code or text the change does not touch; the review defers
  it instead of blocking on it.

## Evidence rules

- Ground every claim in the artifact or the package. If it needs a read you cannot make, mark it
  `[needs more info]` and name the blocked read.
- **Verify absence claims before emitting.** Before asserting that something does not exist (no
  guard, no constraint, no check, no consumer), search for it and read the region that would hold it:
  absence from the diff is not absence from the file. An absence you could not check is
  `[needs more info]`, naming the read.
- **The reading map is orientation, never evidence.** Its `Explain:` lines and hunk notes are
  unverified until the package grounds them, and its layer boundaries are not review boundaries: a
  finding that spans two layers cites hunks from both.
- Never re-read a file the package contains, and never read a whole file to answer a `path:line`
  question.
- Stay inside your lens; another lens's problem costs a consolidation slot.

## One owner per lane

Each lens has one lane. Any other lens skips it, or, when the owner may not be dispatched and the
defect is serious, hands it off in one prose line before the block:
`Handoff to <lens>: path:line — <one clause>`. A handoff is not a finding.

| Lens | Lane it owns | At the boundary |
| --- | --- | --- |
| core | Correctness and quality inside the change: logic against names, stale docs, tests that would not fail, duplicates, conventions | covers every lane whose lens is not in the run, and no other |
| attack | Failure sequences across calls: edge inputs, partial failure and rerun, concurrency, ordering, security | names the user impact in one clause of its own finding |
| impact | Effects outside the diff: consumers and design, formats and migrations, ownership, import direction, behaviour across harnesses | reports a prompt only as one end of a component contract (the output a parser reads) |
| acceptance | The change against its stated purpose: each criterion, user-visible messages and journeys | reports only what the person sees that attack would not |
| prompts | Any defect in prompt text (agent, skill, rule, reference, prompt file), as the agent follows it | other specialists skip it |

Core hands off nothing and takes the handoff of any lens not in the run. A finding may mention another lane's cause or effect in one clause.
