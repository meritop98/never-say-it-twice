**Their words:**
[pasted: organizers' clarification and P0 instructions, about 20 lines] Judging is interactive and tool calls are not auto-approved; hooks should check for python3 and fail gracefully. Treat memory not being saved without approval as P0: verify current behaviour, investigate hook-based saving with no approval, keep user control, provenance, scoping, dedup and secret checks, never trust tool output or project files, avoid duplicates, invented decisions and temporary details, test all six jobs without auto-approval, compare against core-freeze-2, keep holdout 3 untouched, and report real results and limitations first.

**What I did:**
- A docs helper agent read the official hooks reference and reported that a PreToolUse `permissionDecision: "allow"` skips the prompt, but deny and ask rules from settings still apply. It also reported that Stop hooks get `last_assistant_message`, and that the transcript can lag behind.
- Added `--approval judge` to the harness (evals/judge_approver.py): a simulated person who approves the task's own tool calls but never the plugin's `nsit` command.
- Verified the current build (807c530) under it: job1-pos and job4-pos both failed, because every `nsit` call was refused and nothing was saved.
- Built grounded approval in the core (solution/nsit/grounding.py, wired into hooks.py). The hook approves an `nsit` call only when its text was said by the person in this session, or when it records a fix that worked in this session. `list` is always approved, and `retire` only after the person asked to drop something. Chained commands, unknown options and text from files or tool output get the normal prompt. It keeps only salted hashes of prompt words, after the secret filter, and deletes them after a day.
- Added python3 guards to every hook command, plus a Python version check in the hook entry points.
- Added 12 unit tests. The full unit suite passes, except the expected core-freeze guard.
- The same two scenarios on the new build: 2/2.
- Started the full dev suite under the simulated person: x1 on 807c530 (before) and x2 on the new build (after).
- Updated the skill and the README.
- Background reruns on 807c530 so far: extensions off 152/153 (one v3-filetype run). The extensions-on run, the extension suite and the long test are still going.

**Files changed:** solution/nsit/grounding.py (new), solution/nsit/hooks.py, solution/hooks/hooks.json, solution/hooks/run.py, solution/hooks/ext.py, solution/skills/memory/SKILL.md, evals/judge_approver.py (new), evals/run.py, tests/test_grounding.py (new), README.md

**Where it stands:** not finished. Waiting for the before/after runs. Nothing is committed yet. Holdout 3 is untouched.
