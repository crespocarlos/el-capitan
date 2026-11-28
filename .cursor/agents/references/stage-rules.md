# Review stage rules: e2e and skipped personas

`crew-reviewer` links here for e2e and the skipped personas. Its METRICs are `crew_review_finish`'s:
the orchestrator logs none.

## e2e for a frontend diff

When the diff touches frontend files and the repository's `AGENTS.md` has an `e2e:` line naming the
script (`e2e: npm run e2e`), invoke the existing `crew-e2e` skill with that script after `select`
and before Step 5 (build context) and pass its artifacts path to the product-flow persona's package
as evidence. The persona cites the artifacts; it does not run the browser. With
no product-flow persona in the run, put the artifacts path in the report's `### Reviewers` section
instead. Opt-in is the declared line: never guess a
script from CI job names. With no `e2e:` line, or no frontend file in the diff, skip this
and say so in the report's `### Reviewers` section. A spec's "one golden-path e2e from the first group"
line (spec template) is what makes the script exist.

## Skipped personas in the report

`crew-tool.py review-dispatch` skips a persona that cannot apply and records it in the review
directory's `manifest.json` under `personas.skipped` (with the reason), and answers a per-persona size
report. Name every skipped persona and its reason under `### Reviewers` in the report: a review that
ran three lenses says why it did not run four. With `"slice": true` in `assemble.json` only
product-flow and code-quality are sliced (callers and callees travel with a changed symbol); the
manifest's `personas.sliced` lists what each received.
