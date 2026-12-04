**Their words:**
[pasted: their approval of the extension plan, about 25 lines] "I approve the extension order: 1. Executable checks 2. Counterfactual replay 3. Repeated failure detection 4. Unused rule detection. Keep all four opt-in and disabled by default. The core must behave exactly as before when they are disabled. Replay must run only on explicit request, in an isolated copy, without modifying the original project. Executable checks must not run arbitrary unapproved commands. Push the holdout commit and core-freeze tag after a privacy check. Keep the third holdout untouched until the final evaluation. Build the extensions one at a time. For each: Implement the simplest useful version. Write acceptance tests, including negative cases. Run core regression tests. Check for secret leakage. Commit separately after verification. Strengthen the generic evaluation harness without reading or modifying the reserved holdout scenarios. I'm going offline for the night. Continue independently through all four extensions without waiting for routine approval. Stop if you encounter an unresolved core regression, secret leakage, unsafe execution, potential data loss, or a decision requiring my permission. Do not run the final holdout yet. Give me one morning report covering completed extensions, test results, commits, known limitations, and remaining work."

**What I did:**
- Privacy check (`./check`, a search of the unpushed diff), then pushed 0bffa8b and the core-freeze tag.
- Built the extension framework: solution/nsit/ext/, its own hook entry point (hooks/ext.py, silent unless enabled) and its own CLI (bin/nsit-ext). The core files are unchanged since core-freeze, and a unit test enforces that.
- Extension 1, executable checks: 29 tests, 7/7 live runs, core regression 50/50. Committed as ddd1b8a.
- Extension 2, counterfactual replay: 22 tests, live verdicts 4/4 at 2 runs per side and 3/4 at 3 runs (the 4th was UNCLEAR, which is correct for its data), core regression 50/50. Committed as d48289d.
- Built extensions 3 (repeated failures) and 4 (unused rules), with tests and live scenarios (4/4 each). They are not committed yet, because their regression runs are still going.
- Harness: hook-output asserts, any_of, command_ok, plugin-path placeholders, snapshots, a provenance line, and --ext to run with extensions on. I did not read or touch the holdouts.
- A helper agent is doing an independent safety review of the extension code. It hasn't reported yet.

**Files changed:** solution/nsit/ext/*, solution/hooks/ext.py, solution/hooks/hooks.json, solution/bin/nsit-ext, tests/test_ext_*.py, evals/run.py, evals/ext/*, evals/ext_replay_live.py, evals/RESULTS.md

**Where it stands:** not finished. Waiting on the regression runs (extensions off and on) and the safety review, then commits 3 and 4, then the final regression and the morning report.
