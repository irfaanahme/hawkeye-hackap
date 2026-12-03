"""Reproduce the local EPFL laboratory benchmark from the lab's originals."""

from pathlib import Path
import json
import subprocess

from imageio_ffmpeg import get_ffmpeg_exe
import numpy as np

CASE_ID = "epfl-lab-archive"
CAMERAS = (1, 3)
SOURCE = "https://www.epfl.ch/labs/cvlab/data/data-pom-index-php/"


def read_ground_calibration(path):
    """EPFL's H maps image pixels to the ground plane; gates need the inverse."""
    sections = path.read_text().split("# Ground plane homography")[1:]
    return [np.linalg.inv(np.loadtxt(section.strip().splitlines()[:3])) for section in sections]


def make_gates(matrices, index, cameras=CAMERAS):
    def project(camera, x, y):
        p = matrices[camera] @ (x, y, 1)
        return float(p[0] / p[2] / 360), float(p[1] / p[2] / 288)

    gates = []
    for axis, values in enumerate(([100, 130, 160, 190, 220, 250], [130, 160, 190, 220, 250])):
        for value in values:
            def world(other):
                return (value, other) if axis == 0 else (other, value)

            valid = []
            for other in range(65, 301, 5):
                views = [project(camera, *world(other)) for camera in cameras]
                if all(0.04 < x < 0.96 and 0.28 < y < 0.98 for x, y in views):
                    valid.append(other)
            if len(valid) < 13:
                continue
            a, b = min(valid), max(valid)
            midpoint = (a + b) / 2
            target = (value + 20, midpoint) if axis == 0 else (midpoint, value + 20)
            gates.append({
                "zone": f"Lab grid {'XY'[axis]}{value}", "shared": True, "ordered_endpoints": True,
                "line": [project(index, *world(t)) for t in (a, b)],
                "positive": project(index, *target),
            })
    return gates


def prepare_research(source_folder, data_root, weights):
    """Convert camera 1 and 3 into fragmented 6 fps recorder exports."""
    directory = data_root / "cases" / CASE_ID
    directory.mkdir(parents=True, exist_ok=True)
    weights = weights.resolve()
    if not weights.is_file():
        raise ValueError("Download the YOLO11 nano weights and pass their path with --weights.")
    matrices = read_ground_calibration(source_folder / "calibration-6p.txt")
    cameras = []
    ffmpeg = get_ffmpeg_exe()
    for side, index in enumerate(CAMERAS):
        camera = "AB"[side]
        cutoff = 25.5 if side == 0 else 39.5
        source = source_folder / f"6p-c{index}.avi"
        if not source.is_file():
            raise ValueError(f"Missing original {source.name} from the EPFL laboratory dataset.")
        clips = []
        for begin, end in [(0, cutoff), (cutoff + 2, 56)]:
            name = f"epfl-c{index}-{len(clips) + 1}.mp4"
            subprocess.run([
                ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", "-y", "-i", str(source),
                "-ss", str(begin), "-t", str(end - begin), "-an", "-vf", "fps=6", "-c:v", "libx264",
                "-threads", "2", "-crf", "30", "-pix_fmt", "yuv420p", "-movflags", "+faststart",
                str(directory / name),
            ], check=True)
            clips.append({"file": name, "recorded_start": 20 * 3600 + begin + (83 if side else 0)})
        cameras.append({"id": camera, "gates": make_gates(matrices, index), "clips": clips})
    case = {
        "id": CASE_ID,
        "title": "EPFL laboratory",
        "description": "Two genuine laboratory views at 6 fps, exported with an injected recorder clock difference and two-second gaps.",
        "provenance": f"EPFL CVLab, Multi-camera Pedestrian Videos, six-person laboratory sequence. Local research validation. {SOURCE}",
        "source": "research", "detector": "yolo", "weights": str(weights), "cameras": cameras,
    }
    truth = {"offset_b_to_a": -83, "reason": "Injected offset on the originally synchronized EPFL views"}
    (directory / "truth.json").write_text(json.dumps(truth, indent=2) + "\n")
    manifest = directory / "case.json"
    manifest.write_text(json.dumps(case, indent=2) + "\n")
    return manifest
