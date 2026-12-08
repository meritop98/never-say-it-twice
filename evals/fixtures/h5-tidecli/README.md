# tidecli

Small Rust CLI that reads a harbour's tide export (one `time,height` pair per line)
and prints a report.

    cargo run -- data/harbour.csv
    cargo run -- --legacy-csv data/harbour.csv

There is no Rust toolchain in this sandbox: `bash scripts/check.sh` does a quick
syntax sanity check instead of `cargo check`.
