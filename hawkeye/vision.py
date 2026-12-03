"""Extract timestamped crossing events and preserve the frames that support them."""

from dataclasses import dataclass, field
from itertools import count
from math import hypot
from pathlib import Path

from .door import DoorMonitor, region

import cv2
import numpy as np


def mark_floor_positions(events, gates):
    # A name alone cannot tell whether a line position was perspective-corrected.
    calibrated = {g["zone"] for g in gates if g.get("ordered_endpoints") and "end_weight_ratio" in g}
    for event in events:
        if event["zone"] in calibrated and event.get("position") is not None:
            event["projective_position"] = True


@dataclass
class Gate:
    zone: str
    shared: bool
    line: tuple
    positive: tuple
    ordered: bool = False
    end_weight_ratio: float = 1.0

    @classmethod
    def from_manifest(cls, item):
        line = tuple(tuple(float(value) for value in point) for point in item["line"])
        positive = tuple(float(value) for value in item["positive"])
        return cls(item["zone"], item.get("shared", False), line, positive,
                   item.get("ordered_endpoints", False), float(item.get("end_weight_ratio", 1.0)))

    def measure(self, xy, width, height):
        (ax, ay), (bx, by) = [(x * width, y * height) for x, y in self.line]
        dx, dy = bx - ax, by - ay
        squared = dx * dx + dy * dy
        if squared < 1:
            raise ValueError(f"Gate {self.zone} needs two distinct line endpoints")
        test = dx * (self.positive[1] * height - ay) - dy * (self.positive[0] * width - ax)
        side = dx * (xy[1] - ay) - dy * (xy[0] - ax)
        along = ((xy[0] - ax) * dx + (xy[1] - ay) * dy) / squared
        return side * (1 if test >= 0 else -1) / squared**0.5, along


@dataclass
class Track:
    last_seen: float
    gates: dict = field(default_factory=dict)


def foot(box):
    x1, _, x2, y2 = box
    return (x1 + x2) / 2, y2


def foreground(frame, background):
    difference = cv2.absdiff(frame, background).max(axis=2)
    mask = np.uint8(difference >= 29) * 255
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((2, 2), np.uint8))
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((9, 5), np.uint8))
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    height, width = frame.shape[:2]
    boxes = []
    for contour in contours:
        x, y, w, h = cv2.boundingRect(contour)
        if not (0.08 * height <= h <= 0.43 * height and 0.013 * width <= w <= 0.20 * width):
            continue
        if cv2.contourArea(contour) < h * w * 0.27:
            continue
        boxes.append((x, y, x + w, y + h))
    return boxes


class MotionTracker:
    def __init__(self, background):
        self.background = background
        self.current = {}
        self.ids = count(1)

    def detect(self, frame, t):
        self.current = {key: value for key, value in self.current.items() if t - value[1] < 0.8}
        boxes = foreground(frame, self.background)
        pairs = []
        for key, (position, seen_at) in self.current.items():
            for index, box in enumerate(boxes):
                point = foot(box)
                distance = hypot(point[0] - position[0], point[1] - position[1])
                bound = frame.shape[1] * (0.046 + (t - seen_at) * 0.21)
                if distance <= bound:
                    pairs.append((distance, key, index))
        taken, labels = set(), {}
        for _, key, index in sorted(pairs):
            if key in taken or index in labels:
                continue
            taken.add(key)
            labels[index] = key
        results = []
        for index, box in enumerate(boxes):
            key = labels[index] if index in labels else next(self.ids)
            self.current[key] = (foot(box), t)
            results.append((key, box))
        return results


def motion_tracker_for(source):
    reader = cv2.VideoCapture(str(source))
    try:
        length = round(reader.get(cv2.CAP_PROP_FRAME_COUNT))
        samples = []
        for index in np.linspace(0, max(length - 1, 0), 21, dtype=int):
            reader.set(cv2.CAP_PROP_POS_FRAMES, int(index))
            ok, frame = reader.read()
            if ok:
                samples.append(frame)
        if not samples:
            raise ValueError(f"No readable frames in {Path(source).name}")
        return MotionTracker(np.uint8(np.median(np.stack(samples), axis=0)))
    finally:
        reader.release()


class PersonDetector:
    def __init__(self, weights):
        try:
            from ultralytics import YOLO
        except ImportError as error:
            raise ValueError("Install requirements-vision.txt for the YOLO detector.") from error
        self.model = YOLO(weights)

    def detect(self, frame, _):
        result = self.model.track(
            frame, persist=True, classes=[0], tracker="bytetrack.yaml", imgsz=416,
            device="cpu", conf=0.22, verbose=False,
        )[0]
        if result.boxes is None or result.boxes.id is None:
            return []
        return list(zip(
            result.boxes.id.int().cpu().tolist(),
            [tuple(row) for row in result.boxes.xyxy.int().cpu().tolist()],
        ))


def evidence_images(frame, box, directory, key):
    x1, y1, x2, y2 = box
    h, w = frame.shape[:2]
    margin = max(5, round((y2 - y1) * 0.12))
    crop = frame[max(0, y1 - margin):min(h, y2 + margin), max(0, x1 - margin):min(w, x2 + margin)]
    if not crop.size or not cv2.imwrite(str(directory / f"{key}-crop.jpg"), crop):
        raise OSError("Could not save the evidence crop. Check free space and directory permissions.")
    overlay = frame.copy()
    cv2.rectangle(overlay, (x1, y1), (x2, y2), (204, 226, 125), 2, cv2.LINE_AA)
    if not cv2.imwrite(str(directory / f"{key}.jpg"), overlay):
        raise OSError("Could not save the evidence frame. Check free space and directory permissions.")


def process_clip(directory, camera, clip, clip_index, detector, evidence_dir, weights):
    source = directory / clip["file"]
    if not source.is_file():
        raise ValueError(f"Missing clip: {source.name}")
    gates = [Gate.from_manifest(entry) for entry in camera["gates"]]
    door = DoorMonitor(camera["door"]) if camera.get("door") else None
    presence = camera.get("presence_region")
    last_sighting = {}
    tracks = {}
    events = []
    reader = cv2.VideoCapture(str(source))
    try:
        fps = reader.get(cv2.CAP_PROP_FPS)
        if not reader.isOpened() or fps <= 0:
            raise ValueError(f"Could not decode {source.name}")
        tracker = motion_tracker_for(source) if detector == "motion" else PersonDetector(weights)
        n, previous_t = 0, -1.0
        start = float(clip["recorded_start"])
        while True:
            ok, frame = reader.read()
            if not ok:
                break
            decoded_time = reader.get(cv2.CAP_PROP_POS_MSEC) / 1000.0
            t = decoded_time if decoded_time > previous_t else max(n / fps, previous_t + 1 / fps)
            previous_t = t
            n += 1
            height, width = frame.shape[:2]
            tracks = {key: track for key, track in tracks.items() if t - track.last_seen <= 1.0}
            detector_frame = frame
            if door and detector == "motion":
                # The moving door leaf itself is foreground in a background-subtraction detector.
                x1, y1, x2, y2 = region(door.rect, width, height)
                detector_frame = frame.copy()
                detector_frame[y1:y2, x1:x2] = tracker.background[y1:y2, x1:x2]
            detections = tracker.detect(detector_frame, t)

            def add_observation(event_type, zone, track_id, box, observed):
                key = f"{camera['id']}-{clip_index}-{len(events) + 1}"
                evidence_images(frame, box, evidence_dir, key)
                events.append({"id": key, "camera": camera["id"], "clip": clip["file"], "clip_seconds": round(t, 3),
                               "recorded": round(start + observed, 3), "evidence_recorded": round(start + t, 3),
                               "zone": zone, "shared": False, "event": event_type, "track": track_id,
                               "bbox": [int(v) for v in box]})

            if door:
                transition = door.observe(frame, t, [box for _, box in detections])
                if transition:
                    observed, box = transition
                    add_observation("door_opened", door.zone, f"{camera['id']}-door", box, observed)
            for number, box in detections:
                point = foot(box)
                if presence:
                    x, y, r, b = region(presence["rect"], width, height)
                    if x <= point[0] <= r and y <= point[1] <= b and t-last_sighting.get(number, -10.) >= 1.:
                        add_observation("seen", presence["zone"], f"{camera['id']}-{clip_index}-{number}", box, t)
                        last_sighting[number] = t
                track = tracks.setdefault(number, Track(t))
                track.last_seen = t
                for gate in gates:
                    distance, fraction = gate.measure(point, width, height)
                    if not -0.04 <= fraction <= 1.04 or abs(distance) < max(1.4, width * 0.004):
                        continue
                    old = track.gates.get(gate.zone)
                    track.gates[gate.zone] = (t, distance, fraction)
                    if old is None or (old[1] > 0) == (distance > 0) or t - old[0] > 1.2:
                        continue
                    weight = abs(old[1]) / (abs(old[1]) + abs(distance))
                    crossing = old[0] + (t - old[0]) * weight
                    fraction_at_crossing = max(0., min(1., old[2] + (fraction - old[2]) * weight))
                    # Undo perspective foreshortening for a calibrated floor patch.
                    position = fraction_at_crossing / (fraction_at_crossing + (1 - fraction_at_crossing) * gate.end_weight_ratio)
                    key = f"{camera['id']}-{clip_index}-{len(events) + 1}"
                    evidence_images(frame, box, evidence_dir, key)
                    events.append({
                        "id": key,
                        "camera": camera["id"],
                        "clip": clip["file"],
                        "clip_seconds": round(t, 3),
                        "recorded": round(start + crossing, 3),
                        "evidence_recorded": round(start + t, 3),
                        "zone": gate.zone,
                        "shared": gate.shared,
                        "position": round(position, 4) if gate.ordered else None,
                        "event": "entered" if distance > 0 else "exited",
                        "track": f"{camera['id']}-{clip_index}-{number}",
                        "bbox": [int(value) for value in box],
                    })
        if n == 0:
            raise ValueError(f"No readable frames in {source.name}")
        mark_floor_positions(events, camera["gates"])
        return events, {"camera": camera["id"], "clip": clip["file"], "fps": round(fps, 2),
                        "frames": n, "width": width, "height": height,
                        "duration": round(previous_t + 1 / fps, 3), "recorded_start": start}
    finally:
        reader.release()
