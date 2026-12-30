---
name: typescript
description: "Use when writing, refactoring or reviewing TypeScript or React code (.ts or .tsx files): the owner's typing, module layout and component style preferences."
skill_paths: '\.tsx?$'
---

# TypeScript and React

Apply when writing or editing TypeScript or React code. The repo's lint config, Prettier, and style
guide win over this file; don't restate rules that lint already enforces.

## File organization

- Order module contents: imports, then types and interfaces, then constants, then private helpers,
  then exported code. Declare a type or constant before the first code that uses it.
- Use `import type` and `export type` for type-only symbols.
- Replace magic numbers, strings, and regexes with named `UPPER_CASE` constants at module top. Mark a
  fixed lookup `as const`.
- Put the unit in the name of a number whose type does not carry it (`timeoutMs`, `splitMinutes`).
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
- Take one options object for three or more parameters, or when a call site cannot show what a boolean or
  one of several same-typed arguments means. Exempt: single-argument setters, callbacks, and signatures
  a framework fixes.
- Put braces on every `if`, `else` and loop, one-line guards included, also where the code around the
  line leaves them out.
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

## Tests

- Use the lowest layer that proves the behavior: Jest for logic, React Testing Library for
  components (query by role or label, not test IDs or class names), Playwright only for cross-system
  user flows.
