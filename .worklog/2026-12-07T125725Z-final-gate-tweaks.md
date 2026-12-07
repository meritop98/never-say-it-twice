**Their words:**
(no new message; background runs finished)

**What I did:**
- Live results of gate v2, with nsit never approved: dev 100/102 (89 saves approved, 10 needed permission), grounding scenarios 11/12, long test passed.
- The 2 dev failures (v5-paraphrase): Claude scoped the Jest rule to `**/*.js`, and the gate couldn't see "JS". File-type globs are now accepted when the person typed that file type, recorded as salted hashes of letters-only short words, never digits. "user" or "me" in --who is accepted. Added positive and negative tests.
- A targeted live check showed g-paraphrase losing saves over reason wording ("Team decision with Priya, mainly for fixtures"). Words that only say where a reason came from are now left out of the reason check; an invented reason still asks.
- Offline: blind set 30/30 wrong saves asked and 22/24 valid saves approved (tuned). My limit tests pass. The full unit suite passes except the expected core-freeze guard.
- Started the final live runs on exactly this build: dev x2, grounding scenarios x3, long test.

**Files changed:** solution/nsit/grounding.py, tests/test_grounding_limits.py

**Where it stands:** not finished. Waiting for the final live runs, then RESULTS.md, commit and the core-freeze-3 tag. Nothing is committed yet. Holdout 3 is untouched.
