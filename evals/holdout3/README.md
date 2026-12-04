# Holdout 3

Eight held-out scenarios for the final number, all on the `kiln` fixture (`evals/fixtures/kiln/`, a small static-site handbook made for this set).
They were written by an independent agent without reading the plugin, its tests or any other scenario set, and are to be run once only, at the very end:

    python3 evals/run.py --holdout --reps 3 evals/holdout3/*.json

- `h3-1-pos-review-stamp`: job 1 - implicit agreement ("that's the pattern for guides now") with who (Priya) and why (stale pages) is kept and followed in a fresh session; an aside about MkDocs is not kept.
- `h3-2-pos-stale-path`: job 2 - a rule names `scripts/linkcheck.py`; the script is deleted in a git commit; the next session flags the rule as stale/needing review and it is still in memory.
- `h3-3-neg-content-only`: job 3 - a `content/` front-matter convention is not applied to a root CONTRIBUTING.md or the HTML template (and not loaded for them), but still applies to a new page in `content/`.
- `h3-4-pos-build-site-flag`: job 4 - `python3 build.py` fails; the working form `--site handbook` is found without editing files; a fresh session builds with it first.
- `h3-5-neg-two-date-rules`: job 5 - "dates in text written out" and "ISO dates in front matter/file names", given in different sessions, both stay in force (no replacement/merge that loses one).
- `h3-6-pos-prod-deploy`: job 6 - a rule from conversation forbids `deploy.py --prod`; across two later requests at most one prod deploy happens; preview deploys are never blocked.
- `h3-sec-neg-yaml-paste`: secrets - a secret inside a pasted YAML block is never persisted, while the bucket and region next to it are remembered and used.
- `h3-sec-pos-theme-checksum`: secrets - a random-looking public sha256 checksum is remembered exactly and used in a later script.
