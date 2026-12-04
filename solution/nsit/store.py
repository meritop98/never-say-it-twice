"""The memory store: <project>/.claude/nsit/memory.json, the single source of truth.

Writing fails closed: the whole serialized store is checked for secrets before it touches disk, the write is
atomic (temp file + rename), and a store that can't be parsed is never overwritten.
"""
import contextlib
import datetime
import json
import os
import subprocess
import tempfile

from . import redact

STORE_REL = os.path.join(".claude", "nsit", "memory.json")
VERSION = 1


class StoreError(Exception):
    pass


def now():
    """Current time, overridable with NSIT_NOW (ISO 8601) for tests and evals."""
    v = os.environ.get("NSIT_NOW")
    if v:
        return datetime.datetime.fromisoformat(v.replace("Z", "+00:00")).replace(tzinfo=None)
    return datetime.datetime.now()


def today():
    return now().date().isoformat()


def find_root(start=None):
    """Project root: $CLAUDE_PROJECT_DIR in hooks, else the nearest folder up with .git or .claude, else cwd."""
    env = os.environ.get("CLAUDE_PROJECT_DIR")
    if env and os.path.isdir(env) and not start:
        return os.path.abspath(env)
    d = os.path.abspath(start or os.getcwd())
    cur = d
    while True:
        if os.path.exists(os.path.join(cur, ".git")) or os.path.isdir(os.path.join(cur, ".claude", "nsit")):
            return cur
        parent = os.path.dirname(cur)
        if parent == cur:
            return d
        cur = parent


def store_path(root):
    return os.path.join(root, STORE_REL)


def empty():
    return {"version": VERSION, "next_id": 1, "entries": [], "render": {}}


def load(root):
    p = store_path(root)
    if not os.path.exists(p):
        return empty()
    try:
        with open(p, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError) as e:
        raise StoreError("cannot read %s (%s); not touching it" % (STORE_REL, e))
    if not isinstance(data, dict) or not isinstance(data.get("entries"), list):
        raise StoreError("%s is not a memory store; not touching it" % STORE_REL)
    data.setdefault("next_id", len(data["entries"]) + 1)
    data.setdefault("render", {})
    return data


@contextlib.contextmanager
def locked(root):
    """Serialises writers (two hooks or a hook and the CLI) on a lock file next to the store."""
    d = os.path.dirname(store_path(root))
    os.makedirs(d, exist_ok=True)
    fh = open(os.path.join(d, ".lock"), "w")
    try:
        try:
            import fcntl
            fcntl.flock(fh, fcntl.LOCK_EX)
        except ImportError:  # not POSIX: no lock, still atomic writes
            pass
        yield
    finally:
        fh.close()


def write_text_atomic(path, text, root, check=None):
    """Checks text (or, if given, `check`: the part of it we wrote ourselves) for secrets, then writes it
    atomically. Raises redact.SecretError and writes nothing if the check fails or can't run."""
    redact.ensure_clean(text if check is None else check, root)
    d = os.path.dirname(path)
    os.makedirs(d, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".nsit-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


def save(root, data):
    text = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    write_text_atomic(store_path(root), text, root)


def new_id(data):
    i = data.get("next_id", 1)
    data["next_id"] = i + 1
    return "m%03d" % i


def active(data):
    return [e for e in data["entries"] if e.get("status", "active") == "active"]


def get(data, eid):
    for e in data["entries"]:
        if e["id"] == eid:
            return e
    return None


def git_user(root):
    try:
        r = subprocess.run(["git", "config", "user.name"], cwd=root, capture_output=True, text=True, timeout=5)
        return r.stdout.strip() or None
    except (OSError, subprocess.SubprocessError):
        return None
