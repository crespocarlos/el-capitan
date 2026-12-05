---
name: kibana
description: "Use when writing, refactoring or reviewing TypeScript or React code in a Kibana repository, beside the typescript skill: Kibana plugin, server and EUI conventions."
skill_paths: '\.tsx?$'
---

# Kibana and EUI (opt-in: Kibana and EUI code)

Apply on top of the `typescript` skill when the file lives in a Kibana checkout. The repo's lint
config and style guide win over this file.

- Shared types and constants used by both server and browser live under the plugin's `common/`.
- Derive types from `@kbn/config-schema` schemas (`TypeOf<typeof schema>`).
- Prefer Emotion (CSS-in-JS) and EUI theme tokens over new SCSS, and EUI components' semantics.
- Translate user-facing strings with `@kbn/i18n` (`i18n.translate` or `FormattedMessage`).
