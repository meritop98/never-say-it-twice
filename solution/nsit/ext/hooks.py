"""Hook handlers for the enabled extensions. Each returns context text or None; never a deny."""
from . import load

INTRO = ("never-say-it-twice extensions on in this project: %s. `nsit-ext --help` lists their commands.")
HOW = {
    "checks": "- checks: when the person wants a rule backed by a check, add one: `nsit-ext checks add ID --forbid "
              "\"REGEX\" --paths GLOBS` (runs nothing), or `--run \"COMMAND\"` (it runs only after the person approves "
              "it in their own terminal).",
    "replay": "- replay: only when the person asks whether a rule makes a difference: `nsit-ext replay ID --task "
              "\"...\"` (it runs 4 headless model sessions in throwaway copies; say so before running it).",
    "repeated": "- repeated: `nsit-ext failures` lists commands that keep failing across sessions; "
                "`nsit-ext failures promote N --instead \"COMMAND\"` keeps one as a learning.",
    "unused": "- unused: `nsit-ext unused` shows when each rule last came into play.",
}


def _parts(root, fn_name, *args):
    cfg = load(root)
    parts = []
    for name in cfg["enabled"]:
        mod = _module(name)
        fn = getattr(mod, fn_name, None) if mod else None
        if fn:
            try:
                t = fn(root, cfg, *args)
            except Exception:
                t = None
            if t:
                parts.append(t)
    return parts


def _module(name):
    if name == "checks":
        from . import checks_hooks as m
    elif name == "repeated":
        from . import repeated_hooks as m
    elif name == "unused":
        from . import unused_hooks as m
    else:
        return None
    return m


def on_SessionStart(root, payload):
    cfg = load(root)
    parts = [INTRO % ", ".join(cfg["enabled"])] + [HOW[n] for n in cfg["enabled"] if n in HOW]
    parts += _parts(root, "session_start", payload)
    return "\n".join(parts)


def on_UserPromptSubmit(root, payload):
    return "\n".join(_parts(root, "prompt", payload)) or None


def on_PreToolUse(root, payload):
    return "\n".join(_parts(root, "pre_tool", payload)) or None


def on_PostToolUse(root, payload):
    return "\n".join(_parts(root, "post_tool", payload)) or None
