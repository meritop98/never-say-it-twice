**Their words:**

[pasted: their instructions, about 12 lines: refine only DEMO-PLAN.md, not the plugin, development frozen; frame it as one developer story over two fresh sessions (day 1, day 2), keeping the segment order; target 2:50-2:55; remove Dana from the first prompt ("...don't touch web/stations.js until the redesign branch is merged, it's being rewritten there.") and dry-run it; add a short real secret-protection demo with a locally generated synthetic secret, no absolute claims; show scoped memory both ways; keep visible evidence of all four extensions, label seeded history and sped-up replay, don't hide permission prompts; a 10-12 s final card with 275/275 unit tests, 109/110 dev runs, holdout 5 16/17 vs 8/17, earlier holdout 3 15/24, zero observed secret leaks, full history in the README; a separate narration script under 330 words; dry-run new steps first and show the plan.]

**What I did:**
- I added ~/nsit-demo/scope-check.sh. It logs which instruction files Claude Code loads for a web/ task and an api/ task, in a throwaway copy.
- I dry-ran the whole revised two-day storyline headless on a copy, with nsit never approved by hand. Results:
  - the new first prompt saved both rules with no prompt;
  - the scope check showed the api/ rule loading only for the api/ task;
  - the synthetic key was not saved (Claude offered a pointer, a direct nsit remember was refused, a scan found nothing);
  - the merge ended the hold through local git;
  - repeated and unused showed up on day 2.
- I rewrote DEMO-PLAN.md (2:53, two sessions, labels, permission prompts kept in shot, results card) and wrote NARRATION.md (about 310 words).
- The plugin was not changed.

**Files changed:** none in the repo besides this entry; outside it: ~/nsit-demo/DEMO-PLAN.md, NARRATION.md, scope-check.sh

**Where it stands:** done. This entry is committed locally, not pushed.
