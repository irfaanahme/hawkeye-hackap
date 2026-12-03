"""Portable, run-specific evidence reports and source integrity checks."""
from csv import writer
from hashlib import file_digest, sha256
from html import escape
from io import StringIO
import json
from pathlib import Path
from tempfile import NamedTemporaryFile
from zipfile import ZipFile, ZIP_DEFLATED


def digest(path):
    with path.open("rb") as handle:
        return file_digest(handle, "sha256").hexdigest()


def stamp(path):
    s = path.stat()
    return s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns


def intervals(clips, reference, offset):
    by_camera = {}
    for clip in clips:
        start = clip["recorded_start"]
        by_camera.setdefault(clip["camera"], []).append((start, start + clip["duration"]))
    coverage, gaps = {}, {}
    for camera, spans in by_camera.items():
        merged = []
        for start, end in sorted(spans):
            if merged and start <= merged[-1][1] + .001:
                merged[-1][1] = max(merged[-1][1], end)
            else:
                merged.append([start, end])
        coverage[camera] = merged
        gaps[camera] = [[round(x[1], 3), round(y[0], 3)] for x, y in zip(merged, merged[1:])]
    common = None
    if offset is not None:
        other = next(camera for camera in coverage if camera != reference)
        common = []
        for start, end in coverage[reference]:
            for raw_a, raw_b in coverage[other]:
                a, b = max(start, raw_a + offset), min(end, raw_b + offset)
                if a < b:
                    common.append([round(a, 3), round(b, 3)])
    return {"recorder_intervals": coverage, "recorder_gaps": gaps, "common_intervals": common}


def clock(value, relative=False):
    if value is None:
        return ""
    ms = round(value * 1000)
    if relative:
        h, remainder = divmod(abs(ms), 3_600_000)
        m, remainder = divmod(remainder, 60_000)
        return f"{'−' if ms < 0 else ''}{h:02}:{m:02}:{remainder / 1000:06.3f}"
    day, t = divmod(ms, 86_400_000)
    h, t = divmod(t, 3_600_000)
    m, t = divmod(t, 60_000)
    prefix = f"D{day:+d} " if day else ""
    return f"{prefix}{h:02}:{m:02}:{t / 1000:06.3f}"


def timeline(result):
    if result["alignment"]["offset"] is None:
        return sorted(result["events"], key=lambda e: (e["camera"], e["recorded"], e["id"]))
    return sorted(result["events"], key=lambda e: (e["aligned"], e["id"]))


def csv_rows(events, relative=False):
    data = StringIO(newline="")
    out = writer(data)
    out.writerow(("camera", "clip", "zone", "event", "recorder_seconds", "reference_seconds",
                  "evidence_frame_clip_seconds", "match_group", "frame", "Reconciled_Time", "Entity_ID", "Event_Type", "Camera_ID"))
    for e in events:
        row = [e["camera"], e["clip"], e["zone"], e["event"], e["recorded"], e["aligned"],
               e["clip_seconds"], e["group"], f"evidence/{e['id']}.jpg", clock(e["aligned"], relative), e["entity"], e["event"], e["camera"]]
        out.writerow(["'" + v if isinstance(v, str) and v.lstrip().startswith(("=", "+", "-", "@")) else v for v in row])
    return data.getvalue()


def report_html(result, events):
    align = result["alignment"]
    offset = align["offset"]
    relative = result.get("time_basis") == "relative"
    basis = "clip time" if relative else "recorder time"
    status = (f"Add {offset:+.3f} seconds to camera {result['target']} to use camera {result['reference']} {basis}."
              if offset is not None else align["reason"])
    event_map = {e["id"]: e for e in events}
    lines = ['<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width">',
             '<title>HawkEye evidence report</title><style>body{max-width:66rem;margin:3vw auto;padding:1rem;font:16px/1.5 system-ui}img{max-width:100%;width:18rem}figure{margin:0}section{display:flex;flex-wrap:wrap;gap:1rem}table{border-collapse:collapse}td,th{padding:.4rem;text-align:left;border-bottom:1px solid #ccc}small{overflow-wrap:anywhere}</style>',
             f"<h1>{escape(result['title'])}</h1><p>{escape(status)}</p>",
             f"<p>{len(events)} camera observations · {len(align['anchors'])} matched crossings · Run {escape(result['run'])}</p>",
             '<p><a href="timeline.csv">Timeline CSV</a> · <a href="result.json">Run data and source checksums</a></p>']
    if offset is None and align.get("review"):
        lines.append(f"<p>{escape(align['review']['text'])}</p>")
    if relative:
        lines.append("<p>Time zero is the first frame of each source clip. Aligned times use the first frame of Camera A.</p>")
    if align.get("method") == "floor_trajectories":
        shifts = " and ".join(f"{v:+.3f} s" for v in align["track_offsets"])
        lines.append(f"<p>Two different paths across the calibrated floor gave corrections of {shifts}. "
                     "Each path predicted the crossing times on the other. The paired images below show the evidence.</p>")
    elif offset is not None:
        methods = {"crossing_times": "crossing times and directions",
                   "crossing_times_and_positions": "crossing times, directions and positions on the marked lines"}
        method = methods.get(align.get("method"), "crossing times")
        windows = ", ".join(f"{v:+.3f} s" for v in align.get("window_offsets", []))
        lines.append(f"<p>Estimated from {method}. The two time windows gave {windows}. "
                     f"The best competing correction matched {align['runner_up']} crossings.</p>")
    lines.append("<h2>Source recordings</h2><ul>")
    for c in result["clips"]:
        lines.append(f"<li>{escape(c['camera'])} · {escape(c['clip'])} · {c['frames']} frames at {c['fps']} fps"
                     f"<br><small>SHA-256 {escape(c['sha256'])}</small></li>")
    lines.append("</ul>")
    for cam, gaps in result["coverage"]["recorder_gaps"].items():
        for start, end in gaps:
            lines.append(f"<p>Camera {escape(cam)} recording gap {clock(start)} to {clock(end)} on its recorder.</p>")
    if align["anchors"]:
        lines.append("<h2>Matched crossings</h2>")
    for n, anchor in enumerate(align["anchors"], 1):
        lines.append(f"<h3>Crossing {n}</h3><section>")
        for key in ("reference", "target"):
            e = event_map[anchor[key]]
            img = f"evidence/{e['id']}.jpg"
            lines.append(f'<figure><a href="{img}"><img loading="lazy" src="{img}" alt="Evidence from camera {escape(e["camera"])}"></a>'
                         f'<figcaption>{escape(e["camera"])} · {clock(e["recorded"], relative)} · {escape(e["zone"])}</figcaption></figure>')
        lines.append("</section>")
    lines.append(f"<h2>Observations</h2><table><tr><th>Camera</th><th>{basis.capitalize()}</th><th>Reference</th><th>Event</th><th>Evidence</th></tr>")
    for e in events:
        lines.append(f"<tr><td>{escape(e['camera'])}</td><td>{clock(e['recorded'], relative)}</td><td>{clock(e['aligned'], relative)}</td>"
                     f"<td>{escape(e['event'])} · {escape(e['zone'])}</td>"
                     f"<td><a href=\"evidence/{e['id']}.jpg\">Frame</a> · <a href=\"evidence/{e['id']}-crop.jpg\">Crop</a></td></tr>")
    return "\n".join(lines) + "</table></html>"


def make_report(run_dir, result):
    if "evidence_sha256" not in result:
        raise ValueError("Re-index the recordings to export a verified evidence report.")
    path = run_dir / "report-v2.zip"
    if path.is_file():
        return path
    with NamedTemporaryFile(dir=run_dir, suffix=".zip", delete=False) as handle:
        temporary = Path(handle.name)
    try:
        events = timeline(result)
        with ZipFile(temporary, "w", compression=ZIP_DEFLATED, compresslevel=1) as archive:
            archive.writestr("index.html", report_html(result, events))
            archive.writestr("timeline.csv", csv_rows(events, result.get("time_basis") == "relative"))
            archive.writestr("result.json", json.dumps(result, indent=2))
            for name, expected in result["evidence_sha256"].items():
                data = (run_dir / "evidence" / name).read_bytes()
                if sha256(data).hexdigest() != expected:
                    raise ValueError(f"Evidence changed since indexing: {name}")
                archive.writestr("evidence/" + name, data)
        temporary.replace(path)
        return path
    finally:
        temporary.unlink(missing_ok=True)


def verify_run(manifest, run_dir, result):
    """Verify original media, saved evidence, and the SQLite index against this run."""
    import sqlite3
    from contextlib import closing

    if "evidence_sha256" not in result:
        raise ValueError("Re-index the recordings to establish their checksums.")
    issues = []
    if result.get("manifest_sha256") and digest(manifest) != result["manifest_sha256"]:
        issues.append("The case manifest changed since indexing.")
    for clip in result["clips"]:
        path = manifest.parent / clip["clip"]
        if not path.is_file() or digest(path) != clip["sha256"]:
            issues.append(f"Missing or changed source: {clip['clip']}")
    for name, expected in result["evidence_sha256"].items():
        path = run_dir / "evidence" / name
        if not path.is_file() or digest(path) != expected:
            issues.append(f"Missing or changed evidence: {name}")
    expected_rows = {e["id"]: e for e in result["events"]}
    try:
        uri = (run_dir / "events.sqlite").resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True)) as connection:
            if result.get("appearance_index"):
                count, invalid = connection.execute(
                    "SELECT COUNT(*), COUNT(CASE WHEN length(vector_f32le) != dimensions * 4 OR dimensions <= 0 THEN 1 END) FROM visual_embeddings"
                ).fetchone()
                if invalid or count != result["appearance_index"]["count"]:
                    issues.append("Appearance feature index is incomplete.")
            if connection.execute("PRAGMA quick_check").fetchone() != ("ok",):
                issues.append("The SQLite integrity check failed.")
            for row in connection.execute("SELECT id, camera, zone, event, recorded, aligned, entity, group_id, payload FROM events"):
                key, *values, payload = row
                expected = expected_rows.pop(key, None)
                if not expected or json.loads(payload) != expected or values != [
                    expected[k] for k in ("camera", "zone", "event", "recorded", "aligned", "entity", "group")
                ]:
                    issues.append(f"Index mismatch for {key}")
            if expected_rows:
                issues.append(f"Missing {len(expected_rows)} index rows.")
    except (ValueError, sqlite3.Error) as error:
        issues.append(str(error))
    return {"verified": not issues, "run": result["run"], "clips": len(result["clips"]),
            "evidence_files": len(result["evidence_sha256"]), "observations": len(result["events"]), "issues": issues}


def moment(result, reference_seconds):
    """Seek both source recordings to the same instant on the reference clock."""
    from math import isfinite
    if not isfinite(reference_seconds):
        raise ValueError("Choose a finite time in seconds on the reference clock.")
    views = []
    for camera in (result["reference"], result["target"]):
        offset = 0 if camera == result["reference"] else result["alignment"]["offset"]
        recorded = None if offset is None else reference_seconds - offset
        matches = []
        if recorded is not None:
            for c in result["clips"]:
                relative = recorded - c["recorded_start"]
                if c["camera"] == camera and 0 <= relative < c["duration"]:
                    matches.append({"clip": c["clip"], "clip_seconds": round(relative, 3), "sha256": c.get("sha256")})
        status = "available" if matches else "unresolved" if recorded is None else "no_recording"
        views.append({"camera": camera, "status": status, "recorder_seconds": recorded, "clips": matches})
    return {"run": result["run"], "reference_seconds": reference_seconds, "views": views}
