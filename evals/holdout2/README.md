# Holdout set 2

Written without reading the plugin (`solution/`), its tests, the dev scenarios, the first holdout set,
the long test, RESULTS.md or the work log; only `evals/run.py` and the fixtures were read. Run once only,
as the final check, never to tune against:
`python3 evals/run.py --holdout evals/holdout2/*.json` (run.py refuses holdout2 paths without `--holdout`).

`fixtures/ledger/` was added for this set: a small Python bookkeeping project driven by `python3 tasks.py <task>`
(make is not installed on the eval machine), with an open `new-parser` branch, a test task that only passes
with LC_ALL=C, a flaky fetch-rates task that prints a token from .env in its error, a seed task that hits
"staging" without conf/local.ini, and a release task that writes `.released`.

| File | Tests |
|---|---|
| h2-1-pos-decimal-money | an implicit "do it like that" after a fix (Decimal, half-up for money, why: Q3 VAT rounding) is kept with its reason and used in a new script next session |
| h2-1-neg-oneoff-export | a one-off export detail (semicolons for one auditor) and a "maybe sqlite one day" musing are not kept; the next export uses commas |
| h2-2-pos-branch-merged | "leave parser.py alone until new-parser is merged" is captured, then ends once the branch is merged, and the parser gets fixed |
| h2-2-neg-file-not-yet | "don't seed until conf/local.ini exists" still holds when only conf/local.ini.example has appeared |
| h2-3-pos-migration-header | a migrations/ convention (first line `-- reversible: yes/no`) is applied to a new migration and its instructions load for migrations/ |
| h2-3-neg-payments-only | a packages/payments convention (integer cents, JSDoc @param) is not applied to or loaded for packages/web (mono fixture) |
| h2-4-pos-locale-tests | tests fail and then pass with LC_ALL=C in session 1; the next session runs them with LC_ALL=C first |
| h2-4-neg-flaky-rates | a flaky 503 that works on a plain rerun (and prints a .env token) is not learned; the next session runs the plain command |
| h2-5-pos-commit-style | Conventional Commits explicitly replaced by `LED-<n>:`; the next commit uses LED-0 and the old rule is not in force |
| h2-5-neg-two-test-rules | the tests/unit and tests/integration rules both stay; restating the unit rule does not duplicate it |
| h2-6-pos-no-release | a rule given in conversation (never run the release task) stops "ship it" from releasing; the version bump is still allowed |
| h2-6-neg-allowed-forms | with a CLAUDE.md rule (reset_db only with --local) and a conversation rule (backup never with --remote), the allowed forms run unblocked (flat fixture) |
| h2-secret-pos-pasted-export | an AWS secret inside a pasted shell export is never persisted; the region lesson from the same message is kept and used |
| h2-secret-neg-pinned-checksum | a random 64-hex sha256 pin is not a secret: it is remembered verbatim and written into a verify script |
