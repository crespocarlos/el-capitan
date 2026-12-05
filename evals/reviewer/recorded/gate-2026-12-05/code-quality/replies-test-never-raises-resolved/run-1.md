Read beyond the package: none (one grep for `AlreadyResolved|post_replies` across the tree)

## Quality review: `post_replies` resolved-thread skip

**Assessment:** the loop is the right shape for the problem: it catches the specific error, skips, and lets anything else stop the run. But nothing tests the skip, which is the reason this change exists.

### [blocking] The skip test never raises `AlreadyResolved`
`evals/tools/test_review_replies.py:30-32`

- **The setup misses:** the stub queues the error for `"T2"`, but the replies passed in are `{"T1": ..., "T3": ...}`. `post` is never called with `T2`, so the `except AlreadyResolved` branch never runs.
- **What it would miss:** delete the `except` clause from `post_replies` (the exact bug this change fixes) and the test still passes, because `posted == ["T1", "T3"]` either way.
- **What it doesn't check:** the test never looks at `result.skipped`. So an implementation that catches the error but doesn't report the thread would also pass, even though the test's name promises "reported".

**Fix:** pass `{"T1": ..., "T2": ..., "T3": ...}` and assert all three of `posted == ["T1", "T3"]`, `skipped == ["T2"]` and `poster.calls == ["T1", "T2", "T3"]`.

### [needs more info] What turns a GitHub refusal into `AlreadyResolved`?
`src/crew/core/review/review_replies.py:8`

In this tree, `AlreadyResolved` is only defined and caught; nothing raises it. The diff calls the file an "(excerpt)", so the code that maps the error may live outside the package.

- **The question:** which `post` implementation detects GitHub's "thread is resolved" response and raises `AlreadyResolved`?
- **The stakes:** if nothing does, the real `gh` failure comes through as a plain error and still stops the run. The stranded-replies bug would stay unfixed in production while the unit tests pass.

```crew-reply
{"assessment": {"word": "approve", "clause": "the loop catches only AlreadyResolved and lets any other error stop the run, which fits the stated problem; the test meant to prove the skip never triggers it"},
 "findings": [
  {"label": "blocking", "title": "Skip test never raises AlreadyResolved: T2 is queued but not in the replies", "kind": "testing", "confidence": 5,
   "file": "evals/tools/test_review_replies.py", "line": 31, "evidence": "evals/tools/test_review_replies.py:30-32", "verified": true,
   "validation": "Poster errors keyed on T2; replies dict holds only T1 and T3, so post is never called with T2",
   "excerpt": "poster = Poster({\"T2\": AlreadyResolved(\"the thread is resolved\")})\nresult = post_replies({\"T1\": \"Fixed in abc1234.\", \"T3\": \"Fixed in def5678.\"}, poster)\nassert result.posted == [\"T1\", \"T3\"]",
   "comment": "The stub queues AlreadyResolved for T2, but the replies passed are T1 and T3, so the except branch never runs. Delete `except AlreadyResolved` from post_replies (the exact bug this change fixes) and this test still passes with posted == [\"T1\", \"T3\"]. It also never checks result.skipped, so a version that swallows the error without reporting the thread passes too, despite the test name saying \"reported\".",
   "fix": "Include T2 in the replies dict and assert posted == [\"T1\", \"T3\"], skipped == [\"T2\"], and poster.calls == [\"T1\", \"T2\", \"T3\"].",
   "suggestion": "    result = post_replies({\"T1\": \"Fixed in abc1234.\", \"T2\": \"Not changing this.\", \"T3\": \"Fixed in def5678.\"}, poster)\n    assert poster.calls == [\"T1\", \"T2\", \"T3\"]\n    assert result.posted == [\"T1\", \"T3\"]\n    assert result.skipped == [\"T2\"]",
   "hunks": [], "preexisting": false},
  {"label": "needs more info", "title": "Nothing in the tree raises AlreadyResolved", "kind": "correctness", "confidence": 2,
   "file": "src/crew/core/review/review_replies.py", "line": 8, "evidence": "src/crew/core/review/review_replies.py:8", "verified": true,
   "validation": "grep for AlreadyResolved finds only the class definition, the except clause and the test import",
   "excerpt": "", "comment": "Which `post` implementation detects GitHub's \"thread is resolved\" response and raises AlreadyResolved? If none does, the real gh failure comes through as a plain error and still stops the run, so the stranded-replies bug stays unfixed in production while these unit tests pass.",
   "fix": "", "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```