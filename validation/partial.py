"""Test a short search clip against a full 198-second camera archive, including an unrelated take."""
from argparse import ArgumentParser
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from hawkeye.calibration import floor_grid
from hawkeye.engine import reconcile, reconstruct, write_json
from hawkeye.research import read_ground_calibration, SOURCE
from validation.floor_trials import CORNERS
from validation.terrace import export


def run(source, work, weights):
    work.mkdir(parents=True, exist_ok=True)
    matrices = read_ground_calibration(source / "calibration-terrace.txt")
    gates = []
    for matrix in matrices[:2]:
        corners = []
        for x, y in CORNERS:
            u, v, w = matrix @ (x, y, 1.)
            corners.append([u/w/360, v/w/288])
        gates.append(floor_grid(corners))
    export(source / "terrace1-c0.avi", work / "long-A.mp4", 0, 198, 5)
    reports = []
    for take in (1, 2):
        label = "overlap" if take == 1 else "different-take"
        name = f"short-B-{take}.mp4"
        export(source / f"terrace{take}-c1.avi", work / name, 60, 25, 5)
        case = {"id": f"archive-search-{label}", "title": f"Archive search · {label}",
                "description": "A 25-second query clip against a 198-second outdoor archive.",
                "provenance": SOURCE, "source": "research", "detector": "yolo", "weights": str(weights.resolve()),
                "cameras": [{"id": "A", "gates": gates[0], "clips": [{"file": "long-A.mp4", "recorded_start": 72000}]},
                            {"id": "B", "gates": gates[1], "clips": [{"file": name, "recorded_start": 72060-37.75}]}]}
        manifest = work / f"{label}.json"
        write_json(manifest, case)
        result = reconstruct(manifest, work)
        baseline = reconcile([{**e, "position": None} for e in result["events"]], "A", "B")
        reports.append({"take": take, "expected": 37.75 if take == 1 else None,
                        "old_offset": baseline["offset"], "offset": result["alignment"]["offset"],
                        "anchors": len(result["alignment"]["anchors"]), "seconds": result["elapsed"],
                        "reason": result["alignment"].get("reason")})
        print(json.dumps(reports[-1]), flush=True)
    write_json(work / "scores.json", reports)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("originals", type=Path)
    parser.add_argument("work", type=Path)
    parser.add_argument("--weights", type=Path, required=True)
    args = parser.parse_args()
    run(args.originals, args.work, args.weights)
