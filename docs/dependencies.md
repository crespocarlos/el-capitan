# Dependencies

Every dependency is pinned in `pyproject.toml` and `uv.lock`, replaces code el-capitan would otherwise
maintain or does the job measurably better, and never loads on a hook or hot command path unless its row names
the exception and its measured cost. One line each.

| Dependency | Group | Why |
|---|---|---|
| PyYAML | runtime | Replaces the hand-written workflow reader (`lib/workflow_yaml.py`) and the frontmatter regexes; loaded only by crew-lint, crew-doctor and crew-verify |
| shfmt-py | runtime | Bundles shfmt v3.14.1, the guards' bash parser, into `~/.agent/venv`; replaces the 290-line awk parser in `hooks/lib/hook.sh` and its separate binary install. A binary, never imported |
| Jinja2 3.1.6 (with MarkupSafe) | runtime | Renders the `prompts/*.md` templates (`lib.markdown.fill`) in place of hand-rolled `$` substitution and its `$$` escaping rule, with undefined fields failing (`StrictUndefined`); imported only when a prepare, dispatch or spec tool fills a template |
| markdown-it-py 4.3.0 (with mdurl) | runtime | The CommonMark block parser behind `lib/markdown.py` (`sections`, `fences`, `headings`), one parser in place of several hand-written fence and heading scanners; loads on the first parse (about 30 ms), never at hook start-up (`test_the_hook_path_loads_no_mcp_stack`). The one hook that imports it is the reply capture (`test_a_hook_run_parses_no_markdown_but_the_reply_capture`), which validates the reply's `crew-reply` block while the run can still be asked for it |
| python-frontmatter 1.3.0 | runtime | The YAML handler behind `lib/markdown.py`'s `frontmatter`, the one frontmatter owner: a SPEC.md's typed `SpecMeta` (`core/task/spec_meta.py`) reads through it, on the PyYAML already pinned; imported inside that function only, never at hook start-up (`test_the_hook_path_loads_no_mcp_stack`) and never to read or write `status:`, which the py39 guard and the gates do by line with the stdlib reader in `task_status.py` |
| mcp 2.3.0 (with pydantic) | runtime | The official MCP SDK's `MCPServer` (FastMCP, renamed in 2.x): the protocol loop and each tool's schema from the verb's typed signature, for `crew-mcp.py`'s two servers; imported by that command only (`test_the_hook_path_loads_no_mcp_stack`) |
| Textual | `tui` | The dashboard's terminal UI; never installed into `~/.agent/venv` |
| pytest-textual-snapshot | `tui` | SVG snapshots of each dashboard tab at 80×24 and 160×48, in place of hand-written screen assertions |
| pytest, pytest-xdist, pytest-timeout | `dev` | The test runner, parallel workers and the per-test timeout |
| basedpyright | `dev` | Pyright with a baseline file, so type errors only shrink |

**Measured and not adopted.**
- **githubkit 0.13.3** (with pydantic 2.14), for the GitHub reads: 44 MB installed and 92 ms to import, to save about
  40 lines, while every GitHub test stubs `gh` on PATH and would need an HTTP mock layer instead.
- **cyclopts 5.5.3 and Typer 0.29.3**, for `crew-tool.py`'s command line: each adds 18-24 ms of import time, which
  puts `repo-facts` at about 70-75 ms, at or past the 70 ms `bench_tools.py` budget, to save under 30 lines.
- **gitleaks-py**: an unvetted third-party wrapper; gitleaks stays the pinned, checksum-verified release binary
  (`scripts/install-bin.sh`).
