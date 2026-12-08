# shop-infra

Terraform for the shop's AWS accounts.

- `modules/`: shared modules (bucket, vpc), used by every env
- `envs/staging`, `envs/prod`: one root module per env

Lint with `bin/tflint-lite`. Preview changes with `bin/plan --env <env> --state-bucket <bucket>`.
