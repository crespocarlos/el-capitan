# Demo script

A draft for the 30 to 60 second recording the README reserves a place for, under its intro: a plain
change, focused verification, and an optional review catching a real bug. Nothing here is published;
recording and posting it is the maintainer's call.

## Setup

- A small public repository with one open issue that has a clear acceptance criterion.
- A fresh install (`bash install.sh`), Claude Code in a terminal at 100 columns, a large font.
- One planted defect the spec's criterion rules out, for example an off-by-one in a range check
  that the implementation step is likely to repeat. If the review does not catch it on the first
  take, record again; never edit a finding into the video.

## Shots

| Time | Screen | Caption |
|---|---|---|
| 0-5 s | The issue on GitHub | "An issue." |
| 5-20 s | A plain request edits the smallest relevant files and runs `verification` | "The agent edits and checks the requested behavior." |
| 30-45 s | "Review my branch": the personas run in parallel; one finding names the defect with `file:line` evidence | "Review finds the bug, with evidence." |
| 45-55 s | "Address the review" fixes it; the outcome `fixed` is recorded | "Every finding gets a recorded outcome." |
| 55-60 s | The agent reports the pushed branch and the next action from current facts | "The workflow stays out of the way." |

## Notes

- Show real output only. Speed up waiting time and say so in a corner label (`4x`).
- End on the README's review-numbers table, not on a slogan.
