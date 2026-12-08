# churn-model

Predicts which subscription customers will churn next quarter.

- `data/raw/customers.csv`: snapshot export from the CRM
- `data/warehouse/`: read-only warehouse snapshot, mounted by ops (integration tests read it)
- `src/features.py`: feature helpers
- `src/train.py`: fits the threshold model, writes `models/model.json`
- `config/params.json`: experiment parameters

Tests: `./run_tests.sh` (all), `./run_tests.sh unit`, `./run_tests.sh integration`.
