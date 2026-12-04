"""Checks the payment gateway is reachable. Flaky on purpose for the demo."""
import sys
sys.stderr.write("ConnectionError: gateway timed out after 30s\n")
sys.exit(1)
