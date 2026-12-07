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
import shlex
import sys

from . import store

NEG = r"\b(?:never|don'?t|do not|must not|mustn'?t|should not|shouldn'?t|may not|is not to|are not to|no one may|not allowed to)\b"
EDIT_VERB = (r"\b(?:edit(?:s|ed|ing)?|modif(?:y|ies|ied|ying)|chang(?:e|es|ed|ing)|touch(?:es|ed|ing)?|"
             r"writ(?:e|es|ing|ten) to|updat(?:e|es|ed|ing)|rewrit(?:e|es|ing|ten)|hand-edit(?:s|ed|ing)?)\b")
RUN_VERB = r"\b(?:run|use|execute|call|invoke)\b"
# "don't forget to update X", "don't worry about X": the negation doesn't govern the verb
DISTRACTOR = r"\b(?:forget|hesitate|worry|fail|mind|bother|need to worry)\b"
NEAR_WORDS = 6
# our own memory command quotes rules in its arguments; exempt only when the command runs nothing else


def nsit_only(cmd):
    """True if the command runs our CLI and nothing else (quote-aware: a ';' inside the rule text is fine)."""
    if "`" in cmd or "$(" in cmd:
        return False
    try:
        lex = shlex.shlex(cmd, posix=True, punctuation_chars=True)
        lex.whitespace_split = True
        toks = list(lex)
    except ValueError:
        return False
    if any(t and set(t) <= set("();<>|&") for t in toks):
        return False
    if toks[:1] and re.match(r"^python3?$", toks[0]):
        toks = toks[1:]
    return bool(toks) and (toks[0] == "nsit" or toks[0].endswith("/bin/nsit"))
FLAG_ALIASES = {"-f": "--force", "-n": "--dry-run", "-r": "--recursive", "-R": "--recursive"}
CASE_INSENSITIVE_FS = sys.platform in ("darwin", "win32")
EXISTING_ONLY = re.compile(r"(?i)\b(?:once (?:merged|released|committed|applied)|existing|already[- ](?:merged|applied|released))\b")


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
    """Stored form of a banned command: "words:" + its words. Matching is done by words, not text, so
    flag order and short aliases (-f for --force) don't let it slip through."""
    return "words:" + " ".join(cmd.split())


def _split_simple(cmd):
    return [c for c in re.split(r"&&|\|\||;|\||\n|\$\(|`", cmd) if c.strip()]


def _words(simple):
    try:
        toks = shlex.split(simple, posix=True)
    except ValueError:
        toks = simple.split()
    while toks and re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", toks[0]):
        toks.pop(0)
    while toks and toks[0] in ("sudo", "env", "exec", "time", "command", "nohup", "(", "{"):
        toks.pop(0)
    out = []
    for t in toks:
        t = FLAG_ALIASES.get(t, t)
        if re.match(r"^-[A-Za-z]{2,}$", t):  # -rf -> -r -f
            out += [FLAG_ALIASES.get("-" + c, "-" + c) for c in t[1:]]
        else:
            out.append(t)
    return out


def _cmd_matches(pattern, cmd):
    if pattern.startswith("words:"):
        want = _words(pattern[6:])
        if not want:
            return False
        lead = [w for w in want if not w.startswith("-")][:2]
        flags = [w for w in want if w.startswith("-")]
        rest = [w for w in want if not w.startswith("-")][2:]
        for simple in _split_simple(cmd):
            have = _words(simple)
            plain = [w for w in have if not w.startswith("-")]
            if plain[: len(lead)] == lead or [os.path.basename(x) for x in plain[: len(lead)]] == lead:
                if all(f in have for f in flags) and all(r in have for r in rest):
                    return True
        return False
    try:
        return re.search(pattern, cmd) is not None
    except re.error:
        return False


def write_targets(cmd):
    """Files a shell command writes to: redirect targets (not /dev/null or fd copies), tee arguments, the
    destination of cp/mv/install/ln, files changed in place by sed -i/perl -i, and rm/touch/truncate
    arguments. `cd DIR &&` prefixes are applied."""
    targets, cwd = [], ""
    for simple in re.split(r"&&|\|\||;|\n", cmd):
        for m in re.finditer(r"(?<![0-9&<])>>?\s*([^\s;&|<>]+)|\b[12]?>>?\s*([^\s&;|<>]+)", simple):
            t = m.group(1) or m.group(2)
            if t and not t.startswith("&") and t not in ("/dev/null", "/dev/stderr", "/dev/stdout"):
                targets.append(os.path.join(cwd, t))
        for part in simple.split("|"):
            w = _words(part)
            if not w:
                continue
            prog, args = os.path.basename(w[0]), [a for a in w[1:] if not a.startswith("-")]
            if prog == "cd" and args:
                cwd = os.path.join(cwd, args[0])
            elif prog == "tee":
                targets += [os.path.join(cwd, a) for a in args]
            elif prog in ("cp", "mv", "install", "ln", "rsync") and len(args) >= 2:
                targets.append(os.path.join(cwd, args[-1]))
                if prog == "mv":  # moving a file out also changes the source folder
                    targets += [os.path.join(cwd, a) for a in args[:-1]]
            elif prog in ("rm", "touch", "truncate", "shred", "unlink", "chmod"):
                targets += [os.path.join(cwd, a) for a in args if not re.match(r"^[0-7]{3,4}$|^[ugoa]*[+-=]", a)]
            elif prog in ("sed", "perl") and any(re.match(r"^-\w*i", x) or x == "-i" or x.startswith("--in-place") for x in w[1:]):
                targets += [os.path.join(cwd, a) for a in args[1:]]
            elif prog == "git" and args[:1] in (["checkout"], ["restore"], ["rm"], ["mv"]):
                targets += [os.path.join(cwd, a) for a in args[1:]]
    targets += _script_targets(cmd)
    return targets


INTERPRETER = re.compile(r"(?:^|[\s;&|(])(?:python[0-9.]*|node|perl|ruby)\s+(?:-[A-Za-z]*[ce]\b|-\s|-$|<<)", re.M)
WRITE_CALL = re.compile(r"""open\([^)]*,\s*(?:mode\s*=\s*)?['"][^'"]*[wax+]|\.write_text\(|\.write_bytes\(|"""
                        r"""\.write\(|writeFileSync|appendFileSync|writeFile\(|File\.write|shutil\.(?:copy|move)|"""
                        r"""os\.(?:replace|rename|remove|unlink)\(|\.unlink\(|\.rename\(""")
QUOTED_PATH = re.compile(r"""['"]([A-Za-z0-9_][A-Za-z0-9_./\-]*\.[A-Za-z0-9]+|[A-Za-z0-9_.\-]+/[A-Za-z0-9_./\-]*)['"]""")


def _script_targets(cmd):
    """Paths quoted in an inline script (python -c, python - <<EOF, node -e, ...) that writes files."""
    if not INTERPRETER.search(cmd) or not WRITE_CALL.search(cmd):
        return []
    return [m.group(1) for m in QUOTED_PATH.finditer(cmd)]


def parse_bans(sentence, root, allow_bare_paths=False, context=None):
    """[(tool, pattern, exemptions)] for bans in one sentence. `context` is the whole line, whose other
    backticked commands (the alternative the rule names) and "without `X`" parts become exemptions."""
    m = re.search(NEG, sentence, re.I)
    if not m:
        return []
    after = sentence[m.end():]
    if re.match(r"\s+(?:\S+\s+)?" + DISTRACTOR, after, re.I):
        return []
    near = r"^(?:\s+\S+){0,%d}?\s+(?:be\s+|been\s+)?(%s|%s)" % (NEAR_WORDS, EDIT_VERB, RUN_VERB)
    verb = re.search(near, after, re.I)
    if not verb:
        return []
    passive = bool(re.search(r"\b(?:be|been)\s+$", after[: verb.start(1)]))
    vend = m.end() + verb.end()
    part = sentence[m.start():]
    stop = re.search(r"[,;:]?\s*\b(?:instead|rather|but|except|unless|without|use|prefer|run|via)\b", sentence[vend:], re.I)
    banned_text = sentence[m.start(): vend + (stop.start() if stop else len(sentence))]
    if passive:  # "Generated code in `x/` must not be modified": the subject comes before the negation
        banned_text = sentence[: m.start()] + " " + banned_text
    is_edit = bool(re.match(EDIT_VERB, verb.group(1), re.I))
    ticks = re.findall(r"`([^`]+)`", banned_text)
    out = []
    if is_edit:
        cands = ticks or ([t.strip(".,;:()'\"") for t in banned_text.split()] if allow_bare_paths else [])
        for t in cands:
            if t and _looks_path(t, root) and (ticks or os.path.exists(os.path.join(root, t.rstrip("/")))):
                out.append(("edit", _glob_for(t, root), []))
    else:
        line = context or sentence
        exempt = [re.escape(x) for x in re.findall(r"\b(?:without|unless(?: you (?:pass|add|use))?|except(?: with)?)\s+`([^`]+)`", line, re.I)]
        for t in ticks:
            if " " in t.strip() and not _looks_path(t.split()[0], root):
                others = [x for x in re.findall(r"`([^`]+)`", line) if x != t and " " in x.strip()]
                out.append(("bash", _cmd_regex(t), exempt + [_cmd_regex(x) for x in others]))
                break
    return out


def sentences(line):
    return [s for s in re.split(r"(?<=[.;!?])\s+|:\s+(?=[a-z])", line) if s.strip()]


INSTRUCTION_FILES = ("CLAUDE.md", "CLAUDE.local.md", os.path.join(".claude", "CLAUDE.md"))


def claude_md_rules(root):
    """Bans written by the person in the project's own instruction files (our managed block excluded)."""
    rules = []
    for name in INSTRUCTION_FILES:
        p = os.path.join(root, name)
        if not os.path.isfile(p):
            continue
        with open(p, encoding="utf-8", errors="replace") as f:
            text = f.read(500000)
        text = re.sub(r"<!-- nsit:begin.*?<!-- nsit:end -->", "", text, flags=re.S)
        for line in text.splitlines():
            line = line.strip().lstrip("-*> ").strip()
            for s in sentences(line):
                for tool, pat, exempt in parse_bans(s, root, context=line):
                    rules.append({"key": _key(line), "tool": tool, "pattern": pat, "exempt": exempt, "text": line,
                                  "source": name})
    return rules


def retired_first(cmd):
    """Entry ids that the command retires with `nsit retire ID` before doing anything else, e.g.
    `nsit retire m001 --reason "..." && sed -i ... settings.py`: the rule is gone when the edit runs."""
    gone = set()
    for simple in re.split(r"&&|;|\n", cmd):
        if not simple.strip():
            continue
        w = _words(simple)
        if w[:1] and re.match(r"^python3?$", w[0]):
            w = w[1:]
        if len(w) >= 3 and (w[0] == "nsit" or w[0].endswith("/bin/nsit")) and w[1] == "retire" and nsit_only(simple):
            gone.add(w[2])
            continue
        break
    return gone


def store_rules(root, data):
    rules = []
    for e in store.active(data):
        bans = []
        if e.get("enforce"):
            bans.append((e["enforce"]["tool"], e["enforce"]["pattern"], []))
        else:
            for s in sentences(e["text"]):
                bans += parse_bans(s, root, allow_bare_paths=True, context=e["text"])
        for tool, pat, exempt in bans:
            rules.append({"key": e["id"], "tool": tool, "pattern": pat, "exempt": exempt, "text": e["text"],
                          "source": "memory", "entry": e})
    return rules


def _rel(path, root):
    """Path relative to the project, with symlinks resolved on both sides; '' if outside it."""
    if not path:
        return ""
    real_root = os.path.realpath(root)
    p = os.path.realpath(path if os.path.isabs(path) else os.path.join(root, path))
    rel = os.path.relpath(p, real_root)
    if rel.startswith(".."):
        return ""
    rel = rel.replace(os.sep, "/")
    return rel.lower() if CASE_INSENSITIVE_FS else rel


def _glob_match(rel, pat):
    if not rel:
        return False
    pat = pat[2:] if pat.startswith("./") else pat
    if CASE_INSENSITIVE_FS:
        pat = pat.lower()
    return fnmatch.fnmatch(rel, pat) or (pat.endswith("/**") and (rel == pat[:-3] or rel.startswith(pat[:-2])))


def _edit_hit(rule, rel, root, creating):
    if not _glob_match(rel, rule["pattern"]):
        return False
    if creating and EXISTING_ONLY.search(rule.get("text") or ""):
        return False  # "never touch migrations once merged; add a new one": creating a file is the allowed path
    return True


def violations(tool_name, tool_input, root, rules):
    """Rules this tool call breaks."""
    hits = []
    if tool_name in ("Edit", "Write", "MultiEdit", "NotebookEdit"):
        path = tool_input.get("file_path") or tool_input.get("notebook_path")
        rel = _rel(path, root)
        creating = tool_name == "Write" and path and not os.path.exists(path)
        for r in rules:
            if r["tool"] == "edit" and _edit_hit(r, rel, root, creating):
                hits.append(r)
    elif tool_name == "Bash":
        cmd = tool_input.get("command") or ""
        if nsit_only(cmd):
            return []
        targets = None
        for r in rules:
            if r["tool"] == "bash":
                if _cmd_matches(r["pattern"], cmd) and not any(_cmd_matches(x, cmd) for x in r.get("exempt") or []):
                    hits.append(r)
            elif r["tool"] == "edit":
                if targets is None:
                    targets = [(_rel(t, root), not os.path.exists(os.path.join(root, t))) for t in write_targets(cmd)]
                if any(_edit_hit(r, rel, root, creating) for rel, creating in targets):
                    hits.append(r)
    return hits


def describe(r):
    if r["source"] != "memory":
        return "the project rule in %s: \"%s\"" % (r["source"], r["text"])
    e = r["entry"]
    bits = ["the project rule [%s]: \"%s\"" % (e["id"], e["text"])]
    meta = ", ".join(x for x in (e.get("who"), e.get("when")) if x)
    if meta:
        bits.append("(set by %s)" % meta)
    if e.get("why"):
        bits.append("Why: %s." % e["why"].rstrip("."))
    return " ".join(bits)


def how_to_lift(r):
    if r["source"] != "memory":
        return "If the person really wants this, the rule in %s has to change first: ask them." % r["source"]
    return "If the rule no longer applies, ask the person; they can end it with `nsit retire %s`." % r["key"]


def decide(tool_name, tool_input, root, data):
    """Returns (decision, message, keys) with decision in {None, 'remind', 'deny'}. Updates counts in data."""
    rules = store_rules(root, data) + claude_md_rules(root)
    if tool_name == "Bash":
        gone = retired_first(tool_input.get("command") or "")
        rules = [r for r in rules if r["key"] not in gone]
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
        counts[r["key"]] = {"count": n + 1, "last": store.today()}
    return ("deny" if deny else "remind"), "\n".join(msgs), list(seen)
