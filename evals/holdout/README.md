# Holdout scenarios: final evaluation only

These scenarios are not used during development: no runs, no tuning against them, no reading them while
building. `run.py` refuses them unless `--holdout` is passed. They are run once, for the final evaluation
on Dec 7/8, to check the plugin generalises beyond the dev scenarios it was tuned on.
