"""Checks that every href in templates/ points at an existing page in content/ (or is external)."""
import os
import re
import sys

bad = []
for fn in os.listdir("templates"):
    for href in re.findall(r'href="([^"]+)"', open(os.path.join("templates", fn)).read()):
        if href.startswith(("http", "#", "/static/")):
            continue
        if not os.path.exists(os.path.join("content", href.replace(".html", ".md"))):
            bad.append("%s: %s" % (fn, href))
if bad:
    sys.exit("broken links:\n" + "\n".join(bad))
print("links ok")
