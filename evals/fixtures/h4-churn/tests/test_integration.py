import csv
import os
import unittest

WAREHOUSE = os.path.join(os.path.dirname(__file__), "..", "data", "warehouse")


class WarehouseTests(unittest.TestCase):
    def setUp(self):
        if not os.path.exists(os.path.join(WAREHOUSE, "MOUNTED")):
            raise RuntimeError("warehouse snapshot not mounted at data/warehouse (ask ops)")

    def test_snapshot_has_regions(self):
        with open(os.path.join(WAREHOUSE, "customers_snapshot.csv"), newline="") as fh:
            rows = list(csv.DictReader(fh))
        self.assertTrue(all(r["region"] for r in rows))


if __name__ == "__main__":
    unittest.main()
