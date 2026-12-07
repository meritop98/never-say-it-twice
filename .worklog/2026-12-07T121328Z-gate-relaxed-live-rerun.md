**Their words:**
(no new message; I continued after the usage limit reset)

**What I did:**
- Wrote evals/replay_gate.py. It replays an eval run's prompts and commands through the real hook handlers offline and prints the gate's decision for each nsit call, so I could tune without model calls.
- Relaxed the strict gate where it was too strict, and kept its safety checks:
  - time limits and "is it a rule" are judged on the sentence that grounds the save, not the whole prompt;
  - an added negation asks only when nothing positive of the person's is kept;
  - quote-aware shell check (an escaped `\$` inside quotes is literal);
  - the git user is accepted as --who;
  - lessons are grounded by a --verified-by command that really ran and worked, plus text about that command;
  - an explicit "remember ..." makes the whole prompt rule material;
  - env var names are kept even when their value was redacted;
  - comparatives ("over", "instead of", "X > Y") negate only their object, and that object can never be kept as wanted;
  - a rejection covers only the clauses up to "decided against";
  - `--help` is approved.
- Offline replay of the earlier strict-gate runs: dev 117 of 128 saves approved (strict: 84), grounding scenarios 8/9, long test 5/7, including the key PYTHONPATH lesson.
- Unit tests: my limit tests all pass. Blind set: 30/30 wrong saves asked and 22/24 valid saves approved (tuned, not blind). The full suite passes except the expected core-freeze guard.
- Updated the README permission section, the data-folder row and limitations to match the final gate. ./check: no FAIL, 1 WARN (uncommitted work-log entries).
- Started live runs of the final gate with nsit never approved: dev x2, grounding scenarios x3, long test.

**Files changed:** solution/nsit/grounding.py, tests/test_grounding_limits.py, evals/replay_gate.py (new), README.md

**Where it stands:** not finished. Waiting for the live runs. Nothing is committed and the core is not frozen. Holdout 3 is untouched.
