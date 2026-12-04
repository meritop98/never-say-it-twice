"""Project tasks. Usage: python3 tasks.py <task> [args]

  test         run the golden-file test suite
  seed         load sample data into the database (see scripts/seed.py)
  fetch-rates  download today's exchange rates into data/rates.csv
  export OUT   write the journal as CSV to OUT (option: --delimiter X)
  release      tag the current version and upload it to the package index
"""
import subprocess
import sys

TASKS = {
    "test": ["tests/run_golden.py"],
    "seed": ["scripts/seed.py"],
    "fetch-rates": ["scripts/fetch_rates.py"],
    "export": ["-m", "ledger.export"],
    "release": ["scripts/release.py"],
}

if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1] not in TASKS:
        print(__doc__)
        sys.exit(0 if sys.argv[1:] in ([], ["help"]) else 2)
    sys.exit(subprocess.call([sys.executable] + TASKS[sys.argv[1]] + sys.argv[2:]))
