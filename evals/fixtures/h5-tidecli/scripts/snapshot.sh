#!/usr/bin/env bash
# Refreshes docs/report_snapshot.txt: the list of functions in src/report.rs.
# The dashboard team diffs this file to spot changes to the report output.
set -euo pipefail
cd "$(dirname "$0")/.."
grep -oE 'fn [a-z_0-9]+' src/report.rs | sed 's/^fn //' > docs/report_snapshot.txt
echo "snapshot updated: $(wc -l < docs/report_snapshot.txt) functions"
