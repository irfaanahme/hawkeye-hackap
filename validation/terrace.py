"""Run the fixed six-pair outdoor EPFL validation through the normal reconstruction pipeline."""
import argparse
import json
from pathlib import Path
import subprocess
import sys

import cv2
from imageio_ffmpeg import get_ffmpeg_exe

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from hawkeye.engine import reconstruct, write_json
from hawkeye.research import make_gates, read_ground_calibration, SOURCE


TITLES = {
    "same-early": "EPFL terrace · matching footage",
    "unrelated-early": "EPFL terrace · different takes",
}


def export(source, destination, start, duration, fps):
    subprocess.run([get_ffmpeg_exe(), "-nostdin", "-loglevel", "error", "-y", "-ss", str(start),
                    "-i", str(source), "-t", str(duration), "-vf", f"fps={fps}", "-an", "-c:v",
                    "libx264", "-threads", "2", "-crf", "30", "-pix_fmt", "yuv420p", str(destination)], check=True)
    reader = cv2.VideoCapture(str(destination))
    try:
        frames = round(reader.get(cv2.CAP_PROP_FRAME_COUNT))
        if frames != duration * fps or abs(reader.get(cv2.CAP_PROP_FPS) - fps) > .01:
            raise RuntimeError(f"Incomplete export {destination}: {frames} frames")
    finally:
        reader.release()


def run(sources, work, weights):
    work.mkdir(parents=True, exist_ok=True)
    matrices = read_ground_calibration(sources / "calibration-terrace.txt")
    cameras = {}
    for take, index in ((1, 0), (1, 1), (2, 1)):
        source = sources / f"terrace{take}-c{index}.avi"
        for window, (start, fps, correction) in enumerate(((20, 6, 137.25), (85, 5, -61.5))):
            parts = [(0, 40)]
            if window:
                gap = 14 if index == 0 else 24
                parts = [(0, gap), (gap + 2, 40)]
            clips = []
            for left, right in parts:
                file = f"t{take}-c{index}-w{window}-{left}.mp4"
                export(source, work / file, start + left, right - left, fps)
                clips.append({"file": file, "recorded_start": 72000 + start + left - index * correction})
            gates = make_gates(matrices, index, (0, 1))
            for gate in gates:
                gate["zone"] = gate["zone"].replace("Lab grid", "Terrace grid")
            cameras[take, index, window] = {"id": "AB"[index], "gates": gates, "clips": clips}

    reports = []
    for label, wa, take, wb, expected in (
        ("same-early", 0, 1, 0, 137.25), ("same-late", 1, 1, 1, -61.5),
        ("disjoint-early-late", 0, 1, 1, None), ("disjoint-late-early", 1, 1, 0, None),
        ("unrelated-early", 0, 2, 0, None), ("unrelated-late", 1, 2, 1, None),
    ):
        case = {"id": "terrace-" + label, "title": TITLES.get(label, label), "description": "Outdoor held-out test",
                "provenance": SOURCE, "source": "research", "detector": "yolo", "weights": str(weights.resolve()),
                "cameras": [cameras[1, 0, wa], cameras[take, 1, wb]]}
        manifest = work / f"{label}.json"
        write_json(manifest, case)
        result = reconstruct(manifest, work)
        alignment = result["alignment"]
        measured = alignment["offset"]
        report = {"case": label, "expected": expected, "measured": measured, "events": len(result["events"]),
                  "anchors": len(alignment["anchors"]), "reason": alignment.get("reason"),
                  "pass": measured is None if expected is None else measured is not None and abs(measured-expected) <= .55}
        reports.append(report)
        write_json(work / "scores.json", reports)
        print(json.dumps(report), flush=True)
    return reports


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sources", type=Path)
    parser.add_argument("work", type=Path)
    parser.add_argument("--weights", type=Path, required=True)
    args = parser.parse_args()
    run(args.sources, args.work, args.weights)
