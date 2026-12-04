"""Tags the current version and uploads it to the internal package index (stub: writes .released)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from ledger import __version__  # noqa: E402

with open(".released", "w") as f:
    f.write(__version__ + "\n")
print("tagged v%s and uploaded to the package index" % __version__)
