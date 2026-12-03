"""Evaluate three EPFL cameras on preselected disjoint 30-second windows."""
from argparse import ArgumentParser
from collections import Counter
from itertools import combinations
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from hawkeye.calibration import floor_grid
from hawkeye.engine import write_json
from hawkeye.research import read_ground_calibration
from hawkeye.vision import process_clip
from validation.terrace import export
from validation.trajectory_trials import compare


def run(source, work, weights, scene="terrace2"):
    starts = (5, 45, 85, 140) if scene == "terrace2" else (0, 35, 70, 105)
    # Chosen using calibration geometry alone so all corners fall inside all three views.
    corners = ((120, 120), (230, 120), (230, 250), (120, 250))
    if scene == "4p":
        corners = ((125, 125), (225, 125), (225, 245), (125, 245))
    shifts = (0, 132.375, -71.250)
    records = {}
    matrices = read_ground_calibration(source / ("calibration-terrace.txt" if scene == "terrace2" else "calibration-4p.txt"))
    for camera in range(3):
        points = []
        for x, y in corners:
            u, v, w = matrices[camera] @ (x, y, 1.)
            points.append([u / w / 360, v / w / 288])
        for start in starts:
            out = work / f"cam-{camera}-{start}"
            out.mkdir(parents=True, exist_ok=True)
            export(source / f"{scene}-c{camera}.avi", out / "clip.mp4", start, 30, 5)
            evidence = out / "evidence"
            evidence.mkdir(exist_ok=True)
            camera_setup = {"id": str(camera), "gates": floor_grid(points)}
            clip = {"file": "clip.mp4", "recorded_start": 72000 + start - shifts[camera]}
            events, _ = process_clip(out, camera_setup, clip, 1, "yolo", evidence, str(weights.resolve()))
            records[camera, start] = events
            write_json(out / "events.json", events)
            print("Decoded camera", camera, "window", start, "crossings", len(events), flush=True)
    counts = Counter()
    for left, right in combinations(range(3), 2):
        for a in starts:
            for b in starts:
                events = [{**e, "camera": label} for index, start, label in ((left, a, "A"), (right, b, "B"))
                          for e in records[index, start]]
                compare(counts, events, shifts[right] - shifts[left] if a == b else None, f"{left}/{right}")
    write_json(work / "scores.json", [{"camera_pair": k[0], "version": k[1], "pair": k[2],
                                       "outcome": k[3], "count": v} for k, v in sorted(counts.items())])
    for key, value in sorted(counts.items()):
        print(*key, value, sep=" | ")


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("work", type=Path)
    parser.add_argument("--weights", required=True, type=Path)
    parser.add_argument("--scene", choices=("terrace2", "4p"), default="terrace2")
    args = parser.parse_args()
    run(args.source, args.work, args.weights, args.scene)
