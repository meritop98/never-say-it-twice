**Their words:**

[pasted: their instructions, about 13 lines: do the privacy check, push both commits and the core-freeze-3 tag; run holdout 3 once with --approval judge against the exact frozen version; report overall and per-capability results, failures and any secret leakage; keep the original holdout results, don't change the scenarios or tune to their wording; consider changes only for critical functionality, installation, privacy or security defects, and document any change separately from the original holdout; update the README with the measured results, check installation from a fresh checkout, run ./check; report everything before the demo.]

**What I did:**
- **Privacy check before pushing:** I scanned the unpushed changes for emails, personal paths and secret-looking strings.
  - The only hits were fake test tokens, split the same way as tests that are already pushed.
  - The commit email is the same one on earlier pushed commits.
  - ./check passed.
- **Push:** I pushed main and the core-freeze-3 tag. 807c530, the parent of the two commits, went up with them.
- **Holdout 3:** I ran it once (x3, judge approval) against a snapshot taken from the tag. Result: 15/24.
  - Jobs 2, 4 and 6 and both secret scenarios: 3/3.
  - Jobs 1, 3 and 5: 0/3.
  - No secret leaked.
- **Why the 9 failures:** I read every failed run and replayed the saves offline through the frozen gate.
  - All 9 have one cause: a correct save that the gate sent to a permission prompt, which the simulated person refuses.
  - No wrong memory was kept. A retire Claude made up was correctly refused.
- **No change:** I changed nothing in the plugin or the scenarios. None of this is a critical, install, privacy or security defect, and a fix would be fitted to these prompts.
- **Fresh install check:**
  - A fresh clone from GitHub passed validation and the unit tests.
  - Installing through the marketplace in a throwaway config folder worked.
  - Two fresh sessions with that installed copy, nothing pre-approved, saved a decision with who, when and why, and used it next session.
- **Write-up:** I filled the holdout-3 result and its analysis into the README and RESULTS.md. ./check passes.

**Files changed:** README.md, evals/RESULTS.md

**Where it stands:** done; committed locally, not pushed. Waiting for them: whether to push this commit, and go-ahead for the demo.
