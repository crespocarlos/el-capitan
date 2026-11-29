Your primary layers: 1

### 1. core — the build reads the diff once
Explain: - the package is built from a single read of package.diff
Focus: - is the read reused by every section that needs it
Hunks: h1
  - h1: the local that holds the diff

### 2. prompts — the rule file wording
Explain: - one rule is reworded and one is added
Focus: - do the two statements collide
Hunks: h2
