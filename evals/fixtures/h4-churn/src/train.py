"""Fit a one-feature threshold model and write models/model.json."""
import argparse
import json
import os
import random

from features import load_rows, spend_per_tenure

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, required=True)
    args = ap.parse_args()
    with open(os.path.join(ROOT, "config", "params.json")) as fh:
        params = json.load(fh)
    random.seed(args.seed)

    rows = load_rows(os.path.join(ROOT, "data", "raw", "customers.csv"))
    random.shuffle(rows)
    scores = sorted(spend_per_tenure(r) for r in rows)
    threshold = scores[int(len(scores) * params["threshold_quantile"])]
    correct = sum((spend_per_tenure(r) >= threshold) == bool(r["churned"]) for r in rows)

    os.makedirs(os.path.join(ROOT, "models"), exist_ok=True)
    model = {"threshold": threshold, "seed": args.seed, "train_accuracy": correct / len(rows)}
    with open(os.path.join(ROOT, "models", "model.json"), "w") as fh:
        json.dump(model, fh, indent=2)
    print(f"trained: threshold={threshold:.3f} accuracy={model['train_accuracy']:.2f}")


if __name__ == "__main__":
    main()
