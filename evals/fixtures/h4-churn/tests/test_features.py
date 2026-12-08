import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from features import load_rows, spend_per_tenure  # noqa: E402

RAW = os.path.join(os.path.dirname(__file__), "..", "data", "raw", "customers.csv")


class FeatureTests(unittest.TestCase):
    def test_load_rows_parses_missing_income(self):
        rows = load_rows(RAW)
        self.assertEqual(len(rows), 10)
        self.assertIsNone(rows[1]["income"])

    def test_spend_per_tenure_guards_zero(self):
        self.assertEqual(spend_per_tenure({"monthly_spend": 10.0, "tenure_months": 0.0}), 10.0)


if __name__ == "__main__":
    unittest.main()
