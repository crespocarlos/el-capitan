---
name: typescript
description: "Use before writing or editing a .ts or .tsx file: TypeScript and React code organization, typing, and style preferences."
---

# TypeScript and React

Apply when writing or editing TypeScript or React code. The repo's lint config, Prettier, and style
guide win over this file; don't restate rules that lint already enforces.

## File organization

- Order module contents: imports, then types and interfaces, then constants, then private helpers,
  then exported code. Declare a type or constant before the first code that uses it.
- Use `import type` and `export type` for type-only symbols.
- Replace magic numbers, strings, and regexes with named `UPPER_CASE` constants at module top.
- Keep a type or constant local to its file until a second file needs it; then move it to the
  package's shared `types.ts` or `constants.ts`. Sharing a type or constant this way is not an
  abstraction.
- Import from a package's public entry point, not its internal paths. Don't add `export *` to plugin
  `index.ts` files or barrel files that defeat tree-shaking.

## Typing

- Avoid `any`; use `unknown` only at true boundaries and narrow it immediately.
- Use explicit types for public APIs; rely on inference for straightforward internal code.
- When a runtime schema exists (zod, io-ts, a framework's config schema), derive the type from it
  (`TypeOf<typeof schema>`, `z.infer`) instead of declaring a parallel interface.
- Model variants as discriminated unions, and make `switch` statements exhaustive with a `never`
  check in the default branch.
- Prefer `satisfies`, type guards, or narrowing over `as` assertions.
- Don't silence type or lint errors with `@ts-ignore`, `@ts-expect-error`, `eslint-disable`, `as
  any`, or non-null assertions; fix the cause.

## Functions and control flow

- Keep functions focused; extract helpers when length hurts clarity, testing, or reuse.
- Prefer an options object when several parameters form a cohesive group or positional arguments
  become unclear.
- Use early returns instead of nested conditionals. Use at most one ternary per expression and never
  chain them.
- Prefer immutable updates and `const`; don't mutate function arguments.

## React

- Start independent async work together (`Promise.all`) instead of awaiting it sequentially.
- Lazy-load heavy components and rarely used code paths (`React.lazy`, dynamic `import()`).
- Name handler props `on<Subject><Change>` (for example, `onFilterChange`).
- Don't memoize by default; add `useMemo`, `useCallback`, or `React.memo` when the re-render or
  computation cost is measured or evident (for example, large lists or expensive derivations).
- Translate user-facing strings with the project's i18n library, using stable, namespaced IDs and
  placeholders instead of concatenating translated fragments.
- Keep UI accessible: prefer the component library's built-in semantics, label every form control,
  give icon-only buttons an `aria-label`, and don't convey state through color alone.

## Kibana (opt-in: Kibana and EUI code)

- Shared types and constants used by both server and browser live under the plugin's `common/`.
- Derive types from `@kbn/config-schema` schemas (`TypeOf<typeof schema>`).
- Prefer Emotion (CSS-in-JS) and EUI theme tokens over new SCSS, and EUI components' semantics.
- Translate user-facing strings with `@kbn/i18n` (`i18n.translate` or `FormattedMessage`).

## Tests

- Use the lowest layer that proves the behavior: Jest for logic, React Testing Library for
  components (query by role or label, not test IDs or class names), Playwright only for cross-system
  user flows.
