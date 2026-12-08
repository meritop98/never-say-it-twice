**Their words:**

[pasted: their instructions, about 25 lines: merge fix/event-until-who into main and tag core-freeze-5, keeping core-freeze-3 as rollback and the core-freeze-4 tag; before pushing, verify all unit tests including the freeze guard, all four extensions and ./check, privacy and secret protection, holdout 5 auto-approved decisions, that the README separates independent, tuned, regression and invalid results, and a fresh-install smoke test; if all pass, push main and core-freeze-5, then verify installation from GitHub in a throwaway config with a fresh two-session memory test; freeze development; build the demo project outside the repo and prepare the full three-minute demo plan with exact commands, prompts, expected outputs, narration and timings, covering all six jobs and all four extensions.]

**What I did:**
- **Merge:** I merged the branch into main and tagged core-freeze-5. core-freeze-3 and core-freeze-4 are kept.
- **Pre-push checks:**
  - unit tests 275/275, freeze guard included;
  - extension live suite 8/8, replay live run 4/4;
  - ./check passes;
  - privacy scan of all unpushed changes: clean;
  - holdout 5 auto-approved saves reviewed by hand: all match what the person said. One questionable --who, a colleague named as the decider, which core-freeze-3 does the same way.
- **README:** I rewrote the results table with build and kind for each row (independent, tuned, regression, invalid).
- **Fresh install:** a fresh local clone installed and validated.
- **Push:** I pushed main and core-freeze-5.
- **GitHub install:** installed from GitHub in a throwaway config. Two fresh sessions with nothing pre-approved saved a decision with who and why plus an event-ended rule, and used both in session 2.
- **Demo project:** I built ~/nsit-demo outside the repo: setup.sh, seed-extensions.sh and DEMO-PLAN.md.
- **Dry runs:** every demo step ran headless, all six jobs and all four extensions.

**Files changed:** README.md, evals/RESULTS.md (pushed); outside the repo: ~/nsit-demo/setup.sh, seed-extensions.sh, DEMO-PLAN.md

**Where it stands:** done; development frozen. This work-log entry is committed locally, not pushed. Waiting for them: recording the demo, and approval to push this entry.
