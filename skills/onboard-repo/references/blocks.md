# The blocks el-capitan reads

All four live in the repository's root `AGENTS.md`. A setting line starts at column 0, outside a
code fence, or it is not read.

## `mcp:`

```
mcp: docs=<server>,<server> code_search=<server>
```

One line. It sets every role: a role left out has no server. A server the home role map does not
list is dropped. A line with an unknown role or a bad name is reported as invalid and the home map
applies. Without the line, the home map applies unchanged, so add it only to narrow.

## `full_review:`

```
full_review: ^hooks/ ^src/auth/ migrations?/
```

Space-separated regexes, each matched against a changed path relative to the root. A change that
matches one, or a change to `AGENTS.md`, makes the review full instead of light. An invalid regex
makes every code review full, so test each pattern against a real path.

## `## Bootstrap`

A heading with the word Bootstrap. The text under it is what an agent runs in a fresh worktree:

```
## Bootstrap

`npm ci`, then `npm run build:deps`.
```

or `None: skip the bootstrap step in any worktree.`

## `## Tests`

A heading with Test in it, listing the commands that verify a change, each as the repository runs
it, with the scope it covers:

```
## Tests

- `npm test`: unit suites, also run in CI.
- `npm run lint` and `npm run typecheck`.
```

Dispatched agents rank sections whose heading names tests, bootstrap, lint, CI or checks first, so
name every check CI runs.
