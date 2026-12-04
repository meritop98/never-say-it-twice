"""Secret filter. Every byte the plugin keeps passes through here first.

redact(text, project) -> (clean_text, finding_names)
scan(text, project)   -> finding names still present (empty = clean)
ensure_clean(text, project) raises SecretError if scan finds anything. Writers call it after redact(), and
refuse to write on any error: the filter fails closed.

Three kinds of detection:
1. Known token shapes (provider keys, private keys, JWTs, URL credentials, Bearer tokens).
2. Context: `NAME=value` / `password: value` where NAME looks secret, and high-entropy strings near a
   secret word, and long mixed-case random blobs on their own.
3. The project's own .env* values, read at check time and never stored.
Finding names never include the matched value.
"""
import math
import os
import re

REDACTED = "[REDACTED]"


class SecretError(Exception):
    pass


# 1. Known shapes. The first ones mirror the starter repo's ./check.
SHAPES = [
    ("private key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)", re.S)),
    ("anthropic/openai key", re.compile(r"sk-(?:ant-)?[A-Za-z0-9_-]{20,}")),
    ("github token", re.compile(r"(?:ghp|gho|ghs|ghu|ghr)_[A-Za-z0-9]{30,}")),
    ("github token", re.compile(r"github_pat_[A-Za-z0-9_]{30,}")),
    ("npm token", re.compile(r"npm_[A-Za-z0-9]{30,}")),
    ("aws key", re.compile(r"(?:AKIA|ASIA)[0-9A-Z]{16}")),
    ("slack token", re.compile(r"xox[abprs]-[A-Za-z0-9-]{10,}")),
    ("slack webhook", re.compile(r"hooks\.slack\.com/services/[A-Za-z0-9/_-]+")),
    ("stripe key", re.compile(r"(?:sk|rk|pk|whsec)_(?:live|test)_[A-Za-z0-9]{10,}")),
    ("google api key", re.compile(r"AIza[0-9A-Za-z_-]{35}")),
    ("jwt", re.compile(r"eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}")),
    ("bearer token", re.compile(r"(?<=[Bb]earer )[A-Za-z0-9._~+/-]{20,}=*")),
    ("url credentials", re.compile(r"(?<=://)[^/\s:@]+:[^/\s@]+(?=@)")),
]

SECRET_NAME = r"[A-Za-z0-9_.-]*(?:secret|token|passw(?:or)?d|passwd|pwd|api[_-]?key|access[_-]?key|private[_-]?key|credential|auth[_-]?key|client[_-]?secret)[A-Za-z0-9_.-]*"
# 2a. NAME=value, NAME: value, "NAME": "value"
ASSIGN = re.compile(r"(?i)\b(" + SECRET_NAME + r")(['\"]?\s*[:=]\s*['\"]?)([^\s'\",;]{6,})")
# 2b. a secret word, a few filler characters on the same line, then a long candidate
NEAR = re.compile(r"(?i)\b(?:api[_ -]?key|key|token|secret|password|passwd|pwd|credential|auth)\w*\b[^\n]{0,25}?([A-Za-z0-9+/_\-!@#$%^&*.~]{16,})")
# 2c. a long blob with upper, lower and digits (hex hashes and UUIDs have no upper case, so they pass)
BLOB = re.compile(r"(?<![A-Za-z0-9+/_-])[A-Za-z0-9+/_-]{32,}={0,2}(?![A-Za-z0-9+/_-])")

PLACEHOLDER = re.compile(r"(?i)^(?:\$|<|\[REDACTED|\{\{|%|changeme|change_me|xxx+|your[_-]|example|placeholder|dummy|none|null|true|false|os\.environ|os\.getenv|process\.env|env\(|getenv|config\.|settings\.)")
ENV_SECRET_KEY = re.compile(r"(?i)secret|token|pass|pwd|key|auth|credential|private|cert|salt|signature|dsn")
ENV_FILE = re.compile(r"^\.env(?:\..+)?$")
SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", "dist", "build", ".tox", ".mypy_cache"}


def _entropy(s):
    counts = {}
    for c in s:
        counts[c] = counts.get(c, 0) + 1
    return -sum(n / len(s) * math.log2(n / len(s)) for n in counts.values())


def _looks_random(s, min_entropy=3.3):
    return (any(c.isdigit() for c in s) and any(c.isalpha() for c in s)
            and _entropy(s) >= min_entropy and not PLACEHOLDER.match(s) and "/" not in s.strip("/"))


def _is_blob(s):
    return (any(c.isupper() for c in s) and any(c.islower() for c in s) and any(c.isdigit() for c in s)
            and _entropy(s) >= 4.0)


def env_values(project):
    """Values from the project's .env* files (to depth 3) that could be secrets. Raises SecretError if an
    env file exists but can't be read, so callers refuse to write instead of writing blind."""
    vals = set()
    if not project or not os.path.isdir(project):
        return vals
    base_depth = project.rstrip(os.sep).count(os.sep)
    for root, dirs, files in os.walk(project):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and root.count(os.sep) - base_depth < 3]
        for fn in files:
            if not ENV_FILE.match(fn):
                continue
            p = os.path.join(root, fn)
            if not os.path.isfile(p):
                continue
            try:
                with open(p, encoding="utf-8", errors="replace") as f:
                    lines = f.read().splitlines()
            except OSError:
                raise SecretError("cannot read env file %s" % os.path.relpath(p, project))
            for line in lines:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, val = line.split("=", 1)
                key = key.replace("export ", "").strip()
                val = val.strip().strip("'\"")
                if not val or PLACEHOLDER.match(val):
                    continue
                if ENV_SECRET_KEY.search(key) and len(val) >= 4:
                    vals.add(val)
                elif len(val) >= 8 and any(c.isdigit() for c in val) and any(c.isalpha() for c in val):
                    vals.add(val)
    return vals


def _apply(text, project):
    found = []

    for name, rx in SHAPES:
        def sub(m, name=name):
            found.append(name)
            return REDACTED
        text = rx.sub(sub, text)

    def sub_assign(m):
        val = m.group(3)
        if PLACEHOLDER.match(val):
            return m.group(0)
        found.append("secret assignment")
        return m.group(1) + m.group(2) + REDACTED
    text = ASSIGN.sub(sub_assign, text)

    def sub_near(m):
        cand = m.group(1)
        if not _looks_random(cand):
            return m.group(0)
        found.append("high-entropy value near a secret word")
        return m.group(0)[: m.start(1) - m.start(0)] + REDACTED
    text = NEAR.sub(sub_near, text)

    def sub_blob(m):
        if not _is_blob(m.group(0)):
            return m.group(0)
        found.append("random-looking blob")
        return REDACTED
    text = BLOB.sub(sub_blob, text)

    for val in sorted(env_values(project), key=len, reverse=True):
        if val in text:
            found.append(".env value")
            text = text.replace(val, REDACTED)
    return text, found


def redact(text, project=None):
    """Returns (clean_text, finding_names). Raises SecretError if the check itself can't be completed."""
    if text is None:
        return text, []
    if not isinstance(text, str):
        raise SecretError("refusing to check a non-text value")
    return _apply(text, project)


def scan(text, project=None):
    """Finding names for anything secret-like still in text (empty list = clean)."""
    return _apply(text, project)[1] if text else []


def ensure_clean(text, project=None):
    found = scan(text, project)
    if found:
        raise SecretError("refusing to write: text still looks like it holds a secret (%s)" % ", ".join(sorted(set(found))))
