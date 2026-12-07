**Their words:**
[pasted: their reply, about 6 lines] "Yes, push all of it. The "; echo $?" gap worries me: job 4 is scored and Claude runs commands this way often. Move that detection into the core with tests, since it's a core bug fix, not an extension. Then rerun the dev suite with extensions off and on, the extension suite and the long test. After that, start M4: write the README (what it does, install, what it writes where, no network calls, requirements, honest results and limitations), and get ./check fully green. Hold the holdout-3 run until the README is ready."

**What I did:**
- Push: origin/main was already at 911a1f5 when I checked, so everything up to there was already pushed. I pushed nothing.
- Moved the masked-exit detection (`X; echo "exit: $?"`) into the core: failures.masked_exit, and the core PostToolUse hook records a failure instead of a success. Extension 3 now relies on the core. Added 7 core unit tests; all 222 unit tests pass.
- Added dev scenario v4-masked-exit and ran it x3 on the old and new core: old 0/3 (no learning nudge, though Claude kept the lesson on its own), new 3/3.
- Committed as 807c530 and tagged it core-freeze-2. The "core unchanged" test and the harness provenance now compare against the newest core-freeze* tag. Not pushed.
- Started the reruns on 807c530: dev x3 with extensions off, x1 with all on, the extension suite x2, and the long test. They are still running.
- Wrote the README: what it does, install, requirements, what it writes where, no network calls, the extensions, results, limitations. I checked its claims against the code and corrected one, about CLAUDE.md dedup. I updated the plugin and marketplace descriptions. ./check is fully green.

**Files changed:** solution/nsit/failures.py, solution/nsit/hooks.py, solution/nsit/ext/repeated.py, solution/nsit/ext/repeated_hooks.py, tests/test_review.py, tests/test_ext_repeated.py, tests/test_ext_checks.py, evals/run.py, evals/scenarios/v4-masked-exit.json, evals/RESULTS.md, README.md, solution/.claude-plugin/plugin.json, .claude-plugin/marketplace.json

**Where it stands:** not finished. Waiting on the reruns to fill the README's result placeholders. Holdout 3 has not been run.
