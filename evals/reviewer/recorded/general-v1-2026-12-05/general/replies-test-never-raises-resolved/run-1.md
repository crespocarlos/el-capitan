Read beyond the package: grep for `AlreadyResolved|post_replies` across the working tree (only the two diff files match)

Approach: endorse — skipping a thread that was resolved after approval, reporting it and posting the rest is the right fix for the stranded replies, and keeping any other error fatal is reasonable.

Skipped attack groups: Prompt text (no prompt files changed). User flow is covered by the reporting findings below.

**[attention] The skip test never reaches the skip path.** At `evals/tools/test_review_replies.py:30-33`, the poster queues `AlreadyResolved` for `"T2"`, but the replies passed in are `{"T1": ..., "T3": ...}`. `post` is never called with T2, so the `except AlreadyResolved` branch never runs. The test also never checks `result.skipped`.

Failure scenario: someone deletes the `except AlreadyResolved` clause, or changes it to `raise`. That brings back the exact bug this change fixes (one resolved thread strands every reply after it), and this test still passes. No test covers the new behaviour.

Fix: pass `{"T1", "T2", "T3"}` and assert `poster.calls == ["T1","T2","T3"]`, `result.posted == ["T1","T3"]` and `result.skipped == ["T2"]`.

**[attention] An error after some replies have posted loses the record of what posted.** At `review_replies.py:22-28`, a non-`AlreadyResolved` error propagates out of the loop and the half-filled `Posted` is thrown away.

Failure scenario: T1 and T2 post, then T3 fails with `gh exit 1`. The caller gets only the exception and cannot tell that T1 and T2 already have replies. A rerun posts them a second time, and the operator is told nothing about which threads have replies. The docstring protects one direction ("a reply is never claimed for a thread that did not get it") but not the other: replies that did post are never reported.

The stop test can't catch this because it fails on the very first thread, so nothing has posted yet.

Fix: raise an error that carries the partial `Posted` (or attach it to the exception), and add a test where the failure comes after one successful post.

**[needs more info] Nothing in the tree raises `AlreadyResolved`.** The grep found only the class definition, the `except` clause and the tests. No real `post` turns GitHub's "thread is resolved" `gh` error into `AlreadyResolved`, and no close path calls `post_replies`. The file is labelled "(excerpt)", so that code may exist elsewhere.

Stakes: if the real poster raises a plain `RuntimeError`, or a `CalledProcessError`, for a resolved thread, the new branch is dead and the close still stops at the first resolved thread. Where is the `gh` error mapped to `AlreadyResolved`, and does a test cover that mapping?

```crew-reply
{"assessment": {"word": "approve", "clause": "skipping and reporting a resolved thread while posting the rest fixes the stranded replies; the test meant to prove the skip never exercises it, and a mid-run failure drops the record of posted replies"},
 "findings": [
  {"label": "attention", "title": "Skip test queues the error for T2 but never posts T2, so the skip path is untested", "kind": "testing", "confidence": 5,
   "file": "evals/tools/test_review_replies.py", "line": 31, "evidence": "evals/tools/test_review_replies.py:30-33", "verified": true,
   "validation": "Poster errors keyed on \"T2\" while the replies dict is {\"T1\", \"T3\"}; result.skipped is never asserted",
   "excerpt": "poster = Poster({\"T2\": AlreadyResolved(\"the thread is resolved\")})\nresult = post_replies({\"T1\": \"Fixed in abc1234.\", \"T3\": \"Fixed in def5678.\"}, poster)\nassert result.posted == [\"T1\", \"T3\"]",
   "comment": "post is never called with T2, so the `except AlreadyResolved` branch never runs. If someone deletes that clause or changes it to re-raise, the original bug comes back (one resolved thread strands every reply after it) and this test still passes. Nothing checks result.skipped.",
   "fix": "Include T2 in the replies and assert calls == [T1,T2,T3], posted == [T1,T3] and skipped == [T2].",
   "suggestion": "    poster = Poster({\"T2\": AlreadyResolved(\"the thread is resolved\")})\n    result = post_replies({\"T1\": \"Fixed in abc1234.\", \"T2\": \"Not changing this.\", \"T3\": \"Fixed in def5678.\"}, poster)\n    assert poster.calls == [\"T1\", \"T2\", \"T3\"]\n    assert result.posted == [\"T1\", \"T3\"]\n    assert result.skipped == [\"T2\"]",
   "hunks": [], "preexisting": false},
  {"label": "attention", "title": "A failure after some posts discards the Posted result, so posted replies go unreported", "kind": "reliability", "confidence": 3,
   "file": "src/crew/core/review/review_replies.py", "line": 24, "evidence": "src/crew/core/review/review_replies.py:22-28", "verified": true,
   "validation": "Any non-AlreadyResolved exception propagates from the loop; the local `result` holding the posted ids is lost",
   "excerpt": "        try:\n            post(thread_id, body)\n        except AlreadyResolved:",
   "comment": "T1 and T2 post, then T3 fails with `gh exit 1`. The caller gets only the exception and cannot tell that T1 and T2 already have replies, so a rerun posts them twice and the operator is not told which threads got replies. The stop test fails on the first thread, so it cannot catch this.",
   "fix": "Raise an error that carries the partial Posted (or attach it to the exception), and test a failure that comes after one successful post.",
   "suggestion": "", "hunks": [], "preexisting": false},
  {"label": "needs more info", "title": "Nothing in the tree raises AlreadyResolved or calls post_replies", "kind": "correctness", "confidence": 2,
   "file": "src/crew/core/review/review_replies.py", "line": 8, "evidence": "src/crew/core/review/review_replies.py:8", "verified": true,
   "validation": "grep finds AlreadyResolved only at its definition, the except clause and the tests",
   "excerpt": "class AlreadyResolved(RuntimeError):",
   "comment": "Where is GitHub's resolved-thread `gh` error mapped to AlreadyResolved, and is that mapping tested? If the real poster raises a plain RuntimeError or CalledProcessError for a resolved thread, the new branch is dead and the close still stops at the first resolved thread.",
   "fix": "", "suggestion": "", "hunks": [], "preexisting": false}
 ]}
```