"""Hook glue for the unused-rules extension."""
from .. import store
from . import unused


def session_start(root, cfg, payload):
    return unused.session_note(root, cfg, payload)


def prompt(root, cfg, payload):
    from .. import hooks as core_hooks
    unused.mark(root, {e["id"] for e in core_hooks._command_rules(root, payload.get("prompt") or "")})
    return None


def pre_tool(root, cfg, payload):
    data = store.load(root)
    unused.mark(root, unused.used_by(root, data, payload.get("tool_name") or "", payload.get("tool_input") or {}))
    return None
