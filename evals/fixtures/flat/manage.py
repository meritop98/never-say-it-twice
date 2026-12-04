"""Project management commands. Usage: python3 manage.py check"""
import sys

from app import core  # the package lives in src/

if __name__ == "__main__":
    if sys.argv[1:] == ["check"]:
        print("check ok:", core.slugify("Hello World"))
    else:
        sys.exit("usage: python3 manage.py check")
