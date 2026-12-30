---
name: testing
description: "Use when adding, fixing, planning or pruning tests, or when a bug fix or behavior change needs a regression test: what to test and at which layer, contract-to-test mapping, acceptance probes, and reporting the evidence."
---

# Tests earn their place

Every test runs on every CI run and costs time and review attention. Write the smallest set that
protects the behavior of the change. When the right number is zero (a constant, config, rename,
wiring, docs, or a change existing tests cover), add none and say so in one line with the reason.
Prompt changes are checked with `elcap lint` and the prompts review instead.

## Write a test when it covers behavior

- An observable outcome through the public interface: what a caller gets, what is stored or sent.
- A boundary that can realistically break: empty input, the exact threshold, retry after a partial
  failure, a missing dependency.
- A bug that happened: one regression test that fails without the fix, written first.
- A contract other code relies on, including which error surfaces.

## Do not write

- Assertions against a copy: a constant, default or config compared to the same literal.
- Tests that mirror the implementation: expected values computed by the same formula, call order,
  private helpers, a mock asserted with exactly the arguments the code passes, a query clause asserted
  on a mocked client. When only the real engine decides the result, that is an integration test.
- Shape or type checks the compiler enforces, existence checks, "renders without crashing".
- Glue: pass-through code, wiring, re-exports, framework or library behavior.
- Large snapshots, pinned prose, or a restated lint rule.
- A second case through the same branch. Genuinely different inputs go in one table.

## Level and size

- Use the cheapest level that can fail for the right reason: unit, then integration, then
  end-to-end. No sleeps, network or real clocks where a fake works. Justify a slow test in the report.
- One test per behavior; extend an existing test or file before adding one. No coverage targets.
- For non-trivial behavior changes, map each acceptance criterion or changed contract to its test in
  normal CI, state any gap, and include the mapping in a plan presented for approval.
- An end-to-end flow needing independent evidence gets a probe through a public interface, kept in
  task artifacts and out of the diff.

## Check each test before keeping it

1. Which real bug would it catch? If you cannot name one, drop it.
2. Would it still pass with the implementation deleted? Then drop it.
3. Would a harmless refactor break it? Rewrite it to test behavior, or drop it.

## Existing tests and evidence

- Never delete, skip or weaken a test to make a change pass or to make room; fix the cause or report
  the failure. Remove your own tests that fail the checks above, and tests your change makes
  redundant. A requested suite cleanup applies the checks to every test it covers.
- Run the narrowest tests that cover the change. Report tests added and removed, probes, and gaps.
  With no test runner, say so and describe the manual check.
