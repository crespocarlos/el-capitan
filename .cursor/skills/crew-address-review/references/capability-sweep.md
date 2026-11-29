# Capability sweep

Step 4, code mode: when an approved fix changes what a step, mode, or skill is allowed to do, sweep
the file it lives in. On the [task route](task-route.md) the builder never loads this file, so the
fix's task line carries the sweep itself.

A capability change falsifies every sentence describing the old limit, and a reader meets them before
the corrected step. Search that file for the *specific* constraint the edit replaced — the phrase
stating the old limit plus its close paraphrases — and report each survivor with its line. A fixed
keyword list is too blunt: `only` and `never` sit on dozens of unrelated lines in any rule file.
