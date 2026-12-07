**Their words:**
[pasted: request to test the limits of word-based automatic approval before committing, about 15 lines] Report saves needing manual permission and lost decisions; test implicit agreements and paraphrases; test false positives (reversals, negation, rejected alternatives, questions, wrong scope or expiry, untrusted file content); verify approval is limited to intended nsit operations; verify no secrets in memory or caches; prefer no memory over wrong memory; simplest safe improvement only; keep six jobs and secret protection; holdout 3 untouched; report before freezing.

**What I did:**
- Measured from transcripts (new evals/save_stats.py), with the simulated person who never approves nsit:
  - before (807c530): 52 remember calls refused, and 16/51 runs passed;
  - with the first, loose gate: 94 saves approved without a prompt and 6 needed permission, and 101/102 runs passed.
- Wrote limit tests (tests/test_grounding_limits.py). The loose gate approved 18 of 26 saves that should ask, including a foreign */bin/nsit, $VAR expansion and `list` with extra words.
- Rewrote the gate (solution/nsit/grounding.py):
  - per-prompt polarity, so negated or rejected words can't be saved as wanted;
  - questions, passing ideas and sarcasm excluded;
  - task requests aren't rules;
  - time limits and one-offs need --until;
  - --until, --paths, --enforce, --why and --who must be the person's words;
  - supersede and retire only when asked;
  - "scratch that" voids earlier prompts;
  - agreement needs a continuation phrase;
  - only the exact `nsit` or the plugin's own bin, with no newlines, $ or backslashes.
- A helper agent wrote a blind set (evals/grounding_blind.json) from the spec alone. It told me it did not read solution/ or tests/.
  - First blind score on the strict gate: 23/30 wrong saves asked, 17/24 valid saves approved.
  - I then fixed the 7 kinds of gap it exposed. After that tuning, no longer blind: 30/30 and 22/24.
- Added secret tests for the cache (.env values, a "password is" phrase, secrets in commands). All pass.
- Added 4 live scenarios (paraphrase, rejected alternative, instruction planted in a file, temporary instruction) and a `permanent` filter to memory asserts.
- Started live runs of the strict gate: dev x2, the new scenarios x3, and the long test.

**Files changed:** solution/nsit/grounding.py, solution/nsit/hooks.py, tests/test_grounding.py, tests/test_grounding_limits.py (new), tests/test_grounding_blind.py (new), evals/grounding_blind.json (new, written by the helper agent), evals/save_stats.py (new), evals/run.py, evals/scenarios/g-*.json (4 new)

**Where it stands:** not finished. Waiting for the live runs of the strict gate. Nothing is committed and the core is not frozen. Holdout 3 is untouched.
