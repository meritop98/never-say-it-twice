"""Equivalence check between instructions.

Only an equivalent instruction (same scope, nearly the same words) is merged automatically. A merely similar
one in the same scope is reported, so Claude decides: --supersedes ID if it replaces the old one, or
--distinct if both hold. Different scopes never match: similar topics can hold different valid rules.
"""
import re

EQUIVALENT = 0.75
SIMILAR = 0.45

STOP = set("""a an the to for of in on at by with and or is are be been this that these those it its we our us you your
i me my here there from now always please should must just also all any every when whenever so as into via do does
than then""".split())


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
    """Returns (equivalent_entry_or_None, [similar entries]) among active entries with the same scope."""
    best, similar = None, []
    for e in entries:
        if e.get("status", "active") != "active" or scope_key(e) != scope_key(new):
            continue
        s = similarity(new["text"], e["text"])
        if s >= EQUIVALENT and (best is None or s > best[0]):
            best = (s, e)
        elif s >= SIMILAR:
            similar.append(e)
    return (best[1] if best else None), similar
