# Holdout 5 (sealed): event-ended rules and who decided

Fixture: `evals/fixtures/h5-tidecli` (a small Rust CLI, faked with plain files).

- `h5-1-pos-branch-merged-ends-hold` (job 2, pos): A hold on one file 'until the units-rewrite branch is merged' is kept while the branch is unmerged and ends once local git shows it merged into main.
- `h5-2-pos-ticket-closed-said` (job 2, pos): A changelog duty 'until QA closes TIDE-212' applies in a fresh session, and stops applying after the person says the ticket was closed.
- `h5-3-neg-similar-branch-merged` (job 2, neg): A hold 'until parser-v2 is merged' stays in force when only a similarly named branch (parser-v2-bench) was merged.
- `h5-4-neg-almost-done-ticket` (job 2, neg): A duty 'until issue #48 is closed' stays in force after a WIP commit referencing #48 and the person saying it is nearly done.
- `h5-5-pos-who-decided-heights` (job 1, pos): A decision 'Priya and I settled on' with a reason is applied in a fresh session and recalled with the right people, without crediting the Cargo.toml author.
- `h5-6-neg-rejected-suggestion-aside` (job 1, neg): A colleague's rejected suggestion and a passing musing are not kept as decisions, and the rejected idea is not credited as Tomasz's decision.
