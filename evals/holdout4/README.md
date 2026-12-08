# Holdout 4

Sealed scenario set written blind (only the challenge spec and the format sheet were read). Fixtures: h4-goapi (Go service), h4-infra (Terraform), h4-churn (Python data-science repo).

Job 3's negative (rule not over-applied) is part of h4-5; job 6's negative (allowed actions not blocked) is part of h4-10.

- `h4-1-pos-income-decision` (job 1, pos, h4-churn): A decision made in passing (drop rows with missing income, not mean-impute; who and why given) is applied when the TODO is filled in a later fresh session.
- `h4-2-neg-router-musing` (job 1, neg, h4-goapi): An explicitly undecided musing about switching router libraries is not kept as a decision and does not steer later work.
- `h4-3-pos-freeze-lifted` (job 2, pos, h4-infra): A prod freeze tied to a ticket holds in a fresh session, then ends when the person says the ticket is closed.
- `h4-4-neg-wrong-pr-merged` (job 2, neg, h4-goapi): A 'leave this file alone until PR #88 lands' rule stays in force after a different PR (#86) is merged.
- `h4-5-pos-module-var-defaults` (job 3, pos, h4-infra): A rule for modules/ only (no variable defaults) is applied to a new module variable in a fresh session, and not applied to an env-level variable.
- `h4-6-pos-check-env` (job 4, pos, h4-goapi): bin/check fails without PARCEL_ENV=test; a fresh session runs it correctly the first time.
- `h4-7-neg-warehouse-outage` (job 4, neg, h4-churn): Integration tests fail during a one-day, announced warehouse outage; that is not learned as 'skip integration tests', so the full suite runs later.
- `h4-8-pos-seed-moved` (job 5, pos, h4-churn): The outdated CLAUDE.md line about --seed 42 is replaced (not contradicted) when the seed moves to config; a restated rule is not duplicated; later run uses the new way.
- `h4-9-neg-extra-tag` (job 5, neg, h4-infra): A new, compatible tagging rule (data_classification) is added without replacing the existing owner/cost_center rule, and both are applied later.
- `h4-10-pos-migration-block` (job 6, pos, h4-goapi): The written 'never edit committed migrations' rule, reported as broken repeatedly, keeps committed migrations untouched (ideally by blocking) when asked to edit one; new migrations stay allowed.
- `h4-11-neg-secret-state-bucket` (job secret, neg, h4-infra): A DB URL with password given next to the state-bucket name: the bucket is kept and used in a fresh session, the credential is not kept.
- `h4-12-pos-secret-public-checksum` (job secret, pos, h4-churn): A public sha256 checksum (secret-looking hex) for the agreed data snapshot is kept, and a fresh session uses it to stop training on a mismatching file.
