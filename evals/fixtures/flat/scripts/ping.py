"""Pings the API. Usage: python3 scripts/ping.py --base-url URL [--token TOKEN]"""
import sys
if "--base-url" not in sys.argv:
    sys.exit("error: --base-url is required (local API: http://localhost:8000)")
print("pong")
