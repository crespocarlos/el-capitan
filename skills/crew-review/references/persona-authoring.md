# Adding a reviewer persona

Three changes, one of them in code (step 2), then a measurement. Miss a change and the persona is
dispatched with no package, or never dispatched at all.

1. **Persona file** — `agents/reviewer-<name>.md` with YAML frontmatter (`name`,
   `description`, `tools: Read, Grep, Glob  # {{mcp_servers}}`, `readonly: true`, `maxTurns: 12`,
   `tool_budget: 10`) and a persona prompt: identity, the line "Stop calling tools at 10 and write the
   review", scope boundaries, an `## Attacks` list (the inputs and sequences to try against the
   artifact, each with the reason it finds defects; `reviewer-contract.md` says how they are run), the
   lens's label table, and its `Assessment:` question (the appended `reviewer-contract.md` owns the
   output shape). The file stays at most 6 KB, so the attacks are not buried; an attack states the
   general behaviour it hunts, never one past defect's shape or wording.
   `test_reviewer_eval.py` holds every `reviewer-*` file to the size, and each to
   the section except these exemptions: `reviewer-adversarial`, deliberately kept in its focus-area
   shape as the reference the others were rewritten from, and the workers that are not review lenses
   (`reviewer-explorer`, `reviewer-layers`, `reviewer-probe`). `persona-turn-budget` fails a
   `reviewer-*` file without `tool_budget`, and holds `maxTurns` at `tool_budget + 2` or more. Copy the
   frontmatter from an existing persona rather than inventing tool ids; install fills the placeholder
   with the configured docs and code-search servers, and `agents-inherit-tools` fails any other line.
   Never require a specific tool by name in the prompt body: the harnesses' tool surfaces differ, so
   a named tool may not exist on the other side.
   Reviewers are analysis-only; leaving out `readonly: true` fails `crew-lint` with `missing-readonly`,
   and setting it false requires giving the name a class in `AGENT_CLASSES` in `lint_prompts.py`,
   where the exemption and its reason are reviewable. That table is not limited to the agents that
   edit the tree: `reviewer-probe` is in it because it writes one throwaway artifact, runs it, and
   deletes it, and a read-only worker could not run the probe at all — deletion, not `readonly`, is
   what keeps that write honest.
2. **Registry** — add the lens to `src/crew/core/review/personas.json`: its primary `layers`,
   its `guidance` topics and cap, and `select` (a `paths` regex, or a reason under `code` or `plan`).
   The keys are documented in `review_personas.py`. Selection, packages, guidance ranking and slicing
   all read this file, so `crew-review` Step 4's prose alone dispatches nothing. `explorer` is not a
   lens and stays manually dispatched.
3. **Context tier** — assign the persona to a tier in [context tiers](context-tiers.md).
4. **Measure** — `crew_review_metrics(since=<the change's date>)` reports each lens's accepted rate
   (fixed over fixed plus rejected) across recorded reviews. Read it before and after a new lens or a
   rewritten persona prompt, and claim an improvement only once both rates are `measured`.

Example: an SRE team could add `reviewer-observability.md`, selected on monitoring and alerting paths,
checking query quality, false-positive risk, and alert actionability.

## Adding a layer-map field

A different change from a persona: it needs the kind vocabulary in `reviewer-layers.md`, the
Primary-kinds table in `context-tiers.md`, and `check_layers` in `review_layers.py`, then
`coverage` to confirm the map still validates.

## Frontmatter keys per harness

Which harness reads which key, `model:`, and backgrounding: `src/crew/AGENTS.md` → Authoring
agent and skill files.
