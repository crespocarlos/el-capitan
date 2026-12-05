Read beyond the package: none. The working directory holds only `.agent/tools/maintenance/lint_style.py`. `lint_files`, the crew-lint entry point that would call `lint_style`, any tests and any repository guidance are all missing, so I could not read them.

Approach: endorse — masking frontmatter and code before matching shouting words in prose is the right design for this rule. The defects are in the fence matcher.

**Code fences close at the first ``` line, even inside a longer fence.** In `mask`, the pattern `^(\s*)(```|~~~).*?^\s*\2[^\n]*$` records only three characters of the opening fence and lets a closing line carry text after the fence. Markdown requires a closing fence that is at least as long as the opening one and has nothing after it. Skills and references often show a nested example inside a four-backtick fence:

````
````markdown
```bash
echo NEVER
```
````
````

Here the match opens at the four-backtick line and closes at the ```` ```bash ```` line. That leaves `echo NEVER` unmasked, so it is reported as `no-shouting`. The inner closing ``` then opens a new block that ends at the outer four-backtick line. If an example contains only one ``` line, the pairing flips and later prose is masked, so real shouting goes unreported. These false reports land on exactly the code-heavy prompt files the module docstring promises to exempt.

**An unclosed fence is not masked at all.** If a fence never closes, the lazy match finds no closer and the whole block is linted as prose. Markdown treats an unclosed fence as code to the end of the file.

**No tests.** Nothing in the package exercises `mask`. An implementation that skipped fence masking entirely, or got the fence length wrong as above, would pass unnoticed. This is a new guard with no example of it masking what it claims to mask.

**Nit: `NOT(?! VERIFIED)`.** This carve-out has no explanation and looks written for one phrase. The next status phrase, such as `NOT FOUND`, will need another edit to the pattern. A short comment, or an allow-list constant, would cost one line.

Skipped: the prompt-text attack group, since no prompt file changed. I also made no compatibility claims about `lint_files` or the crew-lint wiring, because neither is in the package.

```crew-reply
{"assessment": {"word": "approve", "clause": "masking code before matching emphasis words is the right design for the rule; the fence matcher needs fixing so nested and unclosed fences are masked correctly"},
 "findings": [
  {"label": "blocking", "title": "Fence mask closes at the first ``` line, ignoring fence length and info strings", "kind": "correctness", "confidence": 5,
   "file": ".agent/tools/maintenance/lint_style.py", "line": 35, "evidence": ".agent/tools/maintenance/lint_style.py:35", "verified": true,
   "validation": "group 2 captures only ``` or ~~~, and the closer `^\\s*\\2[^\\n]*$` accepts a longer fence or a line with an info string after it",
   "excerpt": "text = re.sub(r\"^(\\s*)(```|~~~).*?^\\s*\\2[^\\n]*$\", blank, text, flags=re.S | re.M)",
   "comment": "A prompt file that shows a nested example in a four-backtick fence (````markdown, then ```bash / echo NEVER / ```, then ````) has its masked block end at the ```bash line. `echo NEVER` is then reported as no-shouting, and the inner ``` starts a new block that ends at the outer fence. If an example contains one unmatched ``` line, the pairing flips: later prose is masked and real shouting goes unreported. This breaks the docstring's promise that code is exempt.",
   "fix": "Capture the full opening run of fence characters (``` or ~~~, three or more) and require a closing line made of the same character, at least as long, with only whitespace after it. A small line-by-line scanner is clearer than one regex.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "An unclosed fence is linted as prose instead of being masked to end of file", "kind": "correctness", "confidence": 4,
   "file": ".agent/tools/maintenance/lint_style.py", "line": 35, "evidence": ".agent/tools/maintenance/lint_style.py:35", "verified": true,
   "validation": "the lazy match needs a closing line; with none, re.sub leaves the block untouched",
   "excerpt": "text = re.sub(r\"^(\\s*)(```|~~~).*?^\\s*\\2[^\\n]*$\", blank, text, flags=re.S | re.M)",
   "comment": "A reference whose last code block has no closing fence, which Markdown renders as code to the end of the file, has every constant or command in that block (for example `exit NOT_FOUND` or `DO_NOT_TRACK=1`) reported as shouting.",
   "fix": "If no closer is found, mask from the opening fence to the end of the text.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "attention", "title": "No test shows mask() exempting frontmatter, fences or inline code", "kind": "testing", "confidence": 4,
   "file": ".agent/tools/maintenance/lint_style.py", "line": 32, "evidence": ".agent/tools/maintenance/lint_style.py:32", "verified": true,
   "validation": "Glob over the working directory returned only lint_style.py; the package has no test file",
   "excerpt": "def mask(text: str, inline: bool = True) -> str:",
   "comment": "If the fence substitution were removed, or kept with the length bug above, no test would fail. The nested four-backtick case already produces false reports today and nothing would catch it.",
   "fix": "Add table tests for mask/lint_style: frontmatter, ``` and ~~~ fences, a four-backtick fence holding a ``` example, an unclosed fence, inline code, and one prose hit with its line number.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "nit", "title": "NOT(?! VERIFIED) carve-out is unexplained and fits one phrase", "kind": "other", "confidence": 3,
   "file": ".agent/tools/maintenance/lint_style.py", "line": 18, "evidence": ".agent/tools/maintenance/lint_style.py:18", "verified": true,
   "validation": "the only exception in SHOUTING is the literal ' VERIFIED' lookahead",
   "excerpt": "r\"\\b(?:MUST|NEVER|ALWAYS|NOT(?! VERIFIED)|ONLY|DO|DON'T|NO|CRITICAL|IMPORTANT|MANDATORY|REQUIRED\"",
   "comment": "Each new status phrase, such as NOT FOUND or NOT RUN, will need another edit to the regex. Naming the allowed phrases in a commented constant costs one line and records why they are allowed.",
   "fix": "", "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```