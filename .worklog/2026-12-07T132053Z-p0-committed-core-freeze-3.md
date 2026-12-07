**Their words:**
(no new message; background runs finished)

**What I did:**
- Final live runs, with nsit never approved by the person:
  - dev 102/102 (96 saves approved by the gate, 6 left to the person);
  - grounding scenarios 11/12 (the miss is a save with an added claim, rightly refused);
  - long test: one failure. Claude superseded a rule keeping its old scope, which the person hadn't re-typed.
- Let a replacement keep the scope of the rule it replaces (nothing wider), with positive and negative tests. The offline replay showed no newly refused saves, and a live long test on the exact final build passed.
- Wrote the P0 section in evals/RESULTS.md and filled the README results table. Only the holdout-3 placeholder is left.
- ./check: no FAIL. Committed as e2fa132 and tagged core-freeze-3. All unit tests pass, including the core-freeze guard. Not pushed.

**Files changed:** solution/nsit/grounding.py, tests/test_grounding_limits.py, evals/RESULTS.md, README.md, plus everything uncommitted from this round, now in e2fa132

**Where it stands:** done for the P0. Waiting for them: approval to push e2fa132 and the core-freeze-3 tag, and to run holdout 3 once now that the README is ready.
