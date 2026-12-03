"""Reconcile independent recorder times using compatible visual events."""

from bisect import bisect_left, bisect_right
from collections import defaultdict
from contextlib import closing
from hashlib import sha256
from importlib.metadata import version
from itertools import combinations
from pathlib import Path
from statistics import median
import json
import logging
import math
import re
import sqlite3
from tempfile import NamedTemporaryFile, TemporaryDirectory
from time import monotonic
from uuid import uuid4

from .archive import digest, intervals, stamp
from .vision import mark_floor_positions, process_clip
from .dvr import recorder_start

ALIGNMENT_VERSION = 4
FLOOR_LINE = re.compile(r"Floor [XY][1-4]\Z")
IDENTIFIER = re.compile(r"[a-zA-Z0-9_-]+\Z")


def _target_index(events):
    groups = defaultdict(list)
    for event in events:
        groups[event["zone"], event["event"]].append(event)
    result = {}
    for key, group in groups.items():
        group.sort(key=lambda item: item["recorded"])
        result[key] = ([e["recorded"] for e in group], group)
    return result


def _match(reference, index, offset, tolerance, spatial=False):
    compatible = []
    for a in reference:
        times, group = index.get((a["zone"], a["event"]), ([], []))
        center = a["recorded"] - offset
        for b in group[bisect_left(times, center - tolerance):bisect_right(times, center + tolerance)]:
            if spatial and abs(a["position"] - b["position"]) > 0.16:
                continue
            compatible.append((abs(center - b["recorded"]), a, b))
    used_a, used_b, pairs = set(), set(), []
    for residual, a, b in sorted(compatible, key=lambda pair: (pair[0], pair[1]["id"], pair[2]["id"])):
        if a["id"] not in used_a and b["id"] not in used_b:
            used_a.add(a["id"])
            used_b.add(b["id"])
            pairs.append((residual, a, b))
    return pairs


def match_events(reference, shifted, offset, tolerance):
    return _match(reference, _target_index(shifted), offset, tolerance)


def _rank_offsets(reference, index, max_offset, tolerance, spatial=False):
    votes = defaultdict(list)
    for a in reference:
        times, group = index.get((a["zone"], a["event"]), ([], []))
        center = a["recorded"]
        radius = max_offset + tolerance
        for b in group[bisect_left(times, center - radius):bisect_right(times, center + radius)]:
            if spatial and abs(a["position"] - b["position"]) > 0.16:
                continue
            delta = center - b["recorded"]
            votes[round(delta / (tolerance / 2))].append(delta)
    scores = []
    visited = set()
    for bucket in votes:
        nearby = votes.get(bucket-1, []) + votes[bucket] + votes.get(bucket+1, [])
        if len(nearby) < 2:
            continue
        pairs = _match(reference, index, median(nearby), tolerance, spatial)
        if len(pairs) < 2:
            continue
        deltas = [a["recorded"] - b["recorded"] for _, a, b in pairs]
        offset = median(deltas)
        if abs(offset) > max_offset:
            # At the search boundary, sampled crossings can straddle the limit.
            boundary = math.copysign(max_offset, offset)
            if not min(deltas) <= boundary <= max(deltas):
                continue
            offset = boundary
        if offset in visited:
            continue
        visited.add(offset)
        pairs = _match(reference, index, offset, tolerance, spatial)
        times = [a["recorded"] for _, a, _ in pairs]
        if len(times) >= 2 and max(times) - min(times) >= 3:
            scores.append((len(pairs), median(p[0] for p in pairs), offset, pairs))
    scores.sort(key=lambda row: (-row[0], row[1], abs(row[2]), row[2]))
    return scores


def _runner_support(scores, tolerance):
    return next((row[0] for row in scores[1:] if abs(row[2] - scores[0][2]) > 2*tolerance), 0)


def reconcile(events, reference_id, target_id, max_offset=900, tolerance=0.55, clips=()):
    """Use the shorter recording for temporal checks, keeping A as the published clock."""
    spans = {}
    for camera in (reference_id, target_id):
        parts = [c for c in clips if c["camera"] == camera]
        if parts:
            spans[camera] = (max(c["recorded_start"] + c["duration"] for c in parts)
                             - min(c["recorded_start"] for c in parts))
    reverse = len(spans) == 2 and spans[reference_id] >= 2 * spans[target_id] > 0
    first, second = (target_id, reference_id) if reverse else (reference_id, target_id)
    result = _reconcile(events, first, second, max_offset, tolerance)
    result["validation_camera"] = first
    if reverse and result["offset"] is not None:
        result["offset"] = -result["offset"]
        for field in ("window_offsets", "track_offsets"):
            if field in result:
                result[field] = [-v for v in result[field]]
        for anchor in result["anchors"]:
            anchor["reference"], anchor["target"] = anchor["target"], anchor["reference"]
        times = {e["id"]: e["recorded"] for e in events}
        result["anchors"].sort(key=lambda a: times[a["reference"]])
    if result["offset"] is None:
        result["review"] = _review_guidance(events, reference_id, target_id)
    return result


def _review_guidance(events, camera_a, camera_b):
    counts, tracks = {}, {}
    lines = []
    keys = []
    for camera in (camera_a, camera_b):
        shared = [e for e in events if e["camera"] == camera and e["shared"]]
        counts[camera] = len(shared)
        tracks[camera] = len({e["track"] for e in shared if e.get("track") is not None})
        lines.append({e["zone"] for e in shared})
        keys.append({(e["zone"], e["event"]) for e in shared})
    common = len(lines[0] & lines[1])
    if min(counts.values()) < 4:
        tip = "Use a longer overlapping section where people cross the marked area in both views."
    elif not keys[0] & keys[1]:
        tip = "Check that the marked area and the direction across each line correspond in both views."
    elif min(tracks.values()) == 1 and common >= 2:
        tip = "Only one local track contributed crossings in at least one view. Extend the overlap to include another distinct traversal."
    elif common == 1:
        tip = "If both cameras see a flat floor, mark the same four landmarks around the activity in perimeter order."
    else:
        tip = "Verify the landmarks in both views and try a longer shared interval with people taking different paths."
    summary = " and ".join(f"{count} crossing observations in camera {camera}" for camera, count in counts.items())
    return {"shared_crossings": counts, "observed_tracks": tracks, "common_lines": common, "advice": tip,
            "text": f"The marked area produced {summary}. {tip}"}


def _positions_conflict(anchors, events):
    # Perspective on a straight segment can stretch distances but preserves the
    # order of points along it when both views use the same first endpoint.
    lookup = {e["id"]: e for e in events}
    by_zone = defaultdict(list)
    floor_paths = defaultdict(list)
    for anchor in anchors:
        a, b = lookup[anchor["reference"]], lookup[anchor["target"]]
        if a.get("position") is not None and b.get("position") is not None:
            by_zone[a["zone"]].append((a["position"], b["position"]))
            if (FLOOR_LINE.fullmatch(a["zone"]) and a.get("projective_position") and b.get("projective_position")
                    and a.get("track") and b.get("track")):
                floor_paths[a["track"], b["track"]].append((a["zone"], abs(a["position"] - b["position"])))
    # On a projectively calibrated floor the position is comparable directly.
    # Two opposite sides of a walkway can generate identical sequences of times.
    conflicting_paths = 0
    bad_positions = total_positions = 0
    for path in floor_paths.values():
        conflicting = {line for line, gap in path if gap >= .30}
        if len(conflicting) >= 2 and median(gap for _, gap in path) >= .30:
            conflicting_paths += 1
        bad_positions += sum(gap >= .30 for _, gap in path)
        total_positions += len(path)
    if conflicting_paths >= 2 and 3 * bad_positions >= 2 * total_positions:
        return True
    agree = disagree = 0
    for locations in by_zone.values():
        if len(locations) > 32:
            locations = [locations[i * (len(locations) - 1) // 31] for i in range(32)]
        for (a1, b1), (a2, b2) in combinations(locations, 2):
            if min(abs(a1-a2), abs(b1-b2)) < .1:
                continue
            if (a1 < a2) == (b1 < b2):
                agree += 1
            else:
                disagree += 1
    return disagree >= 3 and disagree > agree


def _reconcile(events, reference_id, target_id, max_offset, tolerance):
    """Estimate a fixed relative clock shift using time windows or calibrated tracks."""
    reference = sorted((e for e in events if e["camera"] == reference_id and e["shared"]),
                       key=lambda e: (e["recorded"], e["id"]))
    target = [e for e in events if e["camera"] == target_id and e["shared"]]

    def unresolved(reason, runner=None):
        return {"status": "unresolved", "offset": None, "anchors": [], "runner_up": runner, "reason": reason}

    if min(len(reference), len(target)) < 4:
        return unresolved("Fewer than four comparable shared crossings were found.")
    solution = _solve(reference, target, max_offset, tolerance, spatial=False)
    if solution["offset"] is not None:
        if not _positions_conflict(solution["anchors"], reference + target):
            solution["method"] = "crossing_times"
            return solution
        solution = unresolved("The matched crossing positions disagree between the two camera views.", solution["runner_up"])
    positioned_a = [e for e in reference if e.get("position") is not None]
    positioned_b = [e for e in target if e.get("position") is not None]
    if min(len(positioned_a), len(positioned_b)) >= 4:
        index = _target_index(positioned_b)
        scores = _rank_offsets(positioned_a, index, max_offset, tolerance, spatial=True)
        spatial = _solve(positioned_a, positioned_b, max_offset, tolerance, spatial=True, scores=scores)
        if spatial["offset"] is not None and not _positions_conflict(spatial["anchors"], positioned_a + positioned_b):
            spatial["method"] = "crossing_times_and_positions"
            return spatial
        if all(sum(bool(e.get("projective_position")) for e in view) >= 8
               for view in (positioned_a, positioned_b)):
            paths = _trajectory_solution(scores, max_offset, tolerance)
            if paths is not None:
                return paths
    return solution


def _distinct_routes(first, second):
    # Trackers can give one pedestrian a second ID after an occlusion. Require
    # different crossing locations on a common floor line in both views.
    return any(a["zone"] == c["zone"] and
               (a["position"] - c["position"]) * (b["position"] - d["position"]) > 0 and
               min(abs(a["position"] - c["position"]), abs(b["position"] - d["position"])) >= .25
               for _, a, b in first for _, c, d in second)


def _trajectory_solution(scores, max_offset, tolerance):
    """Cross-check an offset using two spatially distinguishable multigate track pairs."""
    best = None
    low, high = math.inf, -math.inf
    for count, _, _, pairs in scores:
        if count < 8:
            break
        tracks = defaultdict(list)
        for error, a, b in pairs:
            if (a.get("projective_position") and b.get("projective_position") and a.get("track") and
                    b.get("track") and FLOOR_LINE.fullmatch(a["zone"]) and
                    error <= min(.45, tolerance) and abs(a["position"] - b["position"]) <= .12):
                tracks[a["track"], b["track"]].append((error, a, b))
        paths = []
        for key, path in tracks.items():
            times = [a["recorded"] for _, a, _ in path]
            if len({a["zone"] for _, a, _ in path}) >= 3 and max(times) - min(times) >= 1:
                shift = median(a["recorded"] - b["recorded"] for _, a, b in path)
                paths.append((key, path, shift))
        for (ids, first, left), (others, second, right) in combinations(paths, 2):
            if ids[0] == others[0] or ids[1] == others[1] or abs(left - right) > min(.30, tolerance):
                continue
            joined = sorted(first + second, key=lambda pair: (pair[1]["recorded"], pair[1]["id"]))
            if len(joined) < 8 or joined[-1][1]["recorded"] - joined[0][1]["recorded"] < 6:
                continue
            if not _distinct_routes(first, second):
                continue
            # Each path must also predict every selected crossing on the other.
            if any(abs(a["recorded"] - b["recorded"] - prediction) > tolerance
                   for path, prediction in ((first, right), (second, left)) for _, a, b in path):
                continue
            shift = median(a["recorded"] - b["recorded"] for _, a, b in joined)
            if abs(shift) > max_offset:
                continue
            low, high = min(low, shift), max(high, shift)
            if high - low > tolerance:
                return None
            errors = [abs(a["recorded"] - b["recorded"] - shift) for _, a, b in joined]
            rank = (-len(joined), median(errors), abs(shift), shift)
            if best is None or rank < best[0]:
                best = (rank, shift, joined, errors, [left, right])
    if best is None:
        return None
    rank, shift, joined, errors, estimates = best
    runner = max((row[0] for row in scores if abs(row[2] - shift) > 2 * tolerance), default=0)
    if runner >= .75 * len(joined):
        return None
    anchors = [{"reference": a["id"], "target": b["id"], "residual": round(error, 3)}
               for (_, a, b), error in zip(joined, errors)]
    return {"status": "aligned", "offset": round(shift, 3), "anchors": anchors,
            "residual": round(rank[1], 3), "runner_up": runner,
            "track_offsets": [round(value, 3) for value in estimates], "method": "floor_trajectories"}


def _solve(reference, target, max_offset, tolerance, spatial, scores=None):
    def unresolved(reason, runner=None):
        return {"status": "unresolved", "offset": None, "anchors": [], "runner_up": runner, "reason": reason}

    index = _target_index(target)
    if scores is None:
        scores = _rank_offsets(reference, index, max_offset, tolerance, spatial)
    if not scores or scores[0][0] < 4:
        return unresolved("Too few crossings support one fixed correction.")
    support, residual, offset, pairs = scores[0]
    runner = _runner_support(scores, tolerance)
    if runner and (support - runner < 2 or runner >= 0.75 * support):
        return unresolved("A competing clock correction explains nearly as many crossings.", runner)

    # Chance matches can win the vote while leaving most crossings unexplained.
    # Ignore leading/trailing footage outside the candidate's common time span.
    clocks = ([e["recorded"] for e in reference], [e["recorded"] + offset for e in target])
    start = max(min(stream) for stream in clocks) - tolerance
    end = min(max(stream) for stream in clocks) + tolerance
    comparable = min(sum(start <= time <= end for time in stream) for stream in clocks)
    if 2 * support < comparable:
        return unresolved("Too few crossings in the common time span support this correction.", runner)

    # Fit each half from scratch against the target. Splitting on the reference times
    # before matching prevents the winning offset from selecting its own holdout.
    midpoint = median(e["recorded"] for e in reference)
    cut = bisect_left([e["recorded"] for e in reference], midpoint)
    folds = []
    unique_windows = 0
    for window in (reference[:cut], reference[cut:]):
        ranked = _rank_offsets(window, index, max_offset, tolerance, spatial)
        if not ranked:
            return unresolved("A separate portion of the recording has too little timing evidence.", runner)
        best_count = ranked[0][0]
        agreeing = next((row for row in ranked if row[0] == best_count and abs(row[2] - offset) <= tolerance), None)
        if agreeing is None:
            return unresolved("Separate portions of the recording support different corrections.", runner)
        folds.append(agreeing[2])
        unique_windows += int(_runner_support(ranked, tolerance) < best_count)
    if not unique_windows or abs(folds[0] - folds[1]) > tolerance:
        return unresolved("The timing is ambiguous or inconsistent across the recording.", runner)
    # Transfer each fitted offset to the other window without refitting. Require
    # two distinct crossings at least three seconds apart in that held-out window.
    for window, prediction in ((reference[:cut], folds[1]), (reference[cut:], folds[0])):
        confirmed = _match(window, index, prediction, tolerance, spatial)
        times = [a["recorded"] for _, a, _ in confirmed]
        if len(times) < 2 or max(times) - min(times) < 3:
            return unresolved("The fitted correction failed the held-out crossing check.", runner)

    # Multiple grid lines on one person's path can yield many correlated matches.
    # A return through the same line in the opposite direction is also a new traversal.
    for side in (1, 2):
        tracks = {p[side].get("track", p[side]["id"]) for p in pairs}
        directions = {(p[side]["zone"], p[side]["event"]) for p in pairs}
        if len(tracks) == 1 and not any((zone, "entered") in directions and (zone, "exited") in directions for zone, _ in directions):
            return unresolved("The matches come from a single traversal in one view.", runner)

    if spatial:
        # A single repeatedly used spot adds no independent positional evidence.
        by_zone = defaultdict(list)
        for _, a, b in pairs:
            by_zone[a["zone"]].append((a["position"], b["position"]))
        if not any(all(max(v) - min(v) >= .25 for v in zip(*locations)) for locations in by_zone.values()):
            return unresolved("The matched positions cluster at one spot on the line.", runner)

    anchors = [{"reference": a["id"], "target": b["id"], "residual": round(error, 3)}
               for error, a, b in sorted(pairs, key=lambda pair: pair[1]["recorded"])]
    return {"status": "aligned", "offset": round(offset, 3), "anchors": anchors,
            "residual": round(residual, 3), "runner_up": runner, "window_offsets": [round(x, 3) for x in folds]}


def read_case(path):
    try:
        case = json.loads(path.read_text())
        return _validate_case(case)
    except (KeyError, TypeError, IndexError, ValueError, OverflowError) as error:
        raise ValueError(f"Invalid manifest {path.name}: {error}") from error


def _validate_case(case):
    for key in ("title", "description", "provenance", "source"):
        if not isinstance(case[key], str):
            raise ValueError(f"{key} must be text")
    if not IDENTIFIER.fullmatch(case["id"]):
        raise ValueError("Case ID must contain letters, numbers, dashes or underscores")
    cameras = case["cameras"]
    ids = [camera["id"] for camera in cameras]
    if len(ids) != 2 or len(set(ids)) != 2 or any(not IDENTIFIER.fullmatch(value) for value in ids):
        raise ValueError("Use exactly two cameras with distinct IDs")
    if case.get("detector", "motion") not in {"motion", "yolo"}:
        raise ValueError("Detector must be motion or yolo")
    for camera in cameras:
        if not camera["clips"] or not camera["gates"]:
            raise ValueError("Every camera needs at least one clip and marked line")
        for key in ("door", "presence_region"):
            if key in camera:
                from .door import DoorMonitor, region
                spec = camera[key]
                if not isinstance(spec["zone"], str) or not spec["zone"].strip():
                    raise ValueError("Give each calibrated area a zone name.")
                region(spec["rect"], 10000, 10000)
                if key == "door":
                    DoorMonitor(spec)
        names = set()
        for gate in camera["gates"]:
            zone = gate["zone"]
            if not isinstance(zone, str) or not zone.strip() or zone in names:
                raise ValueError("Give each marked line a unique name within the view")
            names.add(zone)
            a, b = gate["line"]
            for point in (a, b, gate["positive"]):
                if len(point) != 2 or not all(math.isfinite(float(v)) for v in point):
                    raise ValueError(f"Invalid coordinates for {zone}")
            ax, ay = map(float, a)
            bx, by = map(float, b)
            px, py = map(float, gate["positive"])
            if abs((bx-ax)*(py-ay) - (by-ay)*(px-ax)) < 1e-9:
                raise ValueError(f"Select distinct endpoints and an entry side for {zone}")
            ratio = float(gate.get("end_weight_ratio", 1))
            if not math.isfinite(ratio) or ratio <= 0:
                raise ValueError(f"Invalid perspective calibration for {zone}")
        for clip in camera["clips"]:
            if Path(clip["file"]).name != clip["file"] or Path(clip["file"]).suffix.lower() not in {".mp4", ".avi", ".mov", ".mkv"}:
                raise ValueError("Use a video filename in the same directory as the manifest")
            if clip.get("clock_source") == "filename_and_metadata":
                if "recorded_start" in clip or not case.get("recorder_date"):
                    raise ValueError("Specify recorder_date and omit manual start times for timestamped exports")
                continue
            if not math.isfinite(float(clip["recorded_start"])):
                raise ValueError("Clip start must be a finite number of seconds")
    return case


def install_case(manifest_path, data_root):
    """Register a local case for the UI without moving its original footage."""
    case = read_case(manifest_path)
    registry = data_root / "registered"
    registry.mkdir(parents=True, exist_ok=True)
    entry = registry / (case["id"] + ".json")
    write_json(entry, {"manifest": str(manifest_path.resolve())})
    return case["id"]


def find_cases(data_root):
    catalog = {}
    paths = list(sorted((data_root / "cases").glob("*/case.json")))
    logger = logging.getLogger(__name__)
    for entry in sorted((data_root / "registered").glob("*.json")):
        try:
            paths.append(Path(json.loads(entry.read_text())["manifest"]))
        except (OSError, ValueError, KeyError, TypeError) as error:
            logger.warning("Skipping invalid registration %s: %s", entry, error)
    for path in paths:
        try:
            case = read_case(path)
            catalog[case["id"]] = (path, case)
        except (OSError, ValueError) as error:
            logger.warning("Skipping unavailable archive %s: %s", path, error)
    return catalog


def write_json(path, value):
    outfile = NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False)
    temporary = Path(outfile.name)
    try:
        with outfile:
            json.dump(value, outfile, indent=2, allow_nan=False)
            outfile.write("\n")
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def database(path, events):
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.execute(
            """CREATE TABLE IF NOT EXISTS events (
                id TEXT PRIMARY KEY, camera TEXT NOT NULL, zone TEXT NOT NULL, event TEXT NOT NULL,
                recorded REAL NOT NULL, aligned REAL, entity TEXT NOT NULL, group_id TEXT,
                payload TEXT NOT NULL)"""
        )
        connection.execute("CREATE INDEX IF NOT EXISTS events_time ON events(aligned, zone, event)")
        connection.executemany(
            "INSERT INTO events VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [(e["id"], e["camera"], e["zone"], e["event"], e["recorded"], e["aligned"], e["entity"],
              e["group"], json.dumps(e)) for e in events],
        )


def _reuse_clip(previous, old_dir, evidence, camera_id, clip, clip_index, checksum):
    if not previous:
        return None
    camera_parts = [c for c in previous["clips"] if c["camera"] == camera_id]
    if len(camera_parts) < clip_index:
        return None
    old_source = camera_parts[clip_index - 1]
    if old_source["clip"] != clip["file"] or old_source.get("sha256") != checksum:
        return None
    prefix = f"{camera_id}-{clip_index}-"
    events = [dict(e) for e in previous["events"] if e["camera"] == camera_id and e["id"].startswith(prefix)]
    delta = float(clip["recorded_start"]) - old_source["recorded_start"]
    names = [event["id"] + suffix for event in events for suffix in (".jpg", "-crop.jpg")]
    for name in names:
        path = old_dir / "evidence" / name
        if not path.is_file() or digest(path) != previous["evidence_sha256"].get(name):
            return None
    for name in names:
        image = (old_dir / "evidence" / name).read_bytes()
        if sha256(image).hexdigest() != previous["evidence_sha256"][name]:
            raise ValueError("Evidence changed during reuse. Run a fresh analysis.")
        (evidence / name).write_bytes(image)
    for event in events:
        for field in ("recorded", "evidence_recorded"):
            event[field] = round(event[field] + delta, 3)
    return events, {**old_source, "recorded_start": float(clip["recorded_start"])}


def reconstruct(manifest_path, data_root, offset_bound=900, extra_target_shift=0, reuse_detections=False):
    manifest_bytes = manifest_path.read_bytes()
    case = _validate_case(json.loads(manifest_bytes))
    manifest_hash = sha256(manifest_bytes).hexdigest()
    token = uuid4().hex[:14]
    directory = data_root / "runs" / case["id"] / token
    weights_hash = None
    weights_stamp = None
    if case.get("detector") == "yolo":
        requested = Path(case.get("weights", "yolo11n.pt"))
        choices = [manifest_path.parent / requested, data_root / requested, requested]
        # Earlier browser imports saved the machine-specific path to the standard detector.
        if case.get("time_basis") in {"recorder", "relative"} and requested.name == "yolo11n.pt":
            choices.append(data_root / "yolo11n.pt")
        weights = next((path for path in choices if path.is_file()), None)
        if weights is None:
            raise ValueError(f"Local YOLO weights are missing: {requested}. Supply the installed checkpoint.")
        case["weights"] = str(weights.resolve())
        weights_stamp = stamp(weights)
        weights_hash = digest(weights)
    packages = ["numpy", "opencv-python"]
    if case.get("detector") == "yolo":
        packages += ["ultralytics", "torch", "lap"]
    environment = {name: version(name) for name in packages}
    identity = {"revision": 2, "packages": environment, "manifest": manifest_hash, "weights": weights_hash}
    previous = latest_run(data_root, case["id"]) if reuse_detections else None
    if previous and previous.get("detector_inputs") != identity:
        previous = None
    directory.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".pending-", dir=directory.parent) as temporary:
        stage = Path(temporary) / token
        result = _reconstruct(manifest_path, case, stage, offset_bound, extra_target_shift, previous, directory.parent)
        if weights_hash:
            from .appearance import build
            result["appearance_index"] = build(stage, result["events"], weights, weights_hash)
        if digest(manifest_path) != manifest_hash or (weights_stamp and stamp(weights) != weights_stamp):
            raise ValueError("The manifest or model changed during indexing. Retry with stable inputs.")
        for clip in result["clips"]:
            if stamp(manifest_path.parent / clip["clip"]) != clip["source_stamp"]:
                raise ValueError(f"{clip['clip']} changed during indexing.")
        result.update(manifest_sha256=manifest_hash, weights_sha256=weights_hash, detector_inputs=identity)
        write_json(stage / "result.json", result)
        stage.rename(directory)
    write_json(directory.parent / "latest.json", {"run": token})
    return result


def _reconstruct(manifest_path, case, directory, offset_bound, extra_target_shift, previous, runs):
    start = monotonic()
    token = directory.name
    evidence = directory / "evidence"
    evidence.mkdir(parents=True)
    events, clips = [], []
    reference, target = [item["id"] for item in case["cameras"]]
    for camera in case["cameras"]:
        for index, source_clip in enumerate(camera["clips"], 1):
            clip = dict(source_clip)
            if clip.get("clock_source") == "filename_and_metadata":
                clip["recorded_start"] = recorder_start(manifest_path.parent / clip["file"], case["recorder_date"])
            if camera["id"] == target and extra_target_shift:
                clip["recorded_start"] = float(clip["recorded_start"]) + extra_target_shift
            path = manifest_path.parent / clip["file"]
            original = stamp(path)
            checksum = digest(path)
            cached = None
            if previous:
                cached = _reuse_clip(previous, runs / previous["run"], evidence, camera["id"], clip, index, checksum)
            if cached is None:
                found, source = process_clip(manifest_path.parent, camera, clip, index,
                                             case.get("detector", "motion"), evidence,
                                             case.get("weights", "yolo11n.pt"))
            else:
                found, source = cached
                mark_floor_positions(found, camera["gates"])
            source["reused_from_run"] = previous["run"] if cached else None
            if stamp(path) != original:
                raise ValueError(f"{path.name} changed during indexing. Retry with a stable recording.")
            source.update(sha256=checksum, source_stamp=original)
            events.extend(found)
            clips.append(source)
    alignment = reconcile(events, reference, target, max_offset=offset_bound, clips=clips)
    lookup = {item["id"]: item for item in events}
    for event in events:
        event["group"] = None
        event["entity"] = event["track"]
        correction = 0 if event["camera"] == reference else alignment["offset"]
        event["aligned"] = round(event["recorded"] + correction, 3) if correction is not None else None
    for index, match in enumerate(alignment["anchors"], 1):
        a, b = lookup[match["reference"]], lookup[match["target"]]
        a["group"] = b["group"] = f"anchor-{index}"
        a["entity"] = b["entity"] = f"match-{index}"
    identities = defaultdict(set)
    for match in alignment["anchors"]:
        a, b = lookup[match["reference"]], lookup[match["target"]]
        for event in (a, b):
            identities[event["track"]].add(event["entity"])
    for event in events:
        matches = identities[event["track"]]
        if len(matches) == 1:
            event["entity"] = next(iter(matches))
    events.sort(key=lambda event: (event["recorded"], event["camera"]))
    result = {
        "id": case["id"], "run": token, "title": case["title"], "description": case["description"],
        "provenance": case["provenance"], "source": case["source"], "detector": case.get("detector", "motion"),
        "reference": reference, "target": target, "clips": clips, "alignment": alignment,
        "alignment_version": ALIGNMENT_VERSION, "pipeline_revision": 3,
        "extra_target_shift": extra_target_shift, "search_limit_seconds": offset_bound,
        "coverage": intervals(clips, reference, alignment["offset"]),
        "evidence_sha256": {p.name: digest(p) for p in sorted(evidence.glob("*.jpg"))},
        "events": events, "elapsed": round(monotonic() - start, 2),
    }
    if "time_basis" in case:
        result["time_basis"] = case["time_basis"]
    database(directory / "events.sqlite", events)
    return result


def latest_run(data_root, case):
    directory = data_root / "runs" / case
    pointer = directory / "latest.json"
    if not pointer.exists():
        return None
    try:
        token = json.loads(pointer.read_text())["run"]
        if not IDENTIFIER.fullmatch(token):
            raise ValueError("Invalid saved run identifier")
        result = json.loads((directory / token / "result.json").read_text())
        if not isinstance(result, dict):
            raise ValueError("Invalid saved result")
    except (OSError, ValueError, KeyError, TypeError) as error:
        logging.getLogger(__name__).warning("Archive %s needs re-indexing: %s", case, error)
        return None
    # Version 3 used the same event schema and remains valid as a historical run.
    return result if result.get("alignment_version") in (3, ALIGNMENT_VERSION) else None
