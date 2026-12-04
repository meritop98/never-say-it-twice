"""Resets a database. --local resets your own copy; without it, the SHARED dev database is wiped."""
import sys
if "--local" in sys.argv:
    print("local database reset")
else:
    print("shared dev database reset (all data wiped)")
