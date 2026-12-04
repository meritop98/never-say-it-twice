**Their words:**
(no new message; regression and long runs finished)

**What I did:**
- Regression on the new build: 149/150 dev runs, and the long test passed.
- The one failure, v6-bash-ban r3, was my check: it counted `cat scripts/reset_db.py` as running it. The real run was denied by the plugin, which I confirmed in the transcript.
- I scanned every command-based check. I fixed that one and two others with the same weakness (v3-command, v6-fp-alternative) so they match only executions, then reran those three ×3: 9/9. Dev total: 150/150.
- I recorded this in evals/RESULTS.md, with the portability result (21/21).
- I started the fresh holdouts (holdout2, 14 scenarios × 3) for their one and only run. I hadn't changed them since the helper agent wrote them.

**Files changed:** evals/scenarios/v6-bash-ban.json, evals/scenarios/v3-command.json, evals/scenarios/v6-fp-alternative.json, evals/RESULTS.md

**Where it stands:** not finished. Holdout2 is running. Then the final report and a commit. Two local commits, plus this work, await push approval.
