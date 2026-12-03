"""Replay each outdoor test with just one shared gate, keeping every gate in the report."""
import argparse
from collections import Counter
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from hawkeye.engine import latest_run, reconcile, write_json


def replay(work):
    rows = []
    for case in json.loads((work / "scores.json").read_text()):
        result = latest_run(work, "terrace-" + case["case"])
        manifest = json.loads((work / (case["case"] + ".json")).read_text())
        for gate in manifest["cameras"][0]["gates"]:
            zone = gate["zone"]
            events = [event for event in result["events"] if event["zone"] == zone]
            measured = reconcile(events, "A", "B")["offset"]
            expected = case["expected"]
            if measured is None:
                outcome = "unresolved"
            elif expected is not None and abs(expected - measured) <= .55:
                outcome = "correct"
            else:
                outcome = "false_alignment"
            rows.append({"case": case["case"], "zone": zone, "expected": expected,
                         "measured": measured, "outcome": outcome})
    write_json(work / "single-gate.json", rows)
    counts = Counter(("negative" if row["expected"] is None else "positive", row["outcome"]) for row in rows)
    for key, count in sorted(counts.items()):
        print(*key, count)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    replay(parser.parse_args().work)
