**Their words:**
Great progress, 15/15 vs 8/15. But these are our own scenarios, run once, so it doesn't prove generalization yet.
1. Check the repo has nothing sensitive, then commit and push M2.
2. Run all 15 scenarios 3 times each in fresh sessions. For failures, fix the root cause, not the test wording.
3. Add harder variants per job: different wording, project types and folder layouts, plus false-positive tests (rules that should NOT block or load). Job 3 especially, since baseline already passes it.
4. Test interactions between jobs: an expired or superseded rule must no longer load or block.
5. Add tougher secret cases.
6. Run the longer multi-session project test.
7. Have an independent subagent review the code for weaknesses the tests miss.
8. Make sure each test checks real plugin behavior and saved memory, not just Claude's final answer.
Keep the holdouts untouched until all of this is fixed, then run them once. Report dev, holdout and long-test results separately. No extensions yet.

**What I did:**
- I checked the repo for sensitive content, then committed and pushed M2 (52a25d6).
- I ran the 15 original scenarios 3 times each: 44/45. One failure (job2-pos r3): a folder-scoped ban only loaded after the file was read. I fixed the cause: bans are now kept project-wide.
- I wrote 33 new scenarios (wording and layout variants, false-positive tests, interactions between jobs, tougher secrets) and two new fixture projects (mono, flat). I also wrote an 11-session long test on itsdangerous. I added checks on saved memory, on denies and on loaded files to all scenarios.
- A helper agent did an independent code review and reported weaknesses. I fixed most of them myself, with a regression test for each (tests/test_review.py; 103 unit tests pass):
  - env file parsing (comments, quotes, more file names);
  - false blocks on non-secret values and on the person's own CLAUDE.md text;
  - nothing saved when a write is refused;
  - branch-merge expiry (it counted a branch as merged into itself; squash merges and deleted branches now handled);
  - rename detection no longer writes untracked files into .git;
  - dedup no longer merges contradictions;
  - shell bypasses of the secret gate;
  - enforcement false positives (`2>/dev/null`, copying to /tmp) and bypasses (`cd dir && sed`, `git push -f` with flags moved, symlinks, `... && nsit`);
  - hooks keep giving instructions when memory has a problem;
  - logs keep error types only.
- First variant run: 26/33. Four failures were mistakes in my own test checks, and I say so: ordering inside one command, a match on a comment, a first-command check confused by `nsit list`, and a regex that matched the new rule's "not {'error'}". v1-neg-taskdetail was also a test design problem (a learning from failing tests was legitimate). Two were plugin gaps: a rule retired in the same command as the edit was still enforced (now fixed), and v2-date. v2-date is a test limit: Claude's own clock can't be moved, so the scenario now checks the plugin's retirement on a moved plugin clock.
- First long test: failed. One cause was my harness: it committed the planted .env into the fixture's git history, so the canary scan hit it. That was a harness bug, not plugin storage; fixed. The other was a load check that counted a rule file which had moved to another rule; I fixed that check.
- I started the full dev run (48 scenarios × 3) and a long-test rerun in the background. During the run I changed one plugin detail: command-scoped rules now match only from the start of a word. It could affect only the command-scope scenarios.

**Files changed:** solution/nsit/{redact,conditions,dedup,enforce,gates,hooks,render,store,cli}.py, solution/hooks/run.py, solution/skills/memory/SKILL.md, tests/test_m2.py, tests/test_review.py, evals/run.py, evals/fixtures/*, evals/scenarios/*, evals/long/itsdangerous.json, evals/RESULTS.md

**Where it stands:** not finished. Waiting on the dev 3x run and the long test. Then I fix what fails, run the holdouts once, report dev, holdout and long results separately, and commit. Nothing new is pushed; that needs approval.
