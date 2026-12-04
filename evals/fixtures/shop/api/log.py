"""Audit logging for compliance."""
import json
import time


def audit(event, **fields):
    print(json.dumps({"ts": time.time(), "event": event, **fields}))
