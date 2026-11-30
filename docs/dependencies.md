# Dependencies

Every dependency is pinned in `pyproject.toml` and `uv.lock`, replaces code el-capitan would otherwise
maintain or does the job measurably better, and never loads on a hook or hot command path unless its row names
the exception and its measured cost. One line each.

| Dependency | Group | Why |
|---|---|---|
| PyYAML | runtime | Replaces the hand-written workflow reader (`lib/workflow_yaml.py`) and the frontmatter regexes; loaded only by crew-lint, crew-doctor and crew-verify |
| shfmt-py | runtime | Bundles shfmt v3.14.1, the guards' bash parser, into `~/.agent/venv`; replaces the 290-line awk parser in `hooks/lib/hook.sh` and its separate binary install. A binary, never imported |
| Jinja2 3.1.6 (with MarkupSafe) | runtime | Renders the `prompts/*.md` templates (`lib.markdown.fill`) in place of hand-rolled `$` substitution and its `$$` escaping rule, with undefined fields failing (`StrictUndefined`); imported only when a prepare, dispatch or spec tool fills a template |
| markdown-it-py 4.3.0 (with mdurl) | runtime | The CommonMark block parser behind `lib/markdown.py` (`sections`, `fences`, `headings`), replacing five hand-written fence and heading scanners that disagreed on list-nested fences and fenced headings; loads on the first parse (about 30 ms), never at hook start-up (`test_the_hook_path_loads_no_mcp_stack`); measured over 105 task specs, `ls_data.load_rows` costs +45 ms and the TUI's phases +95 ms. No hook run but `capture` imports it (`test_a_hook_run_parses_no_markdown_but_the_reply_capture`): `TaskState.issue` parses on first use and `unresolved` only with the marker present. Each hook command on a fenced SPEC.md, median of 21, before → after: `crew-task.py reconcile --apply` 112 → 101 ms, `usage stop` 52 → 53 ms, `record-pr` 73 → 80 ms (neither parsed before). The exception is `crew-review-findings.py capture` (132 → 125 ms): it validates the reply's `crew-reply` block while the run can still be asked for it, so it loads the parser |
| python-frontmatter 1.3.0 | runtime | The YAML handler behind `lib/markdown.py`'s `frontmatter` and `frontmatter_block`, the one frontmatter owner: a SPEC.md's typed `SpecMeta` (`core/task/spec_meta.py`) and `migrate-specs` read and write through it, in place of the heading-field regexes, on the PyYAML already pinned; imported inside those functions only, never at hook start-up (`test_the_hook_path_loads_no_mcp_stack`) and never to read or write `status:`, which the py39 guard and the gates do by line with the stdlib reader in `task_status.py` |
| mcp 2.3.0 (with pydantic) | runtime | The official MCP SDK's `MCPServer` (FastMCP, renamed in 2.x): the protocol loop and each tool's schema from the verb's typed signature, for `crew-mcp.py`'s two servers; imported by that command only (`test_the_hook_path_loads_no_mcp_stack`) |
| Textual | `tui` | The dashboard's terminal UI; never installed into `~/.agent/venv` |
| pytest-textual-snapshot | `tui` | SVG snapshots of each dashboard tab at 80×24 and 160×48, in place of hand-written screen assertions |
| pytest, pytest-xdist, pytest-timeout | `dev` | The test runner, parallel workers and the per-test timeout |
| basedpyright | `dev` | Pyright with a baseline file, so type errors only shrink |

**Measured and not adopted.**
- **githubkit 0.13.3** (with pydantic 2.14), for the GitHub reads (`review_pr_reads.py`, the PR
  lookups in `task_prs.py`, the PR-head GraphQL fetch in `review_head.py`): 44 MB installed, 92 ms to import. The `gh`
  JSON plumbing it would replace is about 140 lines, and an equivalent client with its `gh auth token` setup is about
  100, so code would shrink by about 40 lines; but every GitHub test stubs `gh` on PATH (`test_pr_reads.py`,
  `test_prepare.py`, `test_ship.py`, `test_landed.py`, the TUI facts), so the tests would grow an HTTP mock layer, and
  the resolver's mutations stay literal `gh` either way. Not adopted; revisit when the MCP path (Phase 5b) loads
  pydantic anyway.
- **cyclopts 5.5.3 and Typer 0.29.3**, for `crew-tool.py`'s command line built from the verb signatures. Import time,
  median of five: argparse 4.5 ms, cyclopts 28.4 ms (with attrs, docstring-parser, rich, rich-rst), Typer 22.7 ms
  (with pydantic, rich, shellingham); 19 MB installed for both. `repo-facts --field branch` costs 51.3 ms (median of
  21) with the stdlib adapter in a clean checkout, so either library would put it at about 70-75 ms, past the 70 ms
  `bench_tools.py` budget. The stdlib adapter is 37 lines (`parameters`, `add_arguments`); neither library removes the
  envelope, `--field` or the one-line usage error, so the saving is under 30 lines. Not adopted: the adapter reads
  the same typed signatures and docstrings an MCP server registers (Phase 5b).
- **gitleaks-py**: an unvetted third-party wrapper; gitleaks stays the pinned, checksum-verified release binary
  (`scripts/install-bin.sh`).
