---
name: kibana
description: "Use when writing, refactoring or reviewing TypeScript or React code in a Kibana repository, beside the typescript skill: Kibana plugin, server and EUI conventions. Also when writing, changing or reviewing an ES|QL or Elasticsearch Query DSL query in any file."
skill_paths: '\.tsx?$'
---

# Kibana and EUI (opt-in: Kibana and EUI code)

## Kibana code

Apply on top of the `typescript` skill when the file lives in a Kibana checkout. The repo's lint
config and style guide win over this file.

- Shared types and constants used by both server and browser live under the plugin's `common/`.
- Derive types from `@kbn/config-schema` schemas (`TypeOf<typeof schema>`).
- Keep a schema's or document's snake_case at its edge: variables and parameters are camelCase, mapped
  where the object is built (`{ history_days: historyDays }`).
- Prefer Emotion (CSS-in-JS) and EUI theme tokens over new SCSS, and EUI components' semantics.
- Translate user-facing strings with `@kbn/i18n` (`i18n.translate` or `FormattedMessage`).

## Elasticsearch queries (opt-in: ES|QL and Query DSL)

Applies to an ES|QL or Query DSL query in any file of any repository. A query is a product claim, so
the `lookups` skill's "Product and API facts" decides what to look up and how to mark a lookup
that cannot be made. Among the docs servers that skill allows you, prefer `elastic-docs`. When no
allowed server covers Elasticsearch, treat it as unreachable. Syntax and availability differ by
version, and a wrong query often returns plausible rows rather than an error.
