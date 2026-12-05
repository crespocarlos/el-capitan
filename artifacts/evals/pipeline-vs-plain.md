# el-capitan against a plain agent (#138), 2026-12-05

The full pipeline wrote fewer defects than a plain agent on 5 closed Kibana issues (0 against 3), at 4.2 times the cost.
On the seeded reviewer cases, one general reviewer matched or beat every lens persona on recall at the cost of a
single persona session, but replayed on 6 past real reviews it re-found 56% of the fixed blocking or attention
findings against 70% for the personas, at 39% of their cost. The gap sits in architecture and product-flow. Per-finding text from Kibana
stays out of this repository: everything below is aggregate.

## Pipeline against a plain agent on closed Kibana issues

Both arms ran on Sonnet, headless, from the issue text, in a detached Kibana worktree at each fix's parent commit. The
crew arm was told to run `crew-review` and `crew-address-review` after its fix; every crew arm ran one review.

| Arm | Hidden tests pass | Defects in the diff | Cost (USD) | Output tokens | Wall time (min) |
|---|---|---|---|---|---|
| plain | 1/5 | 3 | 1.24 | 30,513 | 19 |
| crew | 1/5 | 0 | 5.15 | 40,125 | 24 |

- **Hidden tests do not separate the arms.** Both failed the same tests on the same 4 cases. Those tests check the
  upstream fix's own names and output strings, so they measure "wrote what upstream wrote", not "fixed the issue".
- **Defects** were counted by a blind Sonnet judge reading `A.diff` and `B.diff` against the issue and the upstream
  fix, with no key and no test runs; a human count would replace it. The plain arm's 3: a held request released only
  when auto-refresh pauses, a float boundary that picks the wrong unit, and a version compare that throws on a
  version with no patch number.
- **Interventions** are 0 in both arms by construction (headless).
- **Sample:** 5 cases, not the 10 to 15 the issue asks for, to keep spend low. A difference of 3 defects over 5 cases
  is a signal, not a result.

## Reviewer recall on seeded cases

31 in-sample cases plus 15 blind ones written for this gate by an agent that never saw the general reviewer's prompt.
Catch rate per lens. Persona and plain are from the 2026-11-27 baseline (personas 3 runs, plain 1); keyword misses of
every persona and general reply were sent to the eval's judge, which uses the same location rule.

| Lens | Cases | Persona | Plain | General v1 | General v2 |
|---|---|---|---|---|---|
| adversarial | 6 + 3 blind | 0.78 / 1.00 | 1.00 | 0.83 / 1.00 | 0.89 / 1.00 |
| code-quality | 5 + 3 blind | 0.93 / 1.00 | 1.00 | 1.00 / 1.00 | 1.00 / 1.00 |
| architecture | 10 + 3 blind | 0.83 / 1.00 | 0.60 | 0.80 / 1.00 | 0.83 / 1.00 |
| product-flow | 5 + 3 blind | 0.93 / 1.00 | 0.80 | 1.00 / 1.00 | 1.00 / 1.00 |
| prompt-quality | 5 + 3 blind | 0.80 / 1.00 | 1.00 | 1.00 / 1.00 | 1.00 / 1.00 |

- **Plain against personas:** the plain prompt matches or beats the persona on adversarial, code-quality and
  prompt-quality, and loses on architecture and product-flow, the lenses that judge the approach and the user's path.
- **General reviewer** (`evals/reviewer/agents/reviewer-general.md`): one prompt that runs every lens's attacks and
  keeps the design verdict and the `crew-reply` block. v2 adds one rule to v1: weigh "don't build it, or use what
  exists" as an alternative. It costs $0.15 a reply against $0.12 to $0.18 for one persona, and a real review dispatches
  2.7 personas on average (131 reviews), so it would cut the persona stage's cost by about 63%.
- **Gate (`evals/reviewer/gate.py`):** per lens, general recall at least the persona's on in-sample and on blind
  cases, and every case any arm caught kept in at least half of the general reviewer's runs. v2 passes every lens
  rate and loses 2 cases:
  - `status-guard-path-case`: adversarial 3/3, general 1/3. The general reviewer names the path-normalisation hole
    but anchors it on the settings change, not the hook, so neither scorer nor judge credits it. A real loss.
  - `design-mcp-mirror-config-dirs`: architecture 1/3, general 1/3. Parity with the specialist; it trips the
    half-of-runs rule, which is stricter than parity.
- **Blind cases are easy:** every arm caught all 15, so they guard against a regression but do not separate arms.

## Replay on past real reviews

The seeded cases are small and hand the reviewer everything, so `evals/reviewer/replay.py` replays reviewers on the
packages saved by 17 past reviews (16 Kibana, 1 el-capitan) and a Sonnet judge rules, for each finding the author
fixed, whether the replay raised it. No head commit is recorded, so both arms read the package alone.

All 17 reviews, general reviewer only: 47 of 85 fixed blocking or attention findings (55%), 7 of 38 nits.

The same 6 reviews (4 spec reviews heavy on product-flow, 2 code reviews), both arms:

| Lens that raised the fixed finding | Personas replayed | General reviewer |
|---|---|---|
| adversarial | 16/21 (76%) | 15/21 (71%) |
| architecture | 11/14 (79%) | 8/14 (57%) |
| product-flow | 6/12 (50%) | 4/12 (33%) |
| code-quality | 2/3 | 1/3 |
| all blocking/attention | 35/50 (70%) | 28/50 (56%) |
| nits | 10/19 | 4/19 |
| findings written | 108 | 50 |
| cost | $5.70 | $2.21 |

- The personas themselves re-find 70% of their own fixed findings, so that is the ceiling here, not 100%.
- The general reviewer reaches 80% of the personas' recall at 39% of the cost. It holds up on adversarial findings and
  loses most on architecture and product-flow, the opposite of the seeded cases, where adversarial was its one loss.
- 6 reviews and one run each: a gap of 7 findings is a signal, not a precise rate.

## Turn caps

Uncapped persona runs on the seeded cases used 3 to 6 turns (2 to 5 tool calls at p95), because each case hands the
reviewer its whole package. Real reviews (1,000 persona sessions in local transcripts) used a median of 7 to 10 tool
calls and a p95 of 10 to 15, at or above today's budgets of 8 to 12. Caps set from the seeded cases would starve real
reviews, so the caps stay as they are.

## Precision of recorded findings

A random 50 of the 182 decided findings (seed 138) are drawn into a sheet for hand labelling; the labels are not in
yet, so precision is not reported. `evals/pipeline/findings_sample.py score <sheet>` prints it beside the fixed rate.

## Candidates to cut, for the owner to decide

- **The default code pair (code-quality and adversarial):** one general reviewer in their place keeps adversarial
  recall on real reviews and halves the persona cost of an ordinary code review. Architecture and product-flow keep
  their triggers: the replay shows they find what the general reviewer misses.
- **The crew loop on small fixes:** on these 5 issues it bought 3 fewer defects for $3.91 more. Worth keeping where a
  defect costs more than that; a size gate would skip it on trivial changes.

## Cost of this evaluation

About $34 in eval sessions: plain reviewer arm $2.58, uncapped personas $4.68, Kibana arms $6.39, general reviewer
v1 $9.02 and v2 $8.10 (with reruns), blind personas $2.13, judge $1.49. Writing the blind cases and judging the Kibana
diffs ran as agents in the working session and are not in that sum. The replay added $13.32: general reviewer on 17
reviews $7.62, personas on 6 reviews $5.70.
