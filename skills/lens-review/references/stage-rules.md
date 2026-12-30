# Review stage rules: e2e and skipped personas

`lens-review` links here for e2e and the skipped personas. Its METRICs are `review_finish`'s:
the orchestrator logs none.

## e2e for a frontend diff

When the diff touches frontend files, the repository's `AGENTS.md` has an `e2e:` line naming the
script (`e2e: npm run e2e`), and `e2e` appears among your available skills (an add-on installs
it), invoke it with that script after `select` and before Step 5 (build context) and pass its
artifacts path to the acceptance persona's package as evidence. The persona cites the artifacts;
it does not run the browser. Opt-in is the declared line: never guess a script from CI job names.
With no `e2e:` line or no frontend file in the diff, skip this; when `e2e` is not among your
available skills, skip it too and say so in the skip line. The skip, or the artifacts path when no
acceptance persona ran, is one line after the report, beside the `comments` line, never inside
`### Reviewers`. A spec's "one golden-path e2e from the first group" line is what makes the
script exist.

## Skipped personas in the report

`review_dispatch` skips a persona that cannot apply, records it with the reason, and answers it
with a per-persona size report; `review_finish` names every lens not run, and why, in `details.md`,
and a recommended one also under the report's `### Reviewers`. Only acceptance is ever sliced (callers and callees travel with a
changed symbol), and only conventions is split between several reviewers of a large diff, every file going to
one of them; the size report says what each received.
