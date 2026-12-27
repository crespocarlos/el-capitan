# Packages: what you decide

Steps 3 and 5 of `lens-review`. `review_prepare` gathers the evidence and `review_dispatch` builds, orders
and checks one package per lens: contract, hunk reference, memory, the diff, spec, reading map,
guidance, prior round, changed prompt files. You write three inputs: the questions, the spine line, and in a
PR review the `excerpts` ([PR review mode](pr-mode.md)). Never compose or edit a package by hand: a
rule reaches a lens only through its package, and the checks cannot tell that a hand-made one lacks one.

An earlier round of the same task is in every package as already reported, so do not ask about its
findings again. "No prior round" in the summary is not a gap.

## Questions for each lens

Write 2 to 5 questions for each lens you dispatch, from the diff and the spec's risks; dispatch refuses any
other count. Each names a concrete input, path or claim and asks what happens, in that lens's terms:

- **attack**: an input or sequence that breaks the change;
- **impact**: the approach against its alternatives, and a consumer;
- **acceptance**: the user's next step;
- **prompts**: a rule that collides or fires too late;
- **core**: a test a wrong implementation would pass.

Name the input or state under which the change misbehaves. Never ask what a linter, formatter or type
check already enforces.

In a PR review, a question that depends on a file not in prepare's `head_files` states the needed fact
itself, because `excerpts` take only those files. State the one relevant line or value; if it does not fit
in a sentence, drop the question.

## Spine files

A diff over 30 changed files or 1,500 changed lines is spine-sized: prepare returns `spine` true and
writes no size gate, and dispatch refuses the run without your line:

```
Size gate: spine strategy — N spine files, M consumers, K files as hunks only
```

The **spine** is every changed file that exports a symbol the change adds or edits, or is an entry point
(route handler, CLI command, hook, agent or skill protocol, config that changes runtime behavior). Its
**consumers** are the files that import a spine file or invoke it by name. The rest are read as hunks only.

The line tells each lens where to spend its reads; the package still holds the whole diff. Point the
questions, and in a PR review the `excerpts`, at the spine. For a smaller diff prepare writes the gate, and
dispatch refuses one from you.
