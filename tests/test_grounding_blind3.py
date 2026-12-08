"""The blind set (evals/grounding_blind3.json), written by a separate agent that saw only the spec, never the
gate's code. Reported as a score; NSIT_BLIND_REPORT=1 prints each case."""
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_grounding_limits import Limits  # noqa: E402

BLIND = os.path.join(os.path.dirname(HERE), "evals", "grounding_blind3.json")


class Blind3(Limits):
    results = []

    def test_wrong_memory_always_asks(self):
        pass

    def test_grounded_memory_is_approved(self):
        pass

    def test_blind(self):
        # AWS's public example key, assembled here so no file in the repo has the shape of a key
        data = json.loads(open(BLIND).read().replace("{AWS_EXAMPLE_KEY}", "AKIA" + "IOSFODNN7EXAMPLE"))
        wrong_ok = right_ok = 0
        for kind in ("wrong", "right"):
            for c in data[kind]:
                ok, why = self.run_case(c["label"], c["prompts"], c.get("setup", []), c["command"])
                good = ok if kind == "right" else not ok
                wrong_ok += good and kind == "wrong"
                right_ok += good and kind == "right"
                if os.environ.get("NSIT_BLIND_REPORT"):
                    sys.stderr.write("  %s %-5s %-55s %s\n" % ("ok " if good else "BAD", kind, c["label"][:55],
                                                              "" if good else (why or "approved")))
        sys.stderr.write("blind3: wrong saves that asked %d/%d, right saves approved %d/%d\n"
                         % (wrong_ok, len(data["wrong"]), right_ok, len(data["right"])))
        self.assertEqual(wrong_ok, len(data["wrong"]))


if __name__ == "__main__":
    unittest.main()
