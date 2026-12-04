"""Hook glue for the repeated-failures extension."""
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
        if repeated.ECHO_STATUS.search(cmd):
            repeated.record_masked_failure(root, payload.get("session_id"), cmd, payload.get("tool_response"))
        else:
            repeated.record_success(root, cmd)
    return None
