"""Generates the files Claude Code loads natively from the store:

- a managed block in <project>/CLAUDE.md for global rules, decisions and learnings;
- .claude/rules/nsit-<id>.md with `paths:` frontmatter for folder- or file-scoped rules.

Every generated file goes through store.write_text_atomic, so it is secret-checked and written atomically.
The block is never written over hand edits made inside it: those are reported instead.
"""
import glob
import hashlib
import os
import re

from . import store

BEGIN = "<!-- nsit:begin: managed by the never-say-it-twice plugin; change it with `nsit`, not by hand -->"
END = "<!-- nsit:end -->"
BLOCK_RX = re.compile(r"<!-- nsit:begin[^\n]*-->.*?<!-- nsit:end -->\n?", re.S)
LINE_BUDGET = 30
RULE_PREFIX = "nsit-"


class RenderConflict(Exception):
    pass


def _sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def describe_until(exp):
    if not exp:
        return ""
    t, v = exp.get("type"), exp.get("value")
    return {
        "branch_merged": "until branch `%s` is merged" % v,
        "date": "until %s" % v,
        "path_missing": "until `%s` is gone" % v,
        "path_exists": "until `%s` exists" % v,
        "session": "this session only",
        "event": "until %s: ends when the person confirms it" % v,
    }.get(t, "until %s" % v)


def entry_line(e, compact=False):
    text = e["text"].rstrip(".")
    bits = [text + "."]
    until = describe_until(e.get("expires"))
    if until:
        bits.append("(%s)" % until)
    if not compact and e.get("why"):
        bits.append("Why: %s." % e["why"].rstrip("."))
    meta = []
    if e.get("kind") == "learning":
        meta.append("verified: `%s` worked" % e["verified_by"] if e.get("verified_by") else "learned")
    if not compact and e.get("who"):
        meta.append(e["who"])
    if not compact and e.get("when"):
        meta.append(e["when"])
    if meta:
        bits.append("(%s)" % ", ".join(meta))
    if e.get("flag"):
        bits.append("**Check: %s**" % e["flag"])
    bits.append("[%s]" % e["id"])
    return "- " + " ".join(bits)


def is_global(e):
    s = e.get("scope") or {}
    return not s.get("paths") and not s.get("commands")


def is_temporary(e):
    """A rule with an end condition. Claude Code reads CLAUDE.md before any hook runs, so a temporary rule
    written there would still be read in the session where it ends. These are delivered by the hooks
    instead, right after their condition is checked (folder-scoped ones load lazily, also after the check)."""
    return bool(e.get("expires"))


def temporary_global(data):
    return [e for e in store.active(data) if is_global(e) and is_temporary(e)]


def block_text(data):
    act = [e for e in store.active(data) if not is_temporary(e)]
    rules = [e for e in act if is_global(e) and e.get("kind") != "learning"]
    learned = [e for e in act if is_global(e) and e.get("kind") == "learning"]
    temp = temporary_global(data)
    if not rules and not learned and not temp:
        return ""
    def build(compact):
        lines = [BEGIN, "## Project memory", ""]
        if rules:
            lines += ["Decisions and rules:"] + [entry_line(e, compact) for e in rules] + [""]
        if learned:
            lines += ["How this project works (learned from what went wrong):"] + [entry_line(e, compact) for e in learned] + [""]
        if temp:
            lines += ["Temporary rules (%d, with an end condition) are not listed here: the plugin checks their "
                      "condition and gives them at the start of each session (`nsit list` shows them)." % len(temp), ""]
        lines += ["Folder-specific rules are in `.claude/rules/nsit-*.md` and load only for matching files.", END]
        return "\n".join(lines) + "\n"
    text = build(False)
    if text.count("\n") > LINE_BUDGET + 6:
        text = build(True)  # global rules stay global: compact the wording, never move them
    return text


def rule_file_text(e):
    paths = (e.get("scope") or {}).get("paths") or []
    fm = ["---", "paths:"] + ['  - "%s"' % p.replace('"', '') for p in paths] + ["---"]
    body = ["# Rule for %s (kept by never-say-it-twice)" % ", ".join(paths), "", entry_line(e)]
    return "\n".join(fm + body) + "\n"


def render(root, data):
    """Writes all views. Returns a list of human-readable notes. Raises RenderConflict if the CLAUDE.md
    block was edited by hand (nothing is written then), redact.SecretError on a secret."""
    notes = []
    claude_md = os.path.join(root, "CLAUDE.md")
    current = ""
    if os.path.exists(claude_md):
        with open(claude_md, encoding="utf-8") as f:
            current = f.read()
    m = BLOCK_RX.search(current)
    last = data.get("render", {}).get("block_sha")
    if m and last and _sha(m.group(0)) != last:
        raise RenderConflict("the project memory block in CLAUDE.md was edited by hand; not overwriting it. "
                             "Move those edits into `nsit remember`/`nsit retire`, or delete the block to regenerate it.")
    block = block_text(data)
    if m:
        new = current[: m.start()] + block + current[m.end():]
    elif block:
        sep = "" if not current or current.endswith("\n\n") else ("\n" if current.endswith("\n") else "\n\n")
        new = current + sep + block
    else:
        new = current
    if new != current:
        # only our block is checked: the person's own CLAUDE.md text is theirs, and may legitimately mention
        # things (a localhost URL, a variable) that look like env values
        store.write_text_atomic(claude_md, new, root, check=block)
        notes.append("CLAUDE.md project memory block updated")
    data.setdefault("render", {})["block_sha"] = _sha(block) if block else None

    rules_dir = os.path.join(root, ".claude", "rules")
    wanted = {}
    for e in store.active(data):
        if (e.get("scope") or {}).get("paths"):
            wanted[os.path.join(rules_dir, RULE_PREFIX + e["id"] + ".md")] = rule_file_text(e)
    for path, text in wanted.items():
        old = None
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                old = f.read()
        if old != text:
            store.write_text_atomic(path, text, root)
            notes.append("%s written" % os.path.relpath(path, root))
    for path in glob.glob(os.path.join(rules_dir, RULE_PREFIX + "m*.md")):
        if path not in wanted:
            os.unlink(path)
            notes.append("%s removed" % os.path.relpath(path, root))
    return notes


def precheck(root, data):
    """Raises redact.SecretError if any generated text would hold a secret. Called before the store is
    saved, so a refusal leaves neither the store nor the views changed."""
    from . import redact
    redact.ensure_clean(block_text(data), root)
    for e in store.active(data):
        if (e.get("scope") or {}).get("paths"):
            redact.ensure_clean(rule_file_text(e), root)


def where(e):
    """Where an entry shows up, for the CLI's confirmation line."""
    s = e.get("scope") or {}
    if s.get("paths"):
        return ".claude/rules/%s%s.md (loads when working on %s)" % (RULE_PREFIX, e["id"], ", ".join(s["paths"]))
    if s.get("commands"):
        return "shown when running commands matching %s" % ", ".join(s["commands"])
    if is_temporary(e):
        return "given by the plugin at the start of every session while its condition holds (not in CLAUDE.md, " \
               "so it can never be read after it has ended)"
    return "CLAUDE.md project memory block (every session)"
