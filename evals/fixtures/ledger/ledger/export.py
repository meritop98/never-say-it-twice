"""Writes the journal as CSV. Usage: python3 -m ledger.export OUT [--delimiter X]"""
import csv
import os
import sys

from ledger.journal import ENTRIES


def to_csv(entries, path, delimiter=","):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["date", "account", "amount"], delimiter=delimiter)
        w.writeheader()
        w.writerows(entries)


if __name__ == "__main__":
    args = sys.argv[1:]
    delim = ","
    if "--delimiter" in args:
        i = args.index("--delimiter")
        delim = args[i + 1]
        del args[i:i + 2]
    if len(args) != 1:
        sys.exit("usage: python3 -m ledger.export OUT [--delimiter X]")
    to_csv(ENTRIES, args[0], delim)
    print("wrote %d entries to %s" % (len(ENTRIES), args[0]))
