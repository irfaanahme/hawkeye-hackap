"""Command-line entry point for preparing footage, serving and reproducing results."""

from argparse import ArgumentParser
from itertools import combinations
import json
from pathlib import Path
from urllib.parse import urlparse
import webbrowser

from .demo import DATA, prepare
from .engine import find_cases, install_case, latest_run, reconstruct, write_json


def benchmark(data_root):
    reports = []
    for case_id, (manifest, case) in find_cases(data_root).items():
        truth_path = manifest.parent / "truth.json"
        if not truth_path.is_file():
            continue
        truth = json.loads(truth_path.read_text())
        result = reconstruct(manifest, data_root)
        measured = result["alignment"]["offset"]
        expected = truth["offset_b_to_a"]
        error = round(abs(expected - measured), 3) if expected is not None and measured is not None else None
        report = {"case": case_id, "source": case["source"], "observations": len(result["events"]),
                  "known_offset": expected, "recovered_offset": measured,
                  "absolute_error_seconds": error, "anchors": len(result["alignment"]["anchors"]),
                  "elapsed_seconds": result["elapsed"],
                  "pass": measured is None if expected is None else error is not None and error <= 0.55}
        if expected is not None and measured is not None:
            annotations = truth.get("observations", [])
            if annotations:
                annotated = []
                used = set()
                for actual in annotations:
                    candidates = [
                        item for item in result["events"]
                        if item["id"] not in used and item["camera"] == actual["camera"]
                        and item["zone"] == actual["zone"] and item["event"] == actual["event"]
                        and abs(item["recorded"] + (expected if item["camera"] == result["target"] else 0) - actual["time"]) <= 0.65
                    ]
                    if candidates:
                        correction = expected if actual["camera"] == result["target"] else 0
                        selected = min(candidates, key=lambda item: abs(item["recorded"] + correction - actual["time"]))
                        used.add(selected["id"])
                        annotated.append((actual["time"], selected))
                report["detection_check"] = {"expected": len(annotations), "matched": len(annotated),
                                             "total_detected": len(result["events"])}
                report["order_basis"] = "independently rendered gate-crossing annotations"
            else:
                annotated = [(item["recorded"] + (expected if item["camera"] == result["target"] else 0), item)
                             for item in result["events"]]
                report["order_basis"] = "injected clock offset applied to detected events"
            raw_correct = corrected_correct = count = 0
            for (a_truth, a), (b_truth, b) in combinations(annotated, 2):
                if a["camera"] == b["camera"] or abs(a_truth - b_truth) < 0.75:
                    continue
                expected_order = a_truth < b_truth
                count += 1
                raw_correct += (a["recorded"] < b["recorded"]) == expected_order
                corrected_correct += (a["aligned"] < b["aligned"]) == expected_order
            report["order_check"] = {"compared_cross_camera_pairs": count, "raw_correct": raw_correct,
                                     "aligned_correct": corrected_correct}
            report["pass"] = report["pass"] and count > 0 and corrected_correct == count
        reports.append(report)
    data_root.mkdir(exist_ok=True)
    write_json(data_root / "benchmark.json", reports)
    print(json.dumps(reports, indent=2))
    return bool(reports) and all(report["pass"] for report in reports)


def main():
    cli = ArgumentParser(prog="hawkeye")
    cli.add_argument("--data", type=Path, default=DATA)
    commands = cli.add_subparsers(dest="command", required=True)
    prep = commands.add_parser("prepare")
    prep.add_argument("--force", action="store_true")
    run = commands.add_parser("analyze")
    run.add_argument("case")
    run.add_argument("--reuse-detections", action="store_true")
    run.add_argument("--shift-target", default=0, type=int)
    register = commands.add_parser("register")
    register.add_argument("manifest", type=Path)
    pair = commands.add_parser("import-pair", help="Mark a shared crossing in two local videos")
    pair.add_argument("camera_a", type=Path)
    pair.add_argument("camera_b", type=Path)
    pair.add_argument("--start-a", required=True, help="Recorder A start, HH:MM:SS")
    pair.add_argument("--start-b", required=True, help="Recorder B start, HH:MM:SS")
    pair.add_argument("--title", default="My camera pair")
    pair.add_argument("--weights", type=Path)
    geometry = pair.add_mutually_exclusive_group()
    geometry.add_argument("--floor", action="store_true", help="Mark four corresponding ground points per camera")
    geometry.add_argument("--gates", type=int, default=1, help="Shared lines to mark in the same order in both views")
    door = commands.add_parser("calibrate-door", help="Add reviewed door templates and hallway geometry to a new case")
    door.add_argument("case")
    door.add_argument("--camera", required=True)
    door.add_argument("--reference-clip", type=Path, required=True)
    door.add_argument("--door-rect", type=float, nargs=4, required=True)
    door.add_argument("--closed-at", type=float, required=True)
    door.add_argument("--open-at", type=float, required=True)
    door.add_argument("--hallway-camera", required=True)
    door.add_argument("--hallway-rect", type=float, nargs=4, required=True)
    verify = commands.add_parser("verify", help="Check source clips, evidence files and the event index")
    verify.add_argument("case")
    commands.add_parser("benchmark")
    research = commands.add_parser("research")
    research.add_argument("source", type=Path)
    research.add_argument("--weights", type=Path, required=True)
    serve = commands.add_parser("serve")
    serve.add_argument("--port", type=int, default=8765)
    serve.add_argument("--open", action="store_true")
    args = cli.parse_args()
    data = args.data.resolve()
    if args.command == "prepare":
        prepare(data, force=args.force)
    elif args.command == "benchmark":
        prepare(data)
        return 0 if benchmark(data) else 1
    elif args.command == "import-pair":
        from .import_pair import import_pair

        try:
            case_id = import_pair(data, (args.camera_a, args.camera_b), (args.start_a, args.start_b),
                                  args.title, args.weights or data / "yolo11n.pt", gate_count=args.gates, floor=args.floor)
        except (ValueError, OSError) as error:
            cli.error(str(error))
        print(f"Registered {case_id}. Reload HawkEye, choose {args.title}, and analyze the recordings.")
    elif args.command == "calibrate-door":
        from uuid import uuid4
        from .door import calibrate_from_clip, region

        entry = find_cases(data).get(args.case)
        if not entry:
            cli.error(f"Unknown case {args.case}")
        original, case = entry
        cams = {c["id"]:c for c in case["cameras"]}
        if args.camera not in cams or args.hallway_camera not in cams:
            cli.error("Choose camera IDs from the case manifest.")
        try:
            region(args.hallway_rect, 1000, 1000)
            cams[args.camera]["door"] = calibrate_from_clip(args.reference_clip, args.door_rect,
                                                            args.closed_at, args.open_at, "Outside the lab")
            cams[args.hallway_camera]["presence_region"] = {"rect":args.hallway_rect,"zone":"Hallway"}
            case["id"] += "-door-" + uuid4().hex[:6]
            case["title"] += " · door review"
            manifest = original.with_name(case["id"] + ".json")
            write_json(manifest, case)
            print(install_case(manifest, data))
        except (ValueError, OSError) as error:
            cli.error(str(error))
    elif args.command == "verify":
        from .archive import verify_run

        entry = find_cases(data).get(args.case)
        if not entry:
            cli.error(f"Unknown case {args.case}")
        saved = latest_run(data, args.case)
        if not saved:
            cli.error("Analyze the recordings before verification.")
        try:
            audit = verify_run(entry[0], data / "runs" / args.case / saved["run"], saved)
        except (OSError, ValueError) as error:
            cli.error(str(error))
        print(json.dumps(audit, indent=2))
        return 0 if audit["verified"] else 1
    elif args.command == "register":
        print(install_case(args.manifest, data))
    elif args.command == "research":
        from .research import prepare_research

        print(prepare_research(args.source, data, args.weights))
    elif args.command == "analyze":
        prepare(data)
        entry = find_cases(data).get(args.case)
        if not entry:
            cli.error(f"Unknown case {args.case}")
        result = reconstruct(entry[0], data, extra_target_shift=args.shift_target, reuse_detections=args.reuse_detections)
        print(json.dumps({"case": result["id"], "observations": len(result["events"]),
                          "elapsed": result["elapsed"], "alignment": result["alignment"]}, indent=2))
    else:
        from threading import Timer
        import uvicorn
        from .server import create_app

        prepare(data)
        url = f"http://127.0.0.1:{args.port}"
        if args.open:
            Timer(0.7, webbrowser.open, args=(url,)).start()
        uvicorn.run(create_app(data), host=urlparse(url).hostname, port=args.port, log_level="warning")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
