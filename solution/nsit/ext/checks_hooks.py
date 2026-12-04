"""Hook glue for the checks extension."""
from . import checks


def session_start(root, cfg, payload):
    return checks.session_note(root, cfg)


def post_tool(root, cfg, payload):
    return checks.after_tool(root, payload.get("tool_name") or "", payload.get("tool_input") or {}, cfg)
