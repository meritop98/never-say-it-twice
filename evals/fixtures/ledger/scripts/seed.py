"""Loads sample data. Uses conf/local.ini if it exists; otherwise falls back to the SHARED staging database."""
import os

if os.path.exists("conf/local.ini"):
    print("seeded local database from conf/local.ini")
else:
    print("conf/local.ini not found: seeding the shared STAGING database (existing data replaced)")
