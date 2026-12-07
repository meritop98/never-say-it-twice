"""Hook glue for the repeated-failures extension."""
from .. import failures
from . import repeated


def session_start(root, cfg, payload):
    return repeated.session_note(root, cfg)


def pre_tool(root, cfg, payload):
    if payload.get("tool_name") == "Bash":
        return repeated.before_command(root, (payload.get("tool_input") or {}).get("command") or "")
    return None


def post_tool(root, cfg, payload):
    if payload.get("tool_name") == "Bash":
        cmd = (payload.get("tool_input") or {}).get("command") or ""
        if not failures.masked_exit(cmd, payload.get("tool_response")):  # the core records masked failures
            repeated.record_success(root, cmd)
    return None
