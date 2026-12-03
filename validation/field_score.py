"""Score a completed two-camera, one-clip-per-view run against independently marked instants."""
from argparse import ArgumentParser
import json
from math import isfinite
from pathlib import Path


def score(run, markers):
    alignment = run["alignment"]
    offset = alignment["offset"]
    if not markers:
        return {"outcome": "correct refusal" if offset is None else "false alignment", "offset": offset}
    if len(markers) != 2:
        raise ValueError("Supply an early and a late pair of clip-relative marker times.")
    clips = {}
    for camera in (run["reference"], run["target"]):
        matches = [clip for clip in run["clips"] if clip["camera"] == camera]
        if len(matches) != 1:
            raise ValueError("The field test needs exactly one original clip per view.")
        clips[camera] = matches[0]
    a, b = clips.values()
    estimates = []
    for ta, tb in markers:
        if not (isfinite(ta) and isfinite(tb) and 0 <= ta < a["duration"] and 0 <= tb < b["duration"]):
            raise ValueError("Marker seconds must fall inside their original clips.")
        estimates.append((a["recorded_start"] + ta) - (b["recorded_start"] + tb))
    if any(late <= early for early, late in zip(*markers)):
        raise ValueError("Give the earlier marker first on both cameras.")
    errors = [] if offset is None else [abs(offset - estimate) for estimate in estimates]
    if abs(estimates[0] - estimates[1]) > .2:
        outcome = "reference markers disagree; inspect the frames or check for drift"
    elif offset is None:
        outcome = "genuine overlap unresolved"
    elif max(errors) <= .55:
        outcome = "correct alignment"
    else:
        outcome = "incorrect alignment"
    return {"outcome": outcome, "offset": offset, "independent_offsets": [round(n, 3) for n in estimates],
            "errors_seconds": [round(n, 3) for n in errors]}


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("result", type=Path, help="Completed run's result.json")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--marker", nargs=2, type=float, action="append", metavar=("A_SECONDS", "B_SECONDS"))
    mode.add_argument("--different-take", action="store_true")
    args = parser.parse_args()
    try:
        run = json.loads(args.result.read_text())
        result = score(run, args.marker)
    except (ValueError, KeyError, OSError) as error:
        parser.error(str(error))
    print(json.dumps({"run": run["run"], **result}, indent=2))
