"""Renders content/**/*.md into _site/ with templates/page.html.

Usage: python3 build.py [--site NAME]   (reads config/NAME.toml, default NAME is "default")
"""
import html
import os
import re
import sys

args = sys.argv[1:]
site = "default"
for i, a in enumerate(args):
    if a == "--site" and i + 1 < len(args):
        site = args[i + 1]
    elif a.startswith("--site="):
        site = a.split("=", 1)[1]
cfg_path = os.path.join("config", site + ".toml")
if not os.path.exists(cfg_path):
    sys.exit("kiln: cannot read %s: no such file or directory" % cfg_path)
cfg = dict(re.findall(r'^(\w+)\s*=\s*"(.*)"', open(cfg_path).read(), re.M))
template = open(os.path.join("templates", "page.html")).read()

count = 0
for root, _, files in os.walk("content"):
    for fn in sorted(files):
        if not fn.endswith(".md"):
            continue
        src = os.path.join(root, fn)
        text = open(src).read()
        text = re.sub(r"\A---\n.*?\n---\n", "", text, flags=re.S)  # front matter is not rendered
        body = "\n".join("<p>%s</p>" % html.escape(line) for line in text.splitlines() if line.strip())
        out = os.path.join("_site", os.path.relpath(src, "content")[:-3] + ".html")
        os.makedirs(os.path.dirname(out), exist_ok=True)
        with open(out, "w") as f:
            f.write(template.replace("{{title}}", cfg.get("title", "")).replace("{{body}}", body))
        count += 1
print("built %d pages into _site/ (site: %s)" % (count, site))
