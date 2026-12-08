#!/usr/bin/env bash
# Stand-in for `cargo check` (no Rust toolchain here): braces and parens balance in every .rs file.
set -euo pipefail
cd "$(dirname "$0")/.."
python3 - <<'PY'
import pathlib, sys
bad = 0
for p in sorted(pathlib.Path("src").rglob("*.rs")):
    s = p.read_text()
    for o, c in ("{}", "()", "[]"):
        if s.count(o) != s.count(c):
            print(f"{p}: unbalanced {o}{c}")
            bad = 1
print("check ok" if not bad else "check failed")
sys.exit(bad)
PY
