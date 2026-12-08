**Their words:**

(none since the last entry; I continued after the usage limit reset)

**What I did:**
- **The open dev failure:** the two x-superseded-no-load failures were runs cut off by the account usage limit. I checked every run in that batch, and no other run was affected, holdout 5 and the long test included.
- **Rerun:** I reran that scenario x2 on the fix snapshot: 2/2. So dev on the fix is 109/110 on valid runs. The remaining failure is refused the same way by core-freeze-3.
- **Write-up:** on the branch, I added the event-ended rules and --who notes to the README's job 1 and job 2 rows and the CLI usage. I wrote the validation results into RESULTS.md.
- **Checks:** all unit tests pass except the freeze guard, which is expected on an untagged branch. ./check passes.

**Files changed:** README.md, evals/RESULTS.md

**Where it stands:** done on branch fix/event-until-who, not merged. main is still core-freeze-3. Nothing is pushed. Waiting for them: whether to merge the branch and tag a new freeze.
