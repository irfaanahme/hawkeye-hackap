"""Independent 30-second test on EPFL's campus camera geometry, with a different-take control."""
from argparse import ArgumentParser
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from hawkeye.calibration import floor_grid
from hawkeye.engine import reconstruct, write_json
from hawkeye.research import read_ground_calibration, SOURCE
from validation.terrace import export


def run(source, work, weights):
    work.mkdir(parents=True, exist_ok=True)
    mats = read_ground_calibration(source / "calibration-campus.txt")
    gates = []
    for m in mats[:2]:
        points = []
        for x, y in [(60, 140), (330, 140), (330, 330), (60, 330)]:
            u, v, w = m @ [x, y, 1]
            points.append([u/w/360, v/w/288])
        gates.append(floor_grid(points))
    for name in ["campus4-c0", "campus4-c1", "campus7-c1"]:
        original = source / (name + ".avi")
        if not original.exists():
            original = source / (name + "-prefix.avi")
        export(original, work/(name+".mp4"), 0, 30, 6)
    reports = []
    for take in [4,7]:
        case = {"id": f"campus-{take}", "title": f"Campus test {take}", "source": "research",
                "description": "First 30 seconds of the EPFL campus sequences", "provenance": SOURCE,
                "weights": str(weights.resolve()), "detector": "yolo",
                "cameras": [{"id": "A", "gates": gates[0], "clips": [{"file": "campus4-c0.mp4", "recorded_start": 72000}]},
                            {"id": "B", "gates": gates[1], "clips": [{"file": f"campus{take}-c1.mp4", "recorded_start": 72112.5}]}]}
        manifest = work / f"case-{take}.json"
        write_json(manifest, case)
        result = reconstruct(manifest, work)
        sol = result["alignment"]
        reports.append({"take": take, "expected": -112.5 if take == 4 else None, "offset": sol["offset"],
                        "events": len(result["events"]), "matches": len(sol["anchors"]), "reason": sol.get("reason")})
        print(reports[-1], flush=True)
    write_json(work / "scores.json", reports)


if __name__ == "__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("source", type=Path)
    cli.add_argument("work", type=Path)
    cli.add_argument("--weights", type=Path, required=True)
    args = cli.parse_args()
    run(args.source, args.work, args.weights)
