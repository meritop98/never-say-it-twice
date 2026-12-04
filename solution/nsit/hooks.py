"""Hook handlers. Each returns context text, a full hook answer (dict), or None."""
import os
import time

from . import render, signals, store

PLUGIN_ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
CLI_PATH = os.path.join(PLUGIN_ROOT, "bin", "nsit")


def debug(msg):
    """Errors only, never prompt or file content. Goes to the plugin's data folder if there is one."""
    d = os.environ.get("CLAUDE_PLUGIN_DATA")
    if not d:
        return
    try:
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "debug.log"), "a") as f:
            f.write("%s %s\n" % (time.strftime("%Y-%m-%dT%H:%M:%S"), msg[:500]))
    except OSError:
        pass


def _root(payload):
    cwd = payload.get("cwd")
    return store.find_root() if os.environ.get("CLAUDE_PROJECT_DIR") else store.find_root(cwd)


INTRO = """never-say-it-twice (project memory plugin) is active.
- When the person states a decision, rule, preference, correction or condition, agrees to an approach (even implicitly: "that worked, let's keep it"), or explains how the project works, record it with `nsit remember "<short imperative instruction>"` before you finish. Add --why, --who, --until, --paths, --kind as they apply (the `memory` skill has the details). Then say in one line what you kept and where.
- When something you ran failed and you found what works, record it: `nsit remember "<how to do it right>" --kind learning --verified-by "<command that worked>"`.
- To replace an old entry use --supersedes ID; to end one, `nsit retire ID --reason "..."`; to see all, `nsit list`.
- Never put a secret value in memory: record where it lives (for example an environment variable name).
- If `nsit` is not found, run it as: python3 "%s"."""


def on_SessionStart(payload):
    root = _root(payload)
    lines = [INTRO % CLI_PATH]
    try:
        data = store.load(root)
    except store.StoreError as e:
        return "\n".join(lines + ["- Warning: " + str(e)])
    if data["entries"]:
        with store.locked(root):
            data = store.load(root)
            try:
                notes = render.render(root, data)
                if notes:
                    store.save(root, data)
            except render.RenderConflict as e:
                lines.append("- Warning: " + str(e))
        act = store.active(data)
        scoped = [e for e in act if not render.is_global(e)]
        lines.append("- Memory: %d active entries (%d folder- or command-specific)." % (len(act), len(scoped)))
    return "\n".join(lines)


def on_UserPromptSubmit(payload):
    return signals.nudge(payload.get("prompt") or "", _root(payload))
