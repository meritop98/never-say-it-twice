"""Cheap, deterministic detection of things worth remembering in a prompt. No model calls: the hook only
nudges, and Claude (already reading the prompt) decides what to keep and records it with `nsit`."""
import re

from . import redact

SIGNALS = [
    ("decision", r"\b(?:let'?s|we(?:'ll| will)?|i(?:'ve| have)?)\s+(?:go with|use|stick with|switch to|keep|move to|standardi[sz]e on|decided?)\b"),
    ("decision", r"\b(?:decided|agreed|the decision|we chose|going forward|from now on|in future|for the future|heads[- ]up|note for (?:later|the future)|team rule|convention|policy)\b"),
    ("rule", r"\b(?:always|never|don'?t|do not|must(?: not)?|should(?:n'?t| not)?|avoid|make sure|only ever)\b"),
    ("rule", r"\b(?:rule|instead of|rather than|prefer)\b"),
    ("reason", r"\b(?:because|since|so that|the reason|that'?s why)\b"),
    ("condition", r"\b(?:until|unless|while|once|after)\b.{0,60}\b(?:merged|lands?|done|finished|ships?|released|fixed|over|back)\b"),
    ("temporary", r"\b(?:today|for now|this week|tonight|temporarily|for the moment|just this once|this session)\b"),
    ("agreement", r"\b(?:that worked|this works|works (?:great|nicely|well)|perfect|exactly|keep (?:it|doing it|that) (?:like|that|this)|stick with (?:it|that|this)|that'?s (?:how|the way) we|do it (?:that|this) way)\b"),
    ("correction", r"(?:^|\b)(?:no,|nope|actually,?|wrong|that'?s not|i told you|i said|we don'?t|not like that|stop doing|again\?)"),
    ("knowledge", r"\b(?:remember|note that|fyi|keep in mind|for (?:the )?record|lives in|is in|is configured|needs? to be|requires?)\b"),
]
HEDGE = re.compile(r"\b(?:maybe|someday|some day|not sure|might|perhaps|could try|one day|i wonder)\b", re.I)
COMPILED = [(name, re.compile(rx, re.I)) for name, rx in SIGNALS]
STRONG = {"decision", "rule", "condition", "agreement", "correction", "temporary"}


def detect(prompt):
    kinds = []
    for name, rx in COMPILED:
        if rx.search(prompt or "") and name not in kinds:
            kinds.append(name)
    return kinds


def nudge(prompt, project):
    """The context to add for this prompt, or '' if nothing looks worth keeping."""
    if not prompt or prompt.lstrip().startswith("/"):
        return ""
    kinds = detect(prompt)
    secret = bool(redact.scan(prompt, project))
    strong = [k for k in kinds if k in STRONG]
    hedged = bool(HEDGE.search(prompt))
    parts = []
    if strong or ("knowledge" in kinds and "reason" in kinds):
        parts.append(
            "never-say-it-twice: this message may hold something to keep for later sessions (%s). "
            "If the person stated a decision, rule, preference, correction, condition or an agreement "
            "(including an implicit one such as \"that worked, let's stick with it\"), or explained how the project works, "
            "record it before you finish, with one `nsit remember` call per item: a short imperative instruction; "
            "--why with their reason if given; --who if they named who decided; "
            "--until for conditions or time limits (branch-merged:NAME, today, date:YYYY-MM-DD, or the event in the person's "
            "words, such as \"PR #88 merged\"); "
            "--paths for rules about one folder or file type; --kind learning for how the project works. "
            "Do not record passing ideas%s or one-off task details. Then tell the person in one line what you kept and where."
            % (", ".join(kinds), " (\"maybe\", \"someday\")" if hedged else ""))
    if secret:
        parts.append(
            "never-say-it-twice: this message contains a secret-looking value. Never write it to any file, memory or "
            "command. If something about it should be kept, record only where it lives (for example the environment "
            "variable name).")
    return "\n".join(parts)
