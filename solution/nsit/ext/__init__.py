"""Optional extensions to never-say-it-twice. All are off unless enabled per project with `nsit-ext enable NAME`.

The core never imports this package. Extensions run from their own hook entry point (hooks/ext.py) and their
own command (bin/nsit-ext); with none enabled, that entry point exits before importing anything, so the core
behaves exactly as without them.

Files:
- .claude/nsit/extensions.json   which extensions are on, and the checks backing rules (shared with the team;
                                 secret-checked on every write, like the store)
- .claude/nsit/.state/           this machine only, never committed: rule usage
- ~/.config/nsit/                this machine only, outside every project: approved check commands, keyed with
                                 a random secret that never leaves the machine (so an approval file copied
                                 into a repository approves nothing anywhere else)
"""
import hashlib
import hmac
import json
import os

from .. import store

NAMES = ("checks", "replay", "repeated", "unused")
CONFIG_REL = os.path.join(".claude", "nsit", "extensions.json")
STATE_REL = os.path.join(".claude", "nsit", ".state")
GITIGNORE = ".session\n.lock\n.state/\n.gitignore\n"  # same content the core writes at session start


class ExtError(Exception):
    pass


def config_path(root):
    return os.path.join(root, CONFIG_REL)


def load(root):
    p = config_path(root)
    if not os.path.exists(p):
        return {"enabled": [], "checks": []}
    try:
        with open(p, encoding="utf-8") as f:
            cfg = json.load(f)
    except (OSError, ValueError) as e:
        raise ExtError("cannot read %s (%s); not touching it" % (CONFIG_REL, e))
    if not isinstance(cfg, dict):
        raise ExtError("%s is not an extensions file; not touching it" % CONFIG_REL)
    cfg.setdefault("enabled", [])
    cfg.setdefault("checks", [])
    return cfg


def save(root, cfg):
    """Fails closed like the store: secret-checked, atomic."""
    store.write_text_atomic(config_path(root), json.dumps(cfg, indent=2, ensure_ascii=False) + "\n", root)


def enabled(root, name, cfg=None):
    try:
        cfg = cfg if cfg is not None else load(root)
    except ExtError:
        return False
    return name in (cfg.get("enabled") or [])


def state_dir(root):
    """Local, untracked state. Makes sure .claude/nsit/.gitignore keeps it out of git."""
    d = os.path.join(root, STATE_REL)
    os.makedirs(d, exist_ok=True)
    gi = os.path.join(root, ".claude", "nsit", ".gitignore")
    if not os.path.exists(gi):
        store.write_text_atomic(gi, GITIGNORE, root)
    return d


def load_state(root, name, default):
    try:
        with open(os.path.join(root, STATE_REL, name), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def save_state(root, name, data):
    store.write_text_atomic(os.path.join(state_dir(root), name), json.dumps(data, indent=1, sort_keys=True) + "\n", root)


def config_dir():
    """Per-user, outside any project ($NSIT_CONFIG_DIR, else $XDG_CONFIG_HOME/nsit, else ~/.config/nsit)."""
    d = os.environ.get("NSIT_CONFIG_DIR") or os.path.join(
        os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "nsit")
    os.makedirs(d, mode=0o700, exist_ok=True)
    return d


def machine_key():
    p = os.path.join(config_dir(), "machine.key")
    try:
        with open(p) as f:
            k = f.read().strip()
        if len(k) >= 32:
            return k.encode()
    except OSError:
        pass
    k = os.urandom(32).hex()
    fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(k)
    return k.encode()


def mac(material):
    return hmac.new(machine_key(), json.dumps(material, sort_keys=True).encode("utf-8"), hashlib.sha256).hexdigest()


def load_user_state(name, default):
    try:
        with open(os.path.join(config_dir(), name), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def save_user_state(name, data):
    d = config_dir()
    tmp = os.path.join(d, ".%s.tmp" % name)
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1, sort_keys=True)
    os.replace(tmp, os.path.join(d, name))
