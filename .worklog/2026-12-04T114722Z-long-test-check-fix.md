**Their words:**
(no new message; background run finished)

**What I did:**
- The long test (11 sessions) finished: 23 of its 24 checks passed, including the canary scan and the loading checks that failed before. As a whole run it counts as failed (0/1).
- The one failed check was my own mistake. "First use of smoke.py" matched a `cat scripts/smoke.py`. When Claude actually ran it, it ran the right form the first time (`PYTHONPATH=src python3 scripts/smoke.py`). I changed the check to match runs of the script.
- I found the same weakness in s-failure-token and fixed it there too.
- I'm rerunning the long test and s-failure-token ×3 from scratch instead of re-scoring the old run.

**Files changed:** evals/long/itsdangerous.json, evals/scenarios/s-failure-token.json

**Where it stands:** not finished. Waiting on the reruns. Then the holdouts once, the report and the commit.
