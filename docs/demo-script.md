# Demo script

A draft for the 30 to 60 second recording the README reserves a place for, under its intro: `crew spec`, Gate 1, and a
review catching a real bug. Nothing here is published; recording and posting it is the maintainer's
call.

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
| 5-15 s | `crew spec <issue URL>` in the agent chat; `SPEC.md` appears with its acceptance criteria | "A spec with acceptance criteria." |
| 15-20 s | The agent stops and asks for approval; type `approve` | "Gate 1: nothing is built before you approve." |
| 20-30 s | `crew implement` runs, sped up; the worker's report lists each task and check | "Built and verified, task by task." |
| 30-45 s | `crew review`: the personas run in parallel; one finding names the defect with `file:line` evidence | "Review finds the bug, with evidence." |
| 45-55 s | `crew review address` fixes it; the outcome `fixed` is recorded | "Every finding gets a recorded outcome." |
| 55-60 s | `crew open pr` shows the title and body and stops | "Gate 2: nothing is pushed before you approve." |

## Notes

- Show real output only. Speed up waiting time and say so in a corner label (`4x`).
- Keep the gate prompts on screen long enough to read.
- End on the README's review-numbers table, not on a slogan.
