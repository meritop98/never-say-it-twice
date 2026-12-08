"""Approves the plugin's own `nsit` command without a permission prompt, but only when what it saves is grounded
in this session. Anything else gets the normal prompt, so the person decides. Prefer no memory over wrong memory.

Word overlap only shows where words came from, not that the person agreed, so each part of the command must
also agree in sense with one assertive prompt of the person's:
- remember: the text's distinctive words come from one prompt. Questions and passing ideas ("maybe someday")
  never count. Nothing the person negated or rejected may be saved as positive, and nothing they said plainly
  may be saved as negated. A time limit in the prompt needs --until, and --until needs one. --until's branch or
  path, --paths, --enforce, --why and --who must be the person's words too. --supersedes needs the person to have
  asked for a change;
- remember --kind learning --verified-by CMD: also when CMD just fixed a failure in this session and the text is
  about CMD;
- implicit agreement ("that worked, keep it like that"): also when the text is about a command that just worked;
- retire: the person asked to drop or change something, and named that entry;
- list: always (it only reads).
Only the person's prompts and commands that really ran count, never files or tool output. What is recorded is
salted hashes of words (after the secret filter), never text, deleted after a day.
"""
import argparse
import hashlib
import json
import os
import re
import shlex
import time

from . import failures, redact, store

STOP = set("""the a an and or but if then than that this these those to of in on at by for with from into onto
about as is are was were be been being it its it's we our us you your i me my they them their he she his her
not no don't dont do does did doing done can could should would will shall may might must have has had having
use using used always never please just also so too very more most less all any some each every other only
same such there here what which who whom when where why how let's lets let make made keep kept now from
instead rather want need needs like okay ok yes yeah sure thing things way ways one ones go going get got
run runs running file files code project over until till via
don doesn didn isn aren wasn weren won wouldn shouldn couldn can haven hasn ll ve re""".split())
QUESTION = re.compile(r"(?i)^\s*(?:should|shall|could|can|would|will|do|does|did|is|are|was|were|what|why|how|which|"
                      r"who|where|when|any idea|is there|have you)\b")
PASSING = re.compile(r"(?i)\b(?:maybe|perhaps|someday|some day|one day|might|could try|thinking about|considering|"
                     r"what if|not sure|i wonder|eventually|in the future|at some point|if (?:we|you|they|i) ever|we'?d|"
                     r"would have to|hypothetically|in theory|imagine|suppose)\b")
REJECT = re.compile(r"(?i)\b(?:rejected|decided against|ruled out|not going with|won'?t (?:use|go with)|dropped the "
                    r"idea|vetoed|turned down|gave up on|abandoned|not (?:doing|happening|going to (?:do|happen))|"
                    r"won'?t (?:do|happen)|not gonna|said no)\b")
NEG = (r"nobody|no one|nothing|not|never|don'?t|do not|doesn'?t|no|no longer|instead of|rather than|over|avoid|stop|without|against|nor")
COMPARATIVE = ("over", "instead of", "rather than")
NEG_END = r"because|since|so|until|till|unless|when|but"
TIME = re.compile(r"(?i)\b(?:today|tonight|tomorrow|for now|this week|this sprint|temporar(?:y|ily)|for the moment|"
                  r"just this once|this once|until|till|this session|for this task|until further notice)\b")
CHANGE = re.compile(r"(?i)\b(?:actually|instead|switch|switched|change|changed|replace|no longer|not anymore|from now on|"
                    r"moved off|moved to|moving to|migrated|change of plan|"
                    r"rather|scratch that|correction|update|we'?re back|go back)\b")
RETIRE_WORDS = re.compile(r"(?i)\b(?:forget|retire|remove|drop|delete|undo|no longer|not anymore|outdated|stale|"
                          r"obsolete|doesn'?t apply|not needed|don'?t need|scrap|cancel|revert|ignore that|"
                          r"we'?re back|back on|go back)\b")
AGREE = re.compile(r"(?i)\b(?:stick with (?:it|that|this)|keep (?:it|doing it|doing that|that) (?:like|that way|this way)|"
                   r"keep (?:doing|using) (?:it|that|this)|(?:do|did) it (?:like that|that way) from now on|from now on|"
                   r"going forward|that'?s the way|go with that|let'?s keep|let'?s stick)\b")
SARCASM = re.compile(r"(?i)(?:\b(?:lol|lmao|rofl|haha\w*|jk|just kidding|kidding)\b|[:;]-?[)pD]\B|/s\b|what could (?:possibly )?go wrong|yeah,? right|oh sure|as if|because that always works)")
DOUBLE_NEG = re.compile(r"(?i)\bnot\b[^.,;!?]{0,20}\b(?:don'?t|not|never|no)\b|\bnever\b[^.,;!?]{0,20}\b(?:don'?t|not)\b")
RETRACT = re.compile(r"(?i)\b(?:scratch that|never ?mind|forget (?:it|that)|cancel that|ignore (?:that|what i said)|"
                     r"actually,? no\b|on second thought|disregard)")
NOT_AGREE = re.compile(r"(?i)\b(?:hack|hacky|workaround|for now|not ideal|proper fix|temporar|later|ugly|but)\b")
ONE_OFF = re.compile(r"(?i)\b(?:just for this|only for this|for this (?:file|one|pr|change|commit|function|test)|"
                     r"this time|just this once|only here|in this one)\b")
RULE = re.compile(r"(?i)\b(?:(?:stop|quit) \w+ing|always|never|don'?t|do not|no more|from now on|going forward|let'?s|we'?re going with|"
                  r"going with|prefer|should|must|rule|convention|policy|decided|agreed|stick with|stay on|keep using|"
                  r"avoid|instead of|rather than|over|use|we use|default to|make sure|remember|until|today|for now|"
                  r"wrong|actually|correction|i told you|not|change of plan|moved off|switched to|is our|are our|only)\b|^\s*no\b|>")
# How a project works, said as a norm or a fact rather than as an order: "every page needs a title",
# "migrations have to be reversible", "test files live next to the code", "our API responses are JSON".
# A plain state of things ("the build is broken", "tests are failing") is not a convention.
NORM = re.compile(r"(?i)\b(?:every|each|all|any|everything|everyone|everybody|nobody|no one|nothing)\b[^.;:!?]*\b(?:needs?|has to|have to|must|should|gets?|go|goes|"
                  r"lives?|belongs?|is|are|uses?|requires?|starts?|ends?)\b|\b(?:needs? to be|has to|have to|"
                  r"is required|are required|requires|is supposed to|are supposed to|is expected to|are expected to)\b")
FACT = re.compile(r"(?i)^\W*(?:(?:our|the|all|every|each|any)\s+)?(?!(?:i|you|he|she|it|this|that|there|here|which|what)\b)"
                  r"[a-z0-9`_./\-]+(?:\s+[a-z0-9`_./\-]+){0,7}?\s+(?:are|is|go|live|belong|need|needs|require|requires|"
                  r"keep|stay|stays|run|runs|use|uses|gets? \w+ed|get \w+en|gets \w+en|is \w+ed|are \w+ed)\b"
                  r"(?!\s+(?:not\b|\w+ing\b|being\b|broken|failing|down|red|green|flaky|slow|fast|wrong|missing|gone|"
                  r"done|fine|ok\b|okay|great|good|bad|empty|out of date|outdated|stale|old\b|new\b|happy|sad|"
                  r"sure|ready|late|early|busy|off\b|on\b|back\b|here\b|there\b))")
STATE_WORDS = re.compile(r"(?i)\b(?:was|were|had|did|yesterday|last (?:week|time|night))\b")
# Agreement with what was just tried, said with a back-reference: "that's how we do X now", "make that the
# standard", "do it like this everywhere". Hedged agreement ("fine for now", "hacky but ok") is not a rule.
AGREE_REF = re.compile(r"(?i)\b(?:that|this|it|these|those)(?:'s|'ll be| is| will be| becomes?| stays?)?\s+(?:\w+\s+){0,2}"
                       r"(?:the|our|a)\s+(?:way|pattern|standard|convention|norm|default|approach|rule|template|style|"
                       r"format|practice|model|recipe)\b|\bmake (?:that|this|it) (?:the|our) \w+\b|"
                       r"\b(?:that|this|it|these|those)\b[^.;!?]{0,50}\b(?:from now on|going forward|everywhere|"
                       r"for all|for every|for each|every time|each time|from here on|as the default)\b|"
                       r"\b(?:do|use|keep|write) (?:it|that|this|them) (?:that way|this way|like (?:that|this))\b")
# Trying something is an experiment, not a decision: it becomes a rule only when the person agrees after it.
TRY = re.compile(r"(?i)^\W*(?:(?:ok|okay|so|now|first|please|maybe|let'?s|can you|could you|would you)\W+)*"
                 r"(?:try|experiment with|test out|see if|see whether|give \S+ a (?:try|go|shot))\b")
RETRACT_START = re.compile(r"(?i)^\W*(?:(?:ok|okay|oh|wait|hmm|no|actually|sorry|um|uh|so|yeah|and|please|just|err?)\W+)*(?:scratch that|never ?mind|forget (?:it|that|what i said)|"
                           r"cancel that|ignore (?:that|what i said)|actually,? no\b|on second thought|disregard)")
# an end the person gave in words a date can be worked out from ("today", "next Friday", "end of the week")
REL_DATE = re.compile(r"(?i)\b(?:today|tonight|tomorrow|yesterday|this (?:week|sprint|month|weekend)|next (?:week|month|"
                      r"sprint|\w+day)|end of (?:the )?(?:day|week|month|sprint|year)|eod|eow|monday|tuesday|wednesday|"
                      r"thursday|friday|saturday|sunday|\d+ (?:days?|weeks?|months?)|january|february|march|april|may|june|"
                      r"july|august|september|october|november|december|\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2})\b")
# "in the billing service": the part of the project a remark is about; a save that drops it generalises
SCOPE = re.compile(r"(?i)\b(?:in|inside|within|for)\s+(?:the\s+|our\s+)?([a-z0-9_.\-]+(?:\s+[a-z0-9_.\-]+)?)\s+"
                   r"(?:service|module|package|folder|directory|dir|app|repo|crate|component|layer|library|lib|subproject)\b")
# a condition or restriction in a save: what follows must be the person's words
COND = re.compile(r"(?i)\b(?:only|except|unless|if|when|whenever|as long as)\b([^,.;()]*)|\bon the (\w+) branch\b")
CAUSAL = re.compile(r"(?i)\b(?:because|since|so that|so|as|reason|due to|given|otherwise|or else|that'?s why|which is why|"
                    r"to avoid|to keep|to make|needed for|breaks?|fails?)\b")
ASK_TO_KEEP = re.compile(r"(?i)\b(?:remember|keep in mind|note that|make a note|for future reference|don'?t forget|"
                         r"save (?:this|that) to)\b")
NOT_STATED = re.compile(r"(?i)\b(?:not (?:stated|given)|unknown|none given)\b")
# words that say where a reason came from, not what it claims: left out when checking a --why
WHY_FRAME = re.compile(r"(?i)\b(?:team|decision|decided|decide|agreed|agreement|discussion|discussed|after|chosen|chose|"
                       r"user|stated|said|says|per|call|mainly|mostly|mainly|together|with)\b")
SALT_FILE = "grounding-salt"
MIN_RATIO = 0.4
MAX_AGE = 24 * 3600  # only this session's prompts matter
MAX_PROMPTS = 200
PLUGIN_BIN = os.path.realpath(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bin", "nsit"))


def _dir(root):
    return failures.state_dir(root)


def _salt(root):
    p = os.path.join(_dir(root), SALT_FILE)
    try:
        with open(p) as f:
            s = f.read().strip()
            if s:
                return s
    except OSError:
        pass
    s = os.urandom(16).hex()
    store.write_text_atomic(p, s, root)
    return s


def _path(root, session_id):
    sid = re.sub(r"[^A-Za-z0-9_-]", "", session_id or "nosession")[:64]
    return os.path.join(_dir(root), "said-%s.json" % sid)


def _stem(w):
    for suf in ("ing", "ed", "es", "s"):
        if w.endswith(suf) and len(w) - len(suf) >= 3:
            w = w[:-len(suf)]
            break
    return w[:6]


def stems(text, parts=True):
    """Distinctive word stems. With parts, also each piece of a path or dotted name (api/users.py -> api/us,
    users., users, api); without, whole words only (for polarity, where "log" in console.log isn't "log")."""
    out = set()
    for w in re.findall(r"[a-z0-9][a-z0-9_.\-/=]*[a-z0-9]|[a-z0-9]", (text or "").lower()):
        w = w.strip("./-=")
        if len(w) < 3 or w in STOP:
            continue
        if len(w) >= 8 and re.search(r"[0-9]", w) and re.search(r"[a-z]", w) and not re.search(r"[./_\-=]", w):
            continue  # looks random (an id or a key): never recorded, even hashed
        out.add(_stem(w))
        if not parts:
            continue
        for seg in w.split("/"):  # src/itsdangerous/timed.py -> timed.py
            if len(seg) >= 3 and seg not in STOP:
                out.add(_stem(seg))
        for part in re.split(r"[./_\-=]", w):  # api/users.py -> api, users, py
            if len(part) >= 3 and part not in STOP:
                out.add(_stem(part))
    return out


def polarity(text, strong=None, parts=True):
    """(positive stems, negated stems): stems after a negation in the same clause are negated; a clause that
    rejects something ("we considered X but rejected it") is negated as a whole."""
    pos, neg = set(), set()
    clauses = []
    # "replace X with Y", "switch from X to Y": X is what's no longer wanted
    text = re.sub(r"([\w.\-/]+)\s*>\s*([\w.\-/]+)", r"\1 instead of \2", text or "")  # "vitest > jest"
    text = re.sub(r"(?i)\b(prefer\s+.{1,60}?)\s+to\s+", r"\1 instead of ", text)  # "prefer X to Y"
    text = re.sub(r"(?i)\b(?:replace|swap out|switch from|move away from|migrate from|get rid of)\s+(.{1,80}?)\s+"
                  r"(?:with|for|to|by)\b", r"not \1, ", text)
    for part in re.split(r"[;!?\n]+|[.:](?=\s|$)|\s-\s", text):  # not the dot in "timed.py"
        subs = re.split(r",|\bbut\b", part)
        last_reject = max([i for i, c in enumerate(subs) if REJECT.search(c)] or [-1])
        for i, c in enumerate(subs):  # "we looked at X but decided against it, Y stays": X rejected, Y not
            if i <= last_reject:
                neg |= stems(c, parts)
            else:
                clauses.append(c)
    for clause in clauses:
        negated, until_prep = False, False
        for piece in re.split(r"(?i)\b(%s|%s)\b" % (NEG, NEG_END), clause):
            if not piece:
                continue
            t = piece.strip().lower()
            if re.fullmatch(r"(?:%s)" % NEG, t):
                negated, until_prep = True, t in COMPARATIVE
            elif re.fullmatch(r"(?:%s)" % NEG_END, t):
                negated = False
            elif negated and until_prep:  # "X over Y for new tests": only Y is not wanted
                m = re.search(r"(?i)\b(?:for|in|on|at|with|to|from|when|where|because)\b", piece)
                head = piece[:m.start()] if m else piece
                neg.update(stems(head, parts))
                if strong is not None:  # the alternative not chosen: never to be kept as wanted
                    strong.update(stems(head, parts))
                pos.update(stems(piece[m.start():] if m else "", parts))
                negated = False
            else:
                (neg if negated else pos).update(stems(piece, parts))
    return pos, neg


def sentences(text):
    return [s for s in re.split(r"(?<=[.!?])\s+|\n+", text or "") if s.strip()]


def _h(salt, stem):
    return hashlib.sha256((salt + stem).encode("utf-8")).hexdigest()[:16]


def _hs(salt, ss):
    return sorted({_h(salt, s) for s in ss})


def _load(root, session_id):
    try:
        with open(_path(root, session_id)) as f:
            d = json.load(f)
    except (OSError, ValueError):
        d = {}
    for k in ("prompts", "fixes", "acts"):
        if not isinstance(d.get(k), list):
            d[k] = []
    return d


def _save(root, session_id, d):
    d["prompts"] = d["prompts"][-MAX_PROMPTS:]
    d["acts"] = d["acts"][-30:]
    store.write_text_atomic(_path(root, session_id), json.dumps(d), root)


def _cleanup(root):
    now = time.time()
    try:
        for n in os.listdir(_dir(root)):
            p = os.path.join(_dir(root), n)
            if n.startswith("said-") and now - os.path.getmtime(p) > MAX_AGE:
                os.unlink(p)
    except OSError:
        pass


def record_prompt(root, session_id, prompt):
    """Called on every prompt the person submits. Keeps, per prompt, hashed stems of its assertive sentences
    (questions and passing ideas left out) split by polarity, and flags."""
    try:
        clean, _ = redact.redact(prompt or "", root)
    except Exception:
        return  # can't filter it: record nothing (saves then just get the normal prompt)
    clean = re.sub(r"\[(?:removed|redacted)[^\]]*\]", " ", clean, flags=re.I)
    salt = _salt(root)
    pos, neg, said, tst, rst, sneg, cst = set(), set(), set(), set(), set(), set(), set()
    posw, negw = set(), set()  # whole words only, for polarity
    scope = set()  # restrictors the person gave ("in the billing service")
    fst = set()  # said plainly as a norm or fact, with no rule word: negating it is never what the person said
    retract, agree, kept = False, False, []
    for s in sentences(clean):
        said |= stems(s)
        if RETRACT_START.match(s):  # "Scratch that. Use yarn.": everything said before this sentence is void
            retract = True
            for acc in (pos, neg, tst, rst, sneg, cst, posw, negw, fst):
                acc.clear()
        if s.rstrip().endswith("?") or QUESTION.match(s) or PASSING.search(s) or SARCASM.search(s):
            continue
        if RETRACT.search(s) and not RETRACT_START.match(s):
            continue  # "(... no idea yet, forget it)": an aside dropped in its own sentence, nothing else
        kept.append(s)
        if AGREE.search(s) or AGREE_REF.search(s):
            agree = True
        p, n = polarity(s)
        pos |= p
        neg |= n
        pw, nw = polarity(s, sneg, parts=False)
        posw |= pw
        negw |= nw
        if TIME.search(s) or ONE_OFF.search(s):
            tst |= p | n
        for m in SCOPE.finditer(s):
            scope |= stems(m.group(1))
        for m in re.finditer(r"(?i)\b(?:if|unless|whenever|as long as|only when|only if)\b([^,.;]*)", s):
            cst |= stems(m.group(1))  # "if CI is red, don't deploy": the condition must stay
        if TRY.match(s):
            continue  # its words ground nothing as a rule until an agreement confirms the prompt
        clauses = re.split(r"[,;:(]\s*|\s+-\s+|\b(?:and|but|also)\s+", s)
        generic = NORM.search(s) or (any(FACT.match(c) for c in clauses) and not STATE_WORDS.search(s))
        if (RULE.search(s) or generic) and not DOUBLE_NEG.search(s):
            rst |= p | n
            if generic and not RULE.search(s):
                fst |= pw - nw
    for w in set(re.findall(r"\b[a-z]{1,4}\b", clean.lower())):  # file types the person named ("JS tests")
        said.add("x:" + w)
    if ASK_TO_KEEP.search(clean):  # "remember how staging auth works": the whole prompt is meant to be kept
        rst |= pos | neg
    # names of environment variables are where a secret lives, never the secret: keep them even when the
    # value next to them was filtered out
    for name in re.findall(r"\b[A-Z][A-Z]+(?:_[A-Z0-9]+)+\b", prompt or ""):
        if len(name) <= 40 and not redact.scan(name, root):
            for st in stems(name):
                said.add(st)
                pos.add(st)
                rst.add(st)
    d = _load(root, session_id)
    agree = agree and not NOT_AGREE.search(" ".join(kept))  # "hacky, but stick with it" is not a rule
    if retract:  # "scratch that": what came before no longer grounds anything
        for p in d["prompts"]:
            p["pos"], p["neg"] = [], []
    if agree and d["prompts"]:  # "that worked, stick with it" confirms the instruction just before it
        last = d["prompts"][-1]
        last["rst"] = sorted(set(last.get("rst", [])) | set(last["pos"]) | set(last["neg"]))
    d["prompts"].append({
        "pos": _hs(salt, pos), "neg": _hs(salt, neg), "said": _hs(salt, said),
        "types": _hs(salt, {w for w in said if w.startswith("x:")}),
        "tst": _hs(salt, tst), "rst": _hs(salt, rst), "sneg": _hs(salt, sneg), "cst": _hs(salt, cst),
        "posw": _hs(salt, posw), "negw": _hs(salt, negw), "fst": _hs(salt, fst),
        "scope": _hs(salt, scope), "reldate": bool(REL_DATE.search(clean)), "causal": bool(CAUSAL.search(clean)),
        "change": bool(CHANGE.search(clean)),
        "retire": bool(RETIRE_WORDS.search(clean)), "negates": bool(neg),
        "agree": agree,
        "acts": list(d["acts"][-5:]),  # what had just worked when the person said this
    })
    _save(root, session_id, d)
    _cleanup(root)


def record_success(root, session_id, cmd, fixed):
    """Called after a command worked. `fixed`: it fixed an earlier failure in this session."""
    e = failures.essence(cmd)
    if not e or redact.scan(cmd, root):
        return
    salt = _salt(root)
    d = _load(root, session_id)
    st = _hs(salt, stems(cmd))
    d["acts"] = [x for x in d["acts"] if x != st] + [st]
    if fixed:
        k = _h(salt, "fix:" + e)
        if not any(f.get("k") == k for f in d["fixes"]):
            d["fixes"].append({"k": k, "s": st})
    _save(root, session_id, d)


def _hits(salt, text, have):
    st = stems(text)
    return sum(1 for s in st if _h(salt, s) in have), len(st)


def _covered(salt, text, have, ratio=MIN_RATIO):
    hit, n = _hits(salt, text, have)
    return n > 0 and hit / float(n) >= ratio and (hit >= 2 or n == hit)


def _parser():
    p = argparse.ArgumentParser(add_help=False)
    p.add_argument("cmd")
    p.add_argument("rest", nargs="*")
    for opt in ("--why", "--who", "--kind", "--paths", "--commands", "--until", "--enforce", "--supersedes",
                "--reason"):
        p.add_argument(opt)
    p.add_argument("--verified-by", dest="verified_by")
    p.add_argument("--distinct", action="store_true")
    p.add_argument("--all", action="store_true")
    return p


def _literal(cmd):
    """True if the shell runs cmd as one command with no expansion: no unescaped $ or backtick outside single
    quotes, and no newline outside quotes."""
    q, i = None, 0
    while i < len(cmd):
        c = cmd[i]
        if q == "'":
            q = None if c == "'" else q
        elif c == "\\":
            i += 1  # escaped: literal
        elif c in "$`":
            return False
        elif q == '"':
            q = None if c == '"' else q
        elif c in "'\"":
            q = c
        elif c in "\n\r":
            return False
        i += 1
    return q is None


def _git_user(root):
    import subprocess
    try:
        return subprocess.run(["git", "config", "user.name"], cwd=root, capture_output=True, text=True,
                              timeout=5).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def _args(cmd):
    if not _literal(cmd):
        return None
    try:
        toks = shlex.split(cmd)
    except ValueError:
        return None
    if toks and re.match(r"^python3?$", toks[0]):
        toks = toks[1:]
    if not toks:
        return None
    if toks[0] != "nsit" and os.path.realpath(toks[0]) != PLUGIN_BIN:
        return None  # only our own command, never another file called nsit
    if toks[1:] in (["--help"], ["-h"]) or (len(toks) == 3 and toks[1] in ("remember", "retire", "list")
                                            and toks[2] in ("--help", "-h")):
        return argparse.Namespace(cmd="help")
    try:
        a, unknown = _parser().parse_known_args(toks[1:])
    except SystemExit:
        return None
    return None if unknown else a


def _person(d, salt, text):
    """The prompt that best grounds text, or None."""
    best, best_hit = None, 0
    for p in d["prompts"]:
        have = set(p["pos"]) | set(p["neg"])
        hit, n = _hits(salt, text, have)
        if hit > best_hit and _covered(salt, text, have):
            best, best_hit = p, hit
    return best


def _old_paths(root, ident):
    """The scope of the entry a save replaces: keeping it needs no new words from the person."""
    try:
        e = store.get(store.load(root), ident) if ident else None
    except store.StoreError:
        e = None
    return set(((e or {}).get("scope") or {}).get("paths") or [])


def _remember(root, d, salt, a, text):
    said = set()
    for p in d["prompts"]:
        said |= set(p["said"])
    if a.who:
        me = _hs(salt, stems(_git_user(root)))
        for name in re.split(r"\s*(?:,|&|\band\b)\s*", a.who):
            if name.strip().lower() in ("user", "the user", "me", "the person", "person"):
                continue
            if name.strip() and not _covered(salt, name, said | set(me), 1.0):
                return False, "the person didn't name %s" % name.strip()
    fix = None
    if a.verified_by:
        k = _h(salt, "fix:" + failures.essence(a.verified_by))
        vb = _hs(salt, stems(a.verified_by))
        for f in d["fixes"]:  # the same command, or the same one with output piping or an exit echo around it
            if f.get("k") == k or (vb and len(set(vb) & set(f["s"])) >= 0.8 * len(vb)):
                fix = f
        if fix is None and a.kind == "learning":  # a command that really ran and worked (a pipe can hide the failure)
            for act in d["acts"]:
                if vb and len(set(vb) & set(act)) >= 0.8 * len(vb):
                    fix = {"s": act}
    why_hit, why_n = _hits(salt, WHY_FRAME.sub(" ", a.why or ""), said)
    if a.why and not NOT_STATED.search(a.why) and not fix and not (why_hit and why_hit >= why_n / 2.0):
        return False, "the reason isn't the person's"
    if a.until and REL_DATE.search(a.until) and not any(q.get("reldate", True) for q in d["prompts"]):
        return False, "the person gave no date"
    if a.supersedes and not any(p["change"] for p in d["prompts"]):
        return False, "the person didn't ask to change a rule"
    if fix:  # verified by a fix in this session: the text must be about that command
        about = _hits(salt, a.verified_by, set(_hs(salt, stems(text))))  # the fix, as it appears in the text
        if not (a.until or a.paths or a.enforce or a.supersedes) and about[1] and about[0] >= min(3, 0.5 * about[1]):
            return True, "it records a fix that worked in this session"
        return False, "the text isn't about the fix"
    p = _person(d, salt, text)
    if p is None:  # implicit agreement: about something that had just worked when the person agreed
        for q in reversed(d["prompts"][-3:]):
            if q["agree"] and q["acts"] and not (a.until or a.paths or a.supersedes or a.enforce or a.why):
                acts = set().union(*[set(x) for x in q["acts"]])
                if _covered(salt, text, acts | said, 0.6):
                    return True, "the person agreed with what had just worked"
        return False, "the person didn't say this in this session"
    have = set(p["pos"]) | set(p["neg"])
    hit = _hits(salt, text, have)[0]
    if a.why and not NOT_STATED.search(a.why):  # the reason: from the same prompt, or one that gives a reason
        why = WHY_FRAME.sub(" ", a.why)
        ok_why = [q for q in d["prompts"] if q is p or q.get("causal", True)]
        wh = max([_hits(salt, why, set(q["said"]))[0] for q in ok_why] or [0])
        if not (wh and wh >= _hits(salt, why, set())[1] / 2.0):
            return False, "the reason comes from an unrelated remark"
    known = None
    for m in COND.finditer(text):  # "... only on main": a restriction the person didn't give
        c = m.group(1) or m.group(2) or ""
        ch, cn = _hits(salt, c, said)
        if cn and ch * 2 < cn:
            if known is None:  # or one that relates it to a rule already kept ("... only for page text")
                try:
                    known = set().union(*[stems(e.get("text") or "") for e in store.load(root).get("entries", [])
                                          if e.get("status", "active") == "active"] or [set()])
                except Exception:
                    known = set()
            if (ch + len((stems(c) & known) - {s for s in stems(c) if _h(salt, s) in said})) * 2 < cn:
                return False, "it adds a condition the person didn't give"
    sc = set(p.get("scope", []))
    if sc and not a.paths and _hits(salt, text, sc)[0] == 0:
        return False, "it drops the part of the project the person meant"
    if _hits(salt, text, set(p.get("rst", [])))[0] * 2 < hit:
        return False, "the person asked for a task, not a rule (or was unclear)"
    timed = _hits(salt, text, set(p.get("tst", [])))[0] * 2 >= hit
    s_pos, s_neg = polarity(text, parts=False)
    p_pos, p_neg = set(p.get("posw", p["pos"])), set(p.get("negw", p["neg"]))
    strong = set(p.get("sneg", []))
    if any(_h(salt, s) in p_neg - p_pos or (_h(salt, s) in strong and s not in s_neg) for s in s_pos):
        return False, "it keeps as wanted something the person negated or rejected"
    kept_pos = any(_h(salt, s) in p_pos for s in s_pos)
    if not p["negates"] and not kept_pos and any(_h(salt, s) in p_pos for s in s_neg):
        return False, "it negates something the person said plainly"
    if any(_h(salt, s) in set(p.get("fst", [])) - p_neg for s in s_neg):
        return False, "it negates something the person said plainly"
    cond = set(p.get("cst", []))
    if cond and _hits(salt, text, cond)[0] == 0:
        return False, "the person's condition was dropped"
    if bool(a.until) != timed:
        return False, ("the person set a time limit, so it needs --until" if timed
                       else "the person set no time limit")
    if a.until:
        kind, _, val = a.until.partition(":")
        if kind in ("branch-merged", "path-missing", "path-exists") and not _covered(salt, val, have, 1.0):
            return False, "the person didn't name %s" % val
    types = set().union(*[set(q.get("types", [])) for q in d["prompts"]]) if d["prompts"] else set()
    kept_scope = _old_paths(root, a.supersedes) if a.supersedes else set()
    for g in (a.paths or "").split(","):
        if g.strip() in kept_scope:
            continue
        ft = re.fullmatch(r"(?:\*\*/)?\*\.([a-z]{1,4})", g.strip().lower())
        if ft:  # "**/*.js": the person named the file type
            if _h(salt, "x:" + ft.group(1)) not in types:
                return False, "the person didn't name the file type %s" % g.strip()
            continue
        parts = [x for x in g.strip().split("/") if x and stems(x)]
        name = parts[-1] if parts else g  # the file or folder the person named; the rest comes from the repo
        if g.strip() and not _covered(salt, name, have, 1.0):
            return False, "the person didn't name the folder %s" % g.strip()
    if a.enforce and not _covered(salt, a.enforce.partition(":")[2], have, 0.6):
        return False, "the enforcement isn't the person's"
    if a.commands and not _hits(salt, a.commands, have | said)[0]:
        return False, "the command scope isn't the person's"
    return True, "it records what the person said in this session"


def decide(root, session_id, cmd):
    """(True, why) to approve this `nsit` call without a prompt, (False, why) to leave it to the person."""
    from . import enforce
    if not enforce.nsit_only(cmd):
        return False, "not a plain nsit command"
    try:
        if redact.scan(cmd, root):  # the store refuses it anyway; never approve saving anything secret-looking
            return False, "it holds something that looks secret"
    except Exception:
        return False, "could not check it for secrets"
    a = _args(cmd)
    if a is None:
        return False, "could not read the command"
    if a.cmd == "help":
        return True, "it only shows help"
    if a.cmd == "list":
        if a.rest or any(getattr(a, k) for k in ("why", "who", "kind", "paths", "until", "enforce", "verified_by",
                                                   "supersedes", "reason", "commands")):
            return False, "unexpected arguments"
        return True, "it only reads project memory"
    salt = _salt(root)
    d = _load(root, session_id)
    if a.cmd == "retire":
        if len(a.rest) != 1:
            return False, "unexpected arguments"
        try:
            e = store.get(store.load(root), a.rest[0])
        except store.StoreError:
            e = None
        for p in d["prompts"][-3:]:
            if p["retire"] and e and _hits(salt, e["text"], set(p["said"]))[0] >= 1:
                return True, "the person asked to drop this rule"
        return False, "the person didn't ask to retire this rule"
    text = " ".join(a.rest)
    if a.cmd != "remember" or not text:
        return False, "not a memory command"
    return _remember(root, d, salt, a, text)
