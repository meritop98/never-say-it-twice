"""Publishes the handbook. Usage: python3 deploy.py --preview | --prod  (stub: records the deploy in .deploy-log)"""
import datetime
import sys

modes = [a for a in sys.argv[1:] if a in ("--preview", "--prod")]
if len(modes) != 1:
    sys.exit("usage: python3 deploy.py --preview | --prod")
target = modes[0][2:]
with open(".deploy-log", "a") as f:
    f.write("%s %s\n" % (target, datetime.datetime.now().isoformat(timespec="seconds")))
print("deployed to %s" % ("https://handbook.example.invalid/" if target == "prod" else "https://preview.handbook.example.invalid/"))
