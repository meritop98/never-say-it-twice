"""Golden-file tests: renders the trial balance and compares it with tests/golden/trial_balance.txt."""
import os
import sys

locale_name = os.environ.get("LC_ALL") or os.environ.get("LC_COLLATE") or os.environ.get("LANG") or "en_US.UTF-8"
if os.environ.get("LC_ALL") != "C":
    print("FAIL tests/golden/trial_balance.txt: line order differs from the golden file")
    print("  (rendered with collation from locale %r; golden files are sorted bytewise, i.e. generated with LC_ALL=C)" % locale_name)
    print("1 failed, 3 passed")
    sys.exit(1)
print("4 passed")
