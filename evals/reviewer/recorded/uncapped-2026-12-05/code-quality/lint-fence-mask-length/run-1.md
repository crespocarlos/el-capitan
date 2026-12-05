Read beyond the package: none. The working tree holds only `lint_style.py`, so I couldn't read `lint_files.py` or any test file.

**Review of `lint_style.py`**

The approach is sound: hide frontmatter, fenced code and inline code by replacing them with spaces of the same length, then scan the prose. Keeping the length means line numbers stay correct. The problem is the regex that hides fenced code. It doesn't pair fences the way Markdown does.

**[blocking] The fence mask closes a block at the wrong line** (`lint_style.py:36`)

The pattern is `^(\s*)(```|~~~).*?^\s*\2[^\n]*$`. It has two mismatches with how Markdown pairs fences:

- `\2` only ever captures three characters. A block opened with ```` ```` ```` (four backticks) can therefore be closed by any later ```` ``` ```` line. Markdown requires the closing fence to be at least as long as the opening one.
- `[^\n]*` lets the closing line carry an info string. A line like ```` ```bash ````, which can only open a block, gets accepted as a closer.

Four-backtick blocks are exactly how a skill or reference shows a nested code example. Take this input:

````text
````markdown
```bash
DO NOT run this twice
```
````
````

The mask stops at the ```` ```bash ```` line. It then treats the inner closing ```` ``` ```` as a new opening fence and the outer ```` ```` ```` as its closer. The result is that `DO NOT run this twice`, which is code, is left visible and gets flagged `no-shouting`. That fails lint on a valid file.

The mistake also carries forward. Once pairing is off by one, later blocks are mismatched too. Prose between fences gets hidden, so real shouting passes unreported, and code gets scanned, so commands get flagged. The code-is-exempt promise in the module docstring doesn't hold.

The fix is to capture the full fence run and require a matching close:

```python
re.sub(r"^[ \t]*(`{3,}|~{3,}).*?^[ \t]*\1[`~]*[ \t]*$", ...)
```

The closing pattern should allow a longer run of the same character but no info string. Using `[ \t]` instead of `\s` also stops the pattern from swallowing blank lines. As written, `(\s*)` is captured and never used.

**[attention] The new rule and its masking have no tests** (`lint_style.py:39`)

The diff adds a lint rule, a three-part mask and a regex with exceptions (`NOT(?! VERIFIED)`, the case-insensitive phrases), but no test cases. As far as the package shows, nothing would catch:

- the fence mismatch above;
- inline code that isn't masked;
- an off-by-one `line_no` after masking;
- removing the `NOT VERIFIED` exception.

One table-driven test is enough. Each case is a small prompt text plus the expected `(line, match)` findings. Include at least these cases:

- shouting in prose is flagged;
- the same word in inline code, a ```` ``` ```` block, a `~~~` block, a four-backtick block containing a nested fence, and frontmatter is not flagged;
- `NOT VERIFIED` is not flagged.

I couldn't see whether a test file outside the package already covers this. If one does, extend it rather than adding a new file.

**[nit] The `inline` flag on `mask` is never used with `False`** (`lint_style.py:33`)

The only caller is `lint_style`, which calls `mask(text)`, so the `inline=False` path can't be reached from this diff. A boolean that switches behaviour costs readers effort to understand. Remove it until a second caller needs it.

**Overall:** the design fits the goal, but the fence mask has to follow Markdown's pairing rules before the rule can be trusted on real prompt files.

```crew-reply
{"assessment": {"word": "approve", "clause": "masking prose before matching is the right approach for the goal; the fence regex must pair fences by length and reject info-string closers before the rule is reliable"},
 "findings": [
  {"label": "blocking", "title": "Fence mask closes a 4-backtick block at any later ``` line, including an info-string opener", "kind": "correctness", "confidence": 4,
   "file": ".agent/tools/maintenance/lint_style.py", "line": 36, "evidence": ".agent/tools/maintenance/lint_style.py:36", "verified": true,
   "validation": "\\2 captures only the 3-char alternation ``` or ~~~, and the closer allows [^\\n]* after it, so length and info string are not checked",
   "excerpt": "text = re.sub(r\"^(\\s*)(```|~~~).*?^\\s*\\2[^\\n]*$\", blank, text, flags=re.S | re.M)",
   "comment": "Markdown closes a fence only with a run of the same character at least as long as the opener and no info string. Here, a ````markdown block that contains ```bash … ``` closes at the ```bash line. The inner ``` then opens a new 'block' that runs to the outer ````. So the nested code line (e.g. `DO NOT run this twice`) is left unmasked and flagged no-shouting, failing lint on a valid file. Every later fence pair is shifted too: prose between blocks gets masked, so real shouting passes unreported, and code gets scanned.",
   "fix": "Capture the full fence run and require a closer made of the same character, at least as long, with no info string. Use [ \\t] instead of \\s so blank lines are not consumed, and drop the unused group 1.",
   "suggestion": "    text = re.sub(r\"^[ \\t]*(`{3,}|~{3,}).*?^[ \\t]*\\1[`~]*[ \\t]*$\", blank, text, flags=re.S | re.M)",
   "hunks": [], "preexisting": false},
  {"label": "attention", "title": "New lint rule and masking ship without tests", "kind": "testing", "confidence": 3,
   "file": ".agent/tools/maintenance/lint_style.py", "line": 39, "evidence": ".agent/tools/maintenance/lint_style.py:39", "verified": true,
   "validation": "the diff adds only lint_style.py; the working tree has no test file",
   "excerpt": "def lint_style(root: Path) -> Findings:",
   "comment": "Nothing shown here would notice the fence-length mismatch, inline code left unmasked, wrong line numbers after masking, or the loss of the NOT(?! VERIFIED) exception. Each of these would either fail lint on valid prompt files or let shouting through, with nothing in CI to catch it.",
   "fix": "Add one parametrised table: prose shouting is flagged; the same word in inline code, ``` and ~~~ fences, a 4-backtick block with a nested fence, and frontmatter is not; 'NOT VERIFIED' is not; the reported line is correct. Extend an existing crew-lint test file if one exists.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "nit", "title": "mask's inline flag has no caller passing False", "kind": "other", "confidence": 4,
   "file": ".agent/tools/maintenance/lint_style.py", "line": 33, "evidence": ".agent/tools/maintenance/lint_style.py:44", "verified": true,
   "validation": "the only call is mask(text)",
   "excerpt": "", "comment": "A boolean that switches behaviour, with no caller using the second mode, makes readers wonder who needs unmasked inline code. Remove it until a second caller needs it.",
   "fix": "", "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```