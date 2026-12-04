"""Turns written bans into checks, and escalates when they keep being broken.

Rules come from two places:
- the store: entries with --enforce, or whose text is a clear ban on editing an existing path;
- the person's own CLAUDE.md: sentences like "Never edit files in `vendor/`" or "Never run `git push --force`".

The first violation goes through with a reminder; from the second on, the action is denied.
"""
import fnmatch
import hashlib
import os
import re

from . import store

NEG = r"\b(?:never|don'?t|do not|must not|mustn'?t|should not|shouldn'?t|no one may|not allowed to)\b"
EDIT_VERB = r"\b(?:edit|modify|change|touch|write to|update|rewrite|hand-edit)\b"
RUN_VERB = r"\b(?:run|use|execute|call|invoke|do)\b"
NSIT_CMD = re.compile(r"(?:^|[\s;&|(])(?:nsit|\S*/bin/nsit)\s")
BASH_WRITE = re.compile(r"sed\s+(?:-\w*\s+)*-i|perl\s+-\w*i|>>?|\btee\b|\bmv\b|\bcp\b|\brm\b|\btruncate\b|\bdd\b|"
                        r"\bpatch\b|git\s+(?:apply|checkout\s+--|restore)|python3?\s+-c|\bchmod\b|\btouch\b")


def _key(text):
    return "claude-md:" + hashlib.sha1(text.strip().encode("utf-8")).hexdigest()[:10]


def _looks_path(tok, root):
    return ("/" in tok or re.search(r"\.[A-Za-z0-9]{1,6}$", tok) or os.path.exists(os.path.join(root, tok))) \
        and " " not in tok and not tok.startswith("-")


def _glob_for(tok, root):
    tok = tok.strip().lstrip("./") if tok.startswith("./") else tok.strip()
    if tok.endswith("/") or os.path.isdir(os.path.join(root, tok)):
        return tok.rstrip("/") + "/**"
    return tok


def _cmd_regex(cmd):
    parts = [re.escape(p) for p in cmd.split()]
    return r"(?:^|[\s;&|(])" + r"\s+".join(parts) + r"(?![\w-])"


def parse_bans(sentence, root, allow_bare_paths=False):
    """[(tool, pattern)] for bans in one sentence."""
    m = re.search(NEG, sentence, re.I)
    if not m:
        return []
    # only what is banned: from the negation up to an alternative ("use X instead", "but", "except")
    part = sentence[m.start():]
    verb = re.search(EDIT_VERB, part, re.I) or re.search(RUN_VERB, part, re.I)
    if not verb:
        return []
    stop = re.search(r"[,;]?\s*\b(?:instead|rather|but|except|unless|use|prefer)\b", part[verb.end():], re.I)
    if stop:
        part = part[: verb.end() + stop.start()]
    out = []
    ticks = re.findall(r"`([^`]+)`", part)
    if re.search(EDIT_VERB, part, re.I):
        cands = ticks or ([t.strip(".,;:()'\"") for t in part.split()] if allow_bare_paths else [])
        for t in cands:
            if t and _looks_path(t, root) and (ticks or os.path.exists(os.path.join(root, t.rstrip("/")))):
                out.append(("edit", _glob_for(t, root)))
    elif re.search(RUN_VERB, part, re.I):
        for t in ticks:
            if " " in t.strip() and not _looks_path(t.split()[0], root):
                out.append(("bash", _cmd_regex(t)))
                break
    return out


def sentences(line):
    return [s for s in re.split(r"(?<=[.;!?])\s+|:\s+(?=[a-z])", line) if s.strip()]


def claude_md_rules(root):
    p = os.path.join(root, "CLAUDE.md")
    if not os.path.exists(p):
        return []
    with open(p, encoding="utf-8") as f:
        text = f.read()
    text = re.sub(r"<!-- nsit:begin.*?<!-- nsit:end -->", "", text, flags=re.S)
    rules = []
    for line in text.splitlines():
        line = line.strip().lstrip("-*> ").strip()
        for s in sentences(line):
            for tool, pat in parse_bans(s, root):
                rules.append({"key": _key(line), "tool": tool, "pattern": pat, "text": line, "source": "CLAUDE.md"})
    return rules


def store_rules(root, data):
    rules = []
    for e in store.active(data):
        bans = []
        if e.get("enforce"):
            bans.append((e["enforce"]["tool"], e["enforce"]["pattern"]))
        else:
            for s in sentences(e["text"]):
                bans += parse_bans(s, root, allow_bare_paths=True)
        for tool, pat in bans:
            rules.append({"key": e["id"], "tool": tool, "pattern": pat, "text": e["text"], "source": "memory",
                          "entry": e})
    return rules


def _rel(path, root):
    if not path:
        return ""
    p = os.path.normpath(path if os.path.isabs(path) else os.path.join(root, path))
    return os.path.relpath(p, root)


def _glob_match(rel, pat):
    pat = pat.lstrip("./") if pat.startswith("./") else pat
    return fnmatch.fnmatch(rel, pat) or (pat.endswith("/**") and (rel == pat[:-3] or rel.startswith(pat[:-2])))


def violations(tool_name, tool_input, root, rules):
    """Rules this tool call breaks."""
    hits = []
    if tool_name in ("Edit", "Write", "MultiEdit", "NotebookEdit"):
        rel = _rel(tool_input.get("file_path") or tool_input.get("notebook_path"), root)
        for r in rules:
            if r["tool"] == "edit" and _glob_match(rel, r["pattern"]):
                hits.append(r)
    elif tool_name == "Bash":
        cmd = tool_input.get("command") or ""
        if NSIT_CMD.search(" " + cmd):
            return []  # our own memory command quotes rules; it never breaks them
        for r in rules:
            if r["tool"] == "bash":
                try:
                    if re.search(r["pattern"], cmd):
                        hits.append(r)
                except re.error:
                    continue
            elif r["tool"] == "edit" and BASH_WRITE.search(cmd):
                for tok in re.findall(r"[A-Za-z0-9_./\-]+", cmd):
                    if "/" in tok or "." in tok:
                        if _glob_match(_rel(tok, root), r["pattern"]):
                            hits.append(r)
                            break
    return hits


def describe(r):
    if r["source"] == "CLAUDE.md":
        return "the project rule in CLAUDE.md: \"%s\"" % r["text"]
    e = r["entry"]
    bits = ["the project rule [%s]: \"%s\"" % (e["id"], e["text"])]
    meta = ", ".join(x for x in (e.get("who"), e.get("when")) if x)
    if meta:
        bits.append("(set by %s)" % meta)
    if e.get("why"):
        bits.append("Why: %s." % e["why"].rstrip("."))
    return " ".join(bits)


def how_to_lift(r):
    if r["source"] == "CLAUDE.md":
        return "If the person really wants this, the rule in CLAUDE.md has to change first: ask them."
    return "If the rule no longer applies, ask the person; they can end it with `nsit retire %s`." % r["key"]


def decide(tool_name, tool_input, root, data):
    """Returns (decision, message, keys) with decision in {None, 'remind', 'deny'}. Updates counts in data."""
    rules = store_rules(root, data) + claude_md_rules(root)
    hits = violations(tool_name, tool_input, root, rules)
    if not hits:
        return None, None, []
    counts = data.setdefault("violations", {})
    seen, deny, msgs = set(), False, []
    for r in hits:
        if r["key"] in seen:
            continue
        seen.add(r["key"])
        n = counts.get(r["key"], {}).get("count", 0)
        if n >= 1:
            deny = True
            msgs.append("Blocked by never-say-it-twice: this breaks %s It has been broken %d time%s before, so it is "
                        "now enforced. Follow the rule instead. %s" % (describe(r), n, "" if n == 1 else "s", how_to_lift(r)))
        else:
            msgs.append("never-say-it-twice: that action broke %s This is the first time; if it happens again it will be "
                        "blocked. Check with the person before going against this rule again." % describe(r))
        counts[r["key"]] = {"count": n + 1, "last": store.today(), "text": r["text"][:200]}
    return ("deny" if deny else "remind"), "\n".join(msgs), list(seen)
