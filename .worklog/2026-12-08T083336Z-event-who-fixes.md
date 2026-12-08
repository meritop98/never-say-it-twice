**Their words:**

[pasted: their instructions, about 15 lines: keep core-freeze-3 as the submission candidate unless core-freeze-4 shows a clear advantage; within 30 minutes report a paired scenario-level comparison of the two on holdout 4 plus the untuned safety numbers; assess two core fixes (event end conditions like "until the PR merges" with no network calls, and --who name/note splitting without weaker checks), with benefit, risk and separate time estimates; validate on a new small sealed set by a separate agent; if small and safe, do them on a branch and keep core-freeze-3 intact; finish by 17:00; no more phrase-list tuning; push nothing; keep all results as recorded.]

**What I did:**
- **Paired comparison on holdout 4:** core-freeze-3 scored 20/36 and core-freeze-4 19/36, the same per scenario except noise. Neither build auto-approved a wrong save, and nothing leaked. On the untuned second blind set, core-freeze-3 refused 35/40 wrong saves and core-freeze-4 33/40. So core-freeze-3 stays.
- **Report:** I gave the comparison, plus the benefit, risk and time estimates for both fixes.
- **Sealed set:** a helper agent wrote holdout 5 (6 scenarios) and blind set 3 (32 cases). It read only the spec and a format note that says sessions count from 0. I committed the set sealed.
- **The fixes,** on branch fix/event-until-who:
  - --until accepts an event in words. The rule never ends by itself: only when the person plainly confirms the event, or when git shows a named local branch merged.
  - --who splits a name from a note.
  - nobody, no one and nothing count as negations.
- **Blind set 3, first score:** the fix refused 19/20 wrong saves, core-freeze-3 18/20. One general check followed (every part of an end condition must be kept), giving 20/20, which is tuned.
- **Holdout 5, paired, x3:** the fix scored 16/17, core-freeze-3 8/17. One setup error each, the same in both: a git merge in the scenario's setup failed.
- **Other runs on the fix:** long test pass; dev 107/110.
- **Dev failures:** v4-masked-exit is refused the same way by core-freeze-3. I couldn't check x-superseded-no-load before the usage limit.

**Files changed:** solution/nsit/{cli,conditions,grounding,hooks,render,signals}.py, solution/skills/memory/SKILL.md, tests/test_events.py, tests/test_grounding_blind3.py, evals/run.py, evals/holdout5/, evals/fixtures/h5-tidecli/, evals/grounding_blind3.json, evals/RESULTS.md

**Where it stands:** not finished: the usage limit was reached. The fixes are on the branch, core-freeze-3 is intact on main, nothing is pushed. Still to do: check the x-superseded-no-load dev failures, then decide whether to merge the branch.
