"""Create a local two-camera case by marking one shared physical line in each view."""
import os
from pathlib import Path
from shutil import copy2
from tempfile import TemporaryDirectory
from uuid import uuid4

import cv2

from .calibration import floor_grid
from .engine import read_case, write_json
from .query import parse_clock


def gate(points):
    if len(points) != 3 or any(len(p) != 2 or not all(0 <= v <= 1 for v in p) for p in points):
        raise ValueError("Specify two endpoints and one entry-side point inside the image.")
    (ax, ay), (bx, by), (px, py) = points
    length = ((bx - ax) ** 2 + (by - ay) ** 2) ** .5
    if length < .02 or abs((bx - ax) * (py - ay) - (by - ay) * (px - ax)) < .005 * length:
        raise ValueError("Space the two endpoints apart and place the third point clearly on the entry side.")
    return {"zone": "Shared crossing", "shared": True, "ordered_endpoints": True, "line": points[:2], "positive": points[2]}


def mark(source, camera, floor=False):
    reader = cv2.VideoCapture(str(source))
    try:
        ok, frame = reader.read()
        if not ok:
            raise ValueError(f"Cannot decode {source.name}.")
    finally:
        reader.release()
    scale = min(1., 1050 / frame.shape[1], 680 / frame.shape[0])
    frame = cv2.resize(frame, None, fx=scale, fy=scale)
    h, w = frame.shape[:2]
    points = []
    count = 4 if floor else 3
    title = f"Camera {camera} - calibrate ground"
    cv2.namedWindow(title, cv2.WINDOW_AUTOSIZE)

    def click(event, x, y, flags, userdata):
        if event == cv2.EVENT_LBUTTONDOWN and len(points) < count:
            points.append((x, y))

    cv2.setMouseCallback(title, click)
    hint = ("Click the same 4 ground corners in the same sequence in A and B." if floor else
            "Click the same start, end and entry side in both views.")
    try:
        while True:
            preview = frame.copy()
            for point in points:
                cv2.circle(preview, point, 5, (40, 220, 240), -1)
            if floor:
                for i, point in enumerate(points):
                    cv2.putText(preview, str(i + 1), point, cv2.FONT_HERSHEY_SIMPLEX, .7, (255, 255, 255), 2)
                    if i:
                        cv2.line(preview, points[i-1], point, (40, 220, 240), 2)
                if len(points) == count:
                    cv2.line(preview, points[-1], points[0], (40, 220, 240), 2)
            elif len(points) >= 2:
                cv2.line(preview, *points[:2], (40, 220, 240), 2)
            for i, text in enumerate((hint, "Enter: save   R: reset   Esc: cancel")):
                cv2.putText(preview, text, (8, 20 + 23*i), cv2.FONT_HERSHEY_SIMPLEX, .45, (0, 0, 0), 3)
                cv2.putText(preview, text, (8, 20 + 23*i), cv2.FONT_HERSHEY_SIMPLEX, .45, (245, 245, 245), 1)
            cv2.imshow(title, preview)
            key = cv2.waitKey(30) & 255
            if key == 27 or cv2.getWindowProperty(title, cv2.WND_PROP_VISIBLE) < 1:
                raise ValueError("Canceled camera setup.")
            if key in (ord("r"), ord("R")):
                points.clear()
            if key in (10, 13) and len(points) == count:
                try:
                    normalized = [(x / w, y / h) for x, y in points]
                    return floor_grid(normalized) if floor else gate(normalized)
                except ValueError as error:
                    points.clear()
                    hint = str(error)
    finally:
        cv2.destroyAllWindows()


def import_pair(data, sources, starts, title, weights, marker=mark, gate_count=1, floor=False):
    sources = [p.resolve(strict=True) for p in sources]
    if sources[0].samefile(sources[1]):
        raise ValueError("Select a different camera recording for the second view.")
    times = [parse_clock(start) for start in starts]
    weights = weights.resolve(strict=True)
    if gate_count < 1:
        raise ValueError("Mark at least one shared crossing.")
    case_id = "local-" + uuid4().hex[:12]
    cases = data / "cases"
    cases.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=cases) as tmp:
        folder = Path(tmp) / "case"
        folder.mkdir()
        cameras = []
        for label, source, start in zip("AB", sources, times):
            name = label + source.suffix.lower()
            if source.suffix.lower() not in {".mp4", ".avi", ".mov", ".mkv"}:
                raise ValueError(f"Unsupported file type {source.suffix}.")
            linked = folder / name
            if os.name == "nt":
                # Windows may require extra privileges for symlinks; a hard link is local to a volume.
                try:
                    linked.hardlink_to(source)
                except OSError:
                    copy2(source, linked)
            else:
                linked.symlink_to(source)
            if floor:
                gates = marker(source, label, floor=True)
            else:
                gates = []
                for i in range(1, gate_count + 1):
                    name_in_view = f"{label} / crossing {i} of {gate_count}"
                    marked = marker(source, name_in_view)
                    gates.append({**marked, "zone": f"Shared crossing {i}"})
            cameras.append({"id": label, "gates": gates,
                            "clips": [{"file": name, "recorded_start": start}]})
        manifest = folder / "case.json"
        model = weights.relative_to(data.resolve()) if weights.is_relative_to(data.resolve()) else weights
        write_json(manifest, {"id": case_id, "title": title, "description": "Two locally supplied recordings.",
                              "provenance": "User-supplied camera recordings and marked crossing.",
                              "source": "local", "detector": "yolo", "weights": model.as_posix(), "cameras": cameras})
        read_case(manifest)
        folder.rename(cases / case_id)
    return case_id
