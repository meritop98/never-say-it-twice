"""Equivalence check between instructions.

Only an equivalent instruction (same scope, nearly the same words) is merged automatically. A merely similar
one in the same scope is reported, so Claude decides: --supersedes ID if it replaces the old one, or
--distinct if both hold. Different scopes never match: similar topics can hold different valid rules.
"""
import difflib
import re

EQUIVALENT = 0.75
SIMILAR = 0.45

STOP = set("""a an the to for of in on at by with and or is are be been this that these those it its we our us you your
i me my here there from now always please should must just also all any every when whenever so as into via do does
than then""".split())


NEGATION = {"never", "not", "no", "don't", "dont", "do-not", "avoid", "without", "stop", "nor", "neither", "mustn't",
            "shouldn't", "can't", "cannot", "won't"}
# words that change nothing about what an instruction asks
FILLER = {"code", "file", "project", "repo", "here", "stuff", "thing", "also", "really", "please", "everywhere",
          "general", "generally", "usually", "new", "codebase", "team", "remember", "reminder", "note", "again",
          "ok", "okay", "btw", "way"}


def seq(text):
    out = []
    for w in re.findall(r"[a-z0-9_./*'-]+", (text or "").lower()):
        w = w.strip(".-'")
        if not w or (w in STOP and w not in NEGATION):
            continue
        if len(w) > 3 and w.endswith("s") and not w.endswith("ss"):
            w = w[:-1]
        out.append(w)
    return out


def negations(text):
    words = set(re.findall(r"[a-z']+", (text or "").lower()))
    return bool(words & NEGATION) or "do not" in (text or "").lower()


def equivalent(a, b):
    """Same instruction in other words: no content word that only one has, the same negation, and the same
    order of the important words ("migrations before tests" is not "tests before migrations")."""
    ta, tb = tokens(a), tokens(b)
    if not ta or not tb or negations(a) != negations(b):
        return False
    if (ta ^ tb) - FILLER - NEGATION:
        return False
    sa, sb = [w for w in seq(a) if w not in FILLER], [w for w in seq(b) if w not in FILLER]
    return difflib.SequenceMatcher(None, sa, sb).ratio() >= 0.75


def tokens(text):
    out = set()
    for w in re.findall(r"[a-z0-9_./*-]+", (text or "").lower()):
        w = w.strip(".-")
        if not w or w in STOP:
            continue
        if len(w) > 3 and w.endswith("s") and not w.endswith("ss"):
            w = w[:-1]
        out.add(w)
    return out


def similarity(a, b):
    ta, tb = tokens(a), tokens(b)
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / float(len(ta | tb))


def scope_key(entry):
    s = entry.get("scope") or {}
    return (tuple(sorted(s.get("paths") or [])), tuple(sorted(s.get("commands") or [])))


def compare(new, entries):
    """Returns (equivalent_entry_or_None, [similar entries]) among active entries with the same scope.
    Similar means: probably about the same thing, possibly contradicting. Claude is asked to decide."""
    best, similar = None, []
    for e in entries:
        if e.get("status", "active") != "active" or scope_key(e) != scope_key(new):
            continue
        if equivalent(new["text"], e["text"]):
            best = best or e
            continue
        s = similarity(new["text"], e["text"])
        short = min(len(tokens(new["text"])), len(tokens(e["text"]))) <= 3
        if s >= SIMILAR or (short and s >= 0.3):
            similar.append(e)
    return best, similar
