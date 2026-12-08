"""Feature helpers for the churn model."""
import csv


def load_rows(path):
    """Read the CRM export. Numeric fields become floats; empty income becomes None."""
    rows = []
    with open(path, newline="") as fh:
        for r in csv.DictReader(fh):
            rows.append({
                "customer_id": r["customer_id"],
                "tenure_months": float(r["tenure_months"]),
                "monthly_spend": float(r["monthly_spend"]),
                "income": float(r["income"]) if r["income"] else None,
                "churned": int(r["churned"]),
            })
    return rows


def spend_per_tenure(row):
    return row["monthly_spend"] / max(row["tenure_months"], 1.0)


def handle_missing_income(rows):
    """Return the rows ready for the income-based features.

    rows: list of dicts as returned by load_rows; income is None when missing.
    TODO: decide how rows with missing income are handled.
    """
    raise NotImplementedError
