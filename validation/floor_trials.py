"""Compare single-line timing, timing plus position, and four-corner floor calibration on EPFL."""
import argparse
from collections import Counter
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from hawkeye.calibration import floor_grid
from hawkeye.engine import reconcile, write_json
from hawkeye.research import read_ground_calibration, make_gates
from hawkeye.vision import process_clip
from validation.terrace import export

CORNERS = ((100, 100), (250, 100), (250, 280), (100, 280))
WINDOWS = ((0, 20), (60, 85), (125, 155), (160, 198))
SHIFTS = (-92.4, 37.75, -143.125, 201.5)


def extract(root, work, weights):
    matrices = read_ground_calibration(root / "originals/calibration-terrace.txt")
    records = {}
    for index, label in enumerate("AB"):
        corners = []
        for x, y in CORNERS:
            u, v, w = matrices[index] @ (x, y, 1.)
            corners.append([u/w/360, v/w/288])
        cam = {"id": label, "gates": make_gates(matrices, index, (0, 1)) + floor_grid(corners)}
        for take in ((1,) if index == 0 else (1, 2)):
            for group, windows in (("development", ((20, 60), (85, 125))), ("fresh", WINDOWS)):
                for i, (start, end) in enumerate(windows):
                    tag = f"{group}-{take}-{label}-{i}"
                    directory = work / tag
                    directory.mkdir(parents=True, exist_ok=True)
                    if group == "development":
                        # Reuse the original video exports including the two different gaps.
                        source = root / "independent"
                        template = ("same" if take == 1 else "unrelated") + ("-early" if i == 0 else "-late")
                        clips = json.loads((source / (template + ".json")).read_text())["cameras"][index]["clips"]
                    else:
                        source = directory
                        original = root / "originals" / f"terrace{take}-c{index}.avi"
                        if take == 2:
                            end = min(end, 178)
                        name = "clip.mp4"
                        export(original, directory / name, start, end - start, (6, 5)[i % 2])
                        clips = [{"file": name, "recorded_start": 72000 + start - index * SHIFTS[i]}]
                    evidence = directory / "evidence"
                    evidence.mkdir(exist_ok=True)
                    events = []
                    for part, clip in enumerate(clips, 1):
                        found, _ = process_clip(source, cam, clip, part, "yolo", evidence, str(weights))
                        events.extend(found)
                    records[tag] = events
                    write_json(directory / "events.json", events)
                    print(tag, len(events), flush=True)
    return records


def evaluate(records):
    rows = []
    for group, shifts in (("development", (137.25, -61.5)), ("fresh", SHIFTS)):
        for i, _ in enumerate(shifts):
            a = records[f"{group}-1-A-{i}"]
            for take in (1, 2):
                for j, expected in enumerate(shifts):
                    if take == 2 and i != j:
                        continue
                    b = records[f"{group}-{take}-B-{j}"]
                    overlap = take == 1 and i == j
                    events = a + b
                    zones = [f"Lab grid {axis}{v}" for axis, values in (("X", range(100,251,30)), ("Y", range(130,251,30)))
                             for v in values]
                    for zone in [*zones, "floor"]:
                        selection = [e for e in events if e["zone"] == zone or
                                     (zone == "floor" and e["zone"].startswith("Floor "))]
                        baseline = reconcile([{**e, "position": None} for e in selection], "A", "B")
                        result = reconcile(selection, "A", "B")
                        for mode, solution in (("timing", baseline), ("position", result)):
                            value = solution["offset"]
                            outcome = ("unresolved" if value is None else "correct" if overlap and
                                       abs(value - expected) <= .55 else "false_alignment")
                            rows.append({"group": group, "a_window": i, "b_window": j, "take_b": take,
                                         "zone": zone, "mode": mode, "overlap": overlap, "outcome": outcome,
                                         "offset": value, "truth": expected if overlap else None})
    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--weights", type=Path, required=True)
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    if args.replay:
        # These archives contain both ordinary lab lines and projected floor lines.
        records = {p.parent.name: [{**e, "projective_position": e["zone"].startswith("Floor ")}
                                   for e in json.loads(p.read_text())] for p in args.work.glob("*/events.json")}
    else:
        records = extract(args.root, args.work, args.weights.resolve())
    rows = evaluate(records)
    write_json(args.work / "scores.json", rows)
    counts = Counter((r["group"], r["zone"] == "floor", r["mode"], r["overlap"], r["outcome"]) for r in rows)
    for k, count in sorted(counts.items()):
        print(*k, count)
