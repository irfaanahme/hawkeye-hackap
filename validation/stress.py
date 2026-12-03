"""Reproducible event-level trials; no detector, video or LLM is used in these trials."""
import argparse
from collections import Counter
from pathlib import Path
import random
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from hawkeye.engine import reconcile


def arrivals(rng, n):
    t = 0.
    for _ in range(n):
        t += rng.uniform(1, 11)
        yield t, rng.choice(("entered", "exited"))


def camera(events, cam, shift, rng, dropout):
    rows = []
    for i, (t, direction) in enumerate(events):
        if rng.random() >= dropout:
            rows.append({"camera": cam, "recorded": t + shift + rng.uniform(-.16, .16),
                         "zone": "Doorway", "event": direction, "shared": True, "id": f"{cam}{i}"})
    return rows


def run(seed, count):
    rng = random.Random(seed)
    counts = Counter()
    for _ in range(count):
        n = rng.choice((6, 12, 24))
        shift = rng.uniform(-300, 300)
        shared = list(arrivals(rng, n))
        a = camera(shared, "A", 0, rng, .15)
        for label, events in (("related", shared), ("unrelated", list(arrivals(rng, n)))):
            b = camera(events, "B", shift, rng, .15)
            result = reconcile(a + b, "A", "B")
            if result["offset"] is None:
                outcome = "unresolved"
            elif label == "related" and abs(result["offset"] + shift) <= .55:
                outcome = "correct"
            else:
                outcome = "false_alignment"
            counts[label, outcome] += 1
    return counts


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--seed", type=int, default=20261203)
    cli.add_argument("--count", type=int, default=500)
    args = cli.parse_args()
    for (case, outcome), n in sorted(run(args.seed, args.count).items()):
        print(case, outcome, n)
