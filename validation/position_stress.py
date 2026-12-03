"""Paired solver comparison on random event streams with noisy line positions."""
from argparse import ArgumentParser
from collections import Counter
from pathlib import Path
import random
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from hawkeye.engine import reconcile
from validation.stress import arrivals


def trials(count=2000, seed=26307):
    rng = random.Random(seed)
    counts = Counter()

    def events(n):
        return [(t, d, rng.random()) for t, d in arrivals(rng, n)]

    def camera(source, cam, shift):
        return [{"id": f"{cam}-{i}", "camera": cam, "shared": True, "zone": "gate", "event": d,
                 "recorded": t + shift + rng.uniform(-.16, .16),
                 "position": min(1, max(0, x + rng.uniform(-.08, .08)))}
                for i, (t, d, x) in enumerate(source) if rng.random() >= .15]

    for _ in range(count):
        n = rng.choice((6, 12, 24))
        offset = rng.uniform(-300, 300)
        source = events(n)
        a = camera(source, "A", 0)
        for kind, data in (("related", source), ("unrelated", events(n))):
            pair = a + camera(data, "B", -offset)
            for mode in ("timing", "position"):
                selected = pair if mode == "position" else [{**e, "position": None} for e in pair]
                value = reconcile(selected, "A", "B")["offset"]
                outcome = ("unresolved" if value is None else "correct" if kind == "related" and
                           abs(offset-value) <= .55 else "false_alignment")
                counts[mode,kind,outcome] += 1
    return counts


if __name__ == "__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("--count", type=int, default=2000)
    cli.add_argument("--seed", type=int, default=26307)
    args = cli.parse_args()
    for k, v in sorted(trials(args.count, args.seed).items()):
        print(*k, v)
