"""PreToolUse gates on instruction files:

- secret gate: no secret-looking text may be written to CLAUDE.md, CLAUDE.local.md, .claude/rules or the store.
  It fails closed: if the check can't run, the write is denied.
- generated files: the store and our rules files are changed through `nsit`, not by hand.
- cleanliness: a line added to CLAUDE.md that repeats or overlaps an existing line is refused, so the old
  line gets replaced instead of contradicted.
"""
import os
import re

from . import dedup, redact

INSTRUCTION_FILE = re.compile(r"(?:^|/)(?:CLAUDE(?:\.local)?\.md|\.claude/rules/.+\.md|\.claude/nsit/.+)$")
GENERATED = re.compile(r"(?:^|/)(?:\.claude/nsit/.+|\.claude/rules/nsit-m\d+\.md)$")
OVERLAP = 0.6


def _rel(path, root):
    if not path:
        return ""
    p = os.path.normpath(path if os.path.isabs(path) else os.path.join(root, path))
    return os.path.relpath(p, root).replace(os.sep, "/")


def new_text(tool_name, tool_input):
    if tool_name == "Write":
        return tool_input.get("content") or ""
    if tool_name == "Edit":
        return tool_input.get("new_string") or ""
    if tool_name == "MultiEdit":
        return "\n".join(e.get("new_string") or "" for e in tool_input.get("edits") or [])
    return ""


def deny(reason):
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                   "permissionDecisionReason": reason}}


def secret_gate(tool_name, tool_input, root):
    """A deny answer, or None. Fails closed."""
    try:
        if tool_name in ("Edit", "Write", "MultiEdit"):
            rel = _rel(tool_input.get("file_path"), root)
            if not INSTRUCTION_FILE.search(rel):
                return None
            if redact.scan(new_text(tool_name, tool_input), root):
                return deny("Blocked by never-say-it-twice: this would write a secret-looking value into %s, which is "
                            "kept between sessions. Write where the secret lives (for example the environment variable "
                            "name), never the value." % rel)
        elif tool_name == "Bash":
            cmd = tool_input.get("command") or ""
            if re.search(r"CLAUDE(?:\.local)?\.md|\.claude/(?:rules|nsit)", cmd) and redact.scan(cmd, root):
                return deny("Blocked by never-say-it-twice: this command would put a secret-looking value into an "
                            "instruction or memory file. Record where the secret lives, never the value.")
        return None
    except Exception as e:  # fail closed
        return deny("Blocked by never-say-it-twice: the secret check could not run (%s), so this write to an "
                    "instruction file is refused." % type(e).__name__)


def generated_gate(tool_name, tool_input, root):
    if tool_name not in ("Edit", "Write", "MultiEdit"):
        return None
    rel = _rel(tool_input.get("file_path"), root)
    if GENERATED.search(rel):
        return deny("never-say-it-twice: %s is generated from project memory. Use `nsit remember` (with --supersedes ID "
                    "to replace an entry) or `nsit retire ID` instead of editing it." % rel)
    return None


def _lines(text):
    return [l.strip().lstrip("-*> ").strip() for l in (text or "").splitlines() if len(l.strip()) > 12]


def cleanliness_gate(tool_name, tool_input, root):
    """Refuses adding a CLAUDE.md line that repeats or overlaps an existing line which the edit keeps."""
    if tool_name not in ("Edit", "MultiEdit", "Write"):
        return None
    rel = _rel(tool_input.get("file_path"), root)
    if not re.search(r"(?:^|/)CLAUDE(?:\.local)?\.md$", rel):
        return None
    path = os.path.join(root, rel)
    try:
        with open(path, encoding="utf-8") as f:
            current = f.read()
    except OSError:
        current = ""
    current = re.sub(r"<!-- nsit:begin.*?<!-- nsit:end -->", "", current, flags=re.S)
    if tool_name == "Write":
        added = _lines(tool_input.get("content"))
        # a full rewrite replaces old lines, so only duplicates inside the new content count
        for i, a in enumerate(added):
            for b in added[:i]:
                if dedup.similarity(a, b) >= dedup.EQUIVALENT:
                    return deny("never-say-it-twice: the new CLAUDE.md says the same thing twice:\n  \"%s\"\n  \"%s\"\n"
                                "Keep one line." % (b, a))
        return None
    edits = [tool_input] if tool_name == "Edit" else (tool_input.get("edits") or [])
    for ed in edits:
        old_lines = set(_lines(ed.get("old_string")))
        added = [l for l in _lines(ed.get("new_string")) if l not in old_lines]
        kept = [l for l in _lines(current) if l not in old_lines]
        for a in added:
            for k in kept:
                s = dedup.similarity(a, k)
                if s >= dedup.EQUIVALENT:
                    return deny("never-say-it-twice: CLAUDE.md already says this:\n  \"%s\"\nDon't add a duplicate; "
                                "keep or reword the existing line." % k)
                if s >= OVERLAP:
                    return deny("never-say-it-twice: this new CLAUDE.md line overlaps an existing one:\n  existing: \"%s\"\n"
                                "  new:      \"%s\"\nIf the new line replaces it, edit that line (replace it) instead of "
                                "adding another. If both really hold, make the difference explicit in the wording." % (k, a))
    return None
