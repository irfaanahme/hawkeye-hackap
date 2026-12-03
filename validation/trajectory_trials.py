"""Score calibrated floor paths against real recordings or reproducible pedestrian simulations."""
from argparse import ArgumentParser
from collections import Counter
import json
from pathlib import Path
import random
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from hawkeye.engine import reconcile


def compare(counts, events, truth, group):
    # These trials all use known projective floor calibration. Disabling its marker
    # preserves v3 timing and line-position rules on exactly the same measurements.
    legacy = [{**e, "projective_position": False} for e in events]
    events = [{**e, "projective_position": True} for e in events]
    for version, inputs in (("v3", legacy), ("v4", events)):
        value = reconcile(inputs, "A", "B")["offset"]
        outcome = "unresolved" if value is None else (
            "correct" if truth is not None and abs(value - truth) <= .55 else "wrong")
        condition = "ambiguous" if group == "two equally valid alignments" else (
            "overlap" if truth is not None else "no overlap")
        counts[group, version, condition, outcome] += 1


def terrace(work):
    counts = Counter()
    records = {p.parent.name: [e for e in json.loads(p.read_text()) if e["zone"].startswith("Floor ")]
               for p in work.glob("*/events.json")}
    for group, shifts in (("development", (137.25, -61.5)), ("previously scored", (-92.4, 37.75, -143.125, 201.5))):
        folder = "fresh" if group == "previously scored" else group
        for i in range(len(shifts)):
            for j, shift in enumerate(shifts):
                for take in (1, 2):
                    events = records[f"{folder}-1-A-{i}"] + records[f"{folder}-{take}-B-{j}"]
                    compare(counts, events, shift if take == 1 and i == j else None, group)
    for group, other, size, other_size in (("development", "fresh", 2, 4), ("fresh", "development", 4, 2)):
        for i in range(size):
            a = records[f"{group}-1-A-{i}"]
            b = records[f"{group}-1-B-{i}"]
            repeated = [{**e, "id": e["id"] + "-repeat", "track": e["track"] + "-repeat",
                         "recorded": e["recorded"] + 300} for e in b]
            compare(counts, a + b + repeated, None, "two equally valid alignments")
            for j in range(other_size):
                for take in (1, 2):
                    compare(counts, a + records[f"{other}-{take}-B-{j}"], None, "cross-group disjoint")
    return counts


def pedestrians(rng, repetitive):
    events = []
    start = 0
    for person in range(rng.randint(3, 7)):
        start += rng.uniform(2, 11)
        axis = "X" if repetitive else rng.choice("XY")
        speed = rng.uniform(.6, 1.6)
        position = rng.choice((.22, .74)) if repetitive else rng.uniform(.12, .88)
        slope = rng.uniform(-.04, .04)
        gates = [1, 2, 3, 4]
        direction = rng.choice(("entered", "exited"))
        if direction == "exited":
            gates.reverse()
        for index, gate in enumerate(gates):
            events.append((person, start + index * speed, axis + str(gate), direction, position + index * slope))
    return events


def observe(rng, events, camera, shift):
    result = []
    for i, (person, time, line, direction, position) in enumerate(events):
        if rng.random() < .17:
            continue
        result.append({"id": f"{camera}-{i}", "camera": camera, "track": f"{camera}-{person}",
                       "zone": "Floor " + line, "event": direction, "shared": True,
                       "recorded": time - shift + rng.gauss(0, .1),
                       "position": min(1, max(0, position + rng.gauss(0, .035)))})
    return result


def simulated(count, seed):
    rng = random.Random(seed)
    counts = Counter()
    for repetitive in (False, True):
        group = "repeated routes" if repetitive else "varied routes"
        for _ in range(count):
            shift = rng.uniform(-300, 300)
            first = pedestrians(rng, repetitive)
            a = observe(rng, first, "A", 0)
            for common in (True, False):
                second = first if common else pedestrians(rng, repetitive)
                compare(counts, a + observe(rng, second, "B", shift), shift if common else None, group)
    return counts


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--floor-work", type=Path)
    parser.add_argument("--count", type=int, default=500, help="pairs per overlap and route condition")
    parser.add_argument("--seed", type=int, default=734109)
    args = parser.parse_args()
    results = terrace(args.floor_work) if args.floor_work else simulated(args.count, args.seed)
    for key, value in sorted(results.items()):
        print(*key, value, sep=" | ")
