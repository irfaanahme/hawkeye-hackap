"""Render original, synchronized scenes and export them with independent DVR clocks."""

import json
import math
from pathlib import Path
import subprocess

import cv2
from imageio_ffmpeg import get_ffmpeg_exe
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
COLORS = [(163, 112, 45), (55, 117, 210), (123, 173, 62), (154, 92, 171), (70, 165, 209)]
VIEWS = {
    "A": [(0.03, 0.99), (0.99, 0.89), (0.79, 0.38), (0.18, 0.42)],
    "B": [(0.95, 0.92), (0.03, 0.99), (0.19, 0.37), (0.77, 0.42)],
}
FLOOR = [(-6, -3), (6, -3), (6, 3), (-6, 3)]
CASES = (
    {
        "id": "service-entrance",
        "title": "Service entrance",
        "description": "Two archive exports show the same corridor from opposite angles. Their recorder times disagree.",
        "starts": [6.0, 11.0, 19.2, 24.2, 32.0],
        "directions": [1, -1, 1, 1, -1],
        "windows": {"A": [(0, 37)], "B": [(0, 37)]},
        "skew": -47,
        "fps": 10,
        "size": [640, 360],
    },
    {
        "id": "annex-holdout",
        "title": "Annex · blind test",
        "description": "An independent scene, with different paths, low frame rate, color casts and missing recording intervals.",
        "starts": [5.3, 10.1, 16.1, 23.4, 29.4, 35.4],
        "directions": [1, 1, -1, -1, 1, -1],
        "windows": {"A": [(0, 17.5), (19.5, 40)], "B": [(0, 23), (25, 40)]},
        "skew": 76,
        "fps": 5,
        "size": [426, 240],
        "degrade": True,
    },
    {
        "id": "limited-overlap",
        "title": "Missing overlap",
        "description": "Camera B retained a short fragment. There is too little shared activity to justify a clock correction.",
        "starts": [6.0, 13.2, 20.2, 26.2],
        "directions": [1, -1, 1, -1],
        "windows": {"A": [(0, 31)], "B": [(3, 9.5)]},
        "skew": -31,
        "fps": 5,
        "size": [426, 240],
        "degrade": True,
        "expect_unresolved": True,
    },
)


class Scene:
    def __init__(self, camera, size, scene_index, degraded):
        self.camera = camera
        width, height = size
        self.width = width
        self.height = height
        vertices = np.float32(VIEWS[camera])
        if scene_index == 1:
            vertices += np.float32([(0.01, -0.01), (-0.01, 0), (0.07, -0.06), (-0.035, 0.025)])
        self.matrix = cv2.getPerspectiveTransform(
            np.float32(FLOOR), vertices * np.float32([width, height])
        )
        self.degraded = degraded
        seed = 18 + scene_index * 3 + (camera == "B")
        texture = np.random.default_rng(seed).normal(0, 2.4, (height, width, 1))
        background = np.zeros((height, width, 3), dtype=np.uint8)
        background[:] = (42, 45, 42) if camera == "A" else (52, 46, 41)
        for y in np.arange(-3, 3, 0.5):
            shade = int(75 + (y + 3) * 5)
            for x in np.arange(-6, 6, 0.6):
                blue = 3 if round(x / 0.6) % 2 else -2
                cv2.fillConvexPoly(
                    background,
                    self.polygon([(x, y), (x + 0.6, y), (x + 0.6, y + 0.5), (x, y + 0.5)]),
                    (shade + blue, shade + 3 + blue, shade + 4 + blue),
                    cv2.LINE_AA,
                )
        for y in np.arange(-3, 3.1, 0.5):
            cv2.line(background, self.point(-6, y), self.point(6, y), (64, 68, 67), 1, cv2.LINE_AA)
        for x in range(-6, 7):
            cv2.line(background, self.point(x, -3), self.point(x, 3), (65, 69, 68), 1, cv2.LINE_AA)
        for x in (-4.4, -1.8, 0, 1.8, 4.4):
            top = self.point(x, 3)
            cv2.line(background, top, (top[0] - 4, 8), (64, 69, 65), max(2, width // 85), cv2.LINE_AA)
            cv2.line(background, top, (top[0] - 4, 8), (91, 93, 82), 1, cv2.LINE_AA)
        for x in (-1.8, 0, 1.8):
            a, b = self.point(x, -2.55), self.point(x, 2.55)
            cv2.line(background, a, b, (112, 139, 142), max(1, width // 300), cv2.LINE_AA)
        for x in (-5.2, 4.65):
            y = 2.6
            shape = self.polygon([(x, y), (x + 0.6, y), (x + 0.6, 2.95), (x, 2.95)])
            cv2.fillConvexPoly(background, shape, (57, 66, 59))
        cv2.putText(
            background, f"CAM {camera}    /    {'ANNEX' if scene_index == 1 else 'SERVICE CORRIDOR'}",
            (14, 24), cv2.FONT_HERSHEY_SIMPLEX, width / 1250, (147, 156, 146), 1, cv2.LINE_AA,
        )
        self.background = np.uint8(np.clip(background + texture, 0, 255))
        self.tint = np.float32([1.03, 1.16, 0.83] if camera == "A" else [0.79, 0.99, 1.20])

    def point(self, x, y):
        p = self.matrix @ np.array([x, y, 1.0])
        return tuple(np.rint(p[:2] / p[2]).astype(int))

    def polygon(self, coordinates):
        return np.array([self.point(x, y) for x, y in coordinates], dtype=np.int32)

    def gate(self, x, label, shared):
        a = self.point(x, -2.5)
        b = self.point(x, 2.5)
        side = self.point(x + 1, 0)
        return {
            "zone": label,
            "shared": shared,
            "line": [[p[0] / self.width, p[1] / self.height] for p in (a, b)],
            "positive": [side[0] / self.width, side[1] / self.height],
        }

    def actor(self, picture, x, y, identity, phase, direction):
        px, py = self.point(x, y)
        h = round(self.height * (0.176 - 0.014 * y))
        w = max(5, round(h * 0.30))
        dx = math.cos(phase) * h * 0.105
        sway = math.sin(phase * 0.5) * w * 0.11
        step = abs(math.sin(phase))
        shadow_x = px + round(w * 0.36)
        shadow_y = py - 1
        cv2.ellipse(picture, (shadow_x, shadow_y), (w, max(2, h // 20)), 0, 0, 360, (64, 68, 62), -1, cv2.LINE_AA)
        shirt = COLORS[identity % len(COLORS)]
        dark = tuple(int(value * 0.59) for value in shirt)
        hip_y = py - round(h * 0.38)
        shoulder_y = py - round(h * 0.76)
        leg_width = max(2, w // 4)
        for leg in (-1, 1):
            hip = (int(px + sway + leg * w * 0.20), hip_y)
            foot = (int(px + leg * dx), py - (round(step * h * 0.045) if leg < 0 else 0))
            knee = (int((hip[0] + foot[0]) / 2 - leg * dx * 0.12), (hip[1] + foot[1]) // 2)
            cv2.line(picture, hip, knee, (34, 33, 32), leg_width + 1, cv2.LINE_AA)
            cv2.line(picture, knee, foot, (39, 39, 39), leg_width, cv2.LINE_AA)
            cv2.line(picture, foot, (foot[0] + max(2, w // 5) * direction, foot[1]), (199, 195, 174), max(2, leg_width // 2), cv2.LINE_AA)
        trunk = np.int32([[px - w * 0.49 + sway, shoulder_y], [px + w * 0.46 + sway, shoulder_y],
                          [px + w * 0.32, hip_y + 1], [px - w * 0.33, hip_y + 1]])
        cv2.fillConvexPoly(picture, trunk, shirt, cv2.LINE_AA)
        for arm in (-1, 1):
            start = (int(px + arm * w * 0.41 + sway), shoulder_y + 1)
            end = (int(px + arm * (w * 0.55 + dx * 0.49)), hip_y - int(h * 0.03))
            cv2.line(picture, start, end, dark if arm < 0 else shirt, max(2, w // 5), cv2.LINE_AA)
        head = (int(px + sway), py - round(h * 0.86))
        radius = max(3, round(h * 0.085))
        cv2.circle(picture, head, radius, (124, 158, 184), -1, cv2.LINE_AA)
        cv2.ellipse(picture, (head[0], head[1] - 1), (radius, radius), 0, 180, 360, (62, 58, 47), -1, cv2.LINE_AA)

    def frame(self, timestamp, starts, directions, scene_index):
        frame = self.background.copy()
        actors = []
        for i, (start, direction) in enumerate(zip(starts, directions)):
            x = (timestamp - start) * (2.04 + (i % 3) * 0.18) * direction
            y = (-0.68, 0.42, 0.94, -0.2)[(i + scene_index) % 4]
            if -5.75 < x < 5.75:
                actors.append((x, y, i + scene_index, (timestamp - start) * 10, direction))
        for actor in sorted(actors, key=lambda item: -item[1]):
            self.actor(frame, *actor)
        if self.degraded:
            frame = np.uint8(np.clip(frame * self.tint, 0, 255))
        return frame


def write_clip(path, scene, spec, interval, scene_index):
    width, height = spec["size"]
    fps = spec["fps"]
    command = [
        get_ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-y", "-f", "rawvideo",
        "-pix_fmt", "bgr24", "-s", f"{width}x{height}", "-r", str(fps), "-i", "-",
        "-an", "-c:v", "libx264", "-threads", "2", "-preset", "fast", "-crf",
        "33" if scene.degraded else "23", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(path),
    ]
    with subprocess.Popen(command, stdin=subprocess.PIPE) as encoder:
        with encoder.stdin as stream:
            for i in range(round((interval[1] - interval[0]) * fps)):
                t = interval[0] + i / fps
                frame = scene.frame(t, spec["starts"], spec["directions"], scene_index)
                stream.write(frame.tobytes())
        if encoder.wait() != 0:
            raise RuntimeError(f"Video encoder failed for {path.name}")


def prepare(root=DATA, force=False):
    for index, spec in enumerate(CASES):
        directory = root / "cases" / spec["id"]
        manifest_file = directory / "case.json"
        if manifest_file.is_file() and not force:
            continue
        directory.mkdir(parents=True, exist_ok=True)
        cameras = []
        references = []
        base = 18 * 3600 + index * 3600
        for camera in ("A", "B"):
            scene = Scene(camera, spec["size"], index, bool(spec.get("degrade")))
            clocks = 0 if camera == "A" else spec["skew"]
            clips = []
            for counter, interval in enumerate(spec["windows"][camera], start=1):
                filename = f"cam-{camera.lower()}-{counter:02}.mp4"
                write_clip(directory / filename, scene, spec, interval, index)
                clips.append({"file": filename, "recorded_start": base + interval[0] + clocks})
            for i, (crossing, direction) in enumerate(zip(spec["starts"], spec["directions"])):
                speed = (2.04 + (i % 3) * 0.18) * direction
                gates = [(0, "Shared doorway"), (-1.8, "West approach")] if camera == "A" else [
                    (0, "Shared doorway"), (1.8, "East exit")
                ]
                for line_x, zone in gates:
                    perceived_time = crossing + line_x / speed
                    if not any(lo + 0.28 <= perceived_time <= hi - 0.28 for lo, hi in spec["windows"][camera]):
                        continue
                    references.append({
                        "camera": camera, "zone": zone, "event": "entered" if direction > 0 else "exited",
                        "time": round(base + perceived_time, 3),
                    })
            local_gate = scene.gate(
                -1.8 if camera == "A" else 1.8,
                "West approach" if camera == "A" else "East exit", False,
            )
            cameras.append({"id": camera, "gates": [scene.gate(0, "Shared doorway", True), local_gate], "clips": clips})
        manifest = {
            "id": spec["id"],
            "title": spec["title"],
            "description": spec["description"],
            "provenance": "Original simulated CCTV scene. Recorded clock differences are injected.",
            "source": "synthetic",
            "detector": "motion",
            "cameras": cameras,
        }
        truth = {
            "offset_b_to_a": None if spec.get("expect_unresolved") else -spec["skew"],
            "recorder_skew": spec["skew"],
            "observations": references,
            "reason": "insufficient overlap" if spec.get("expect_unresolved") else "injected fixed recorder clock offset",
        }
        (directory / "truth.json").write_text(json.dumps(truth, indent=2) + "\n")
        manifest_file.write_text(json.dumps(manifest, indent=2) + "\n")
        print(f"Prepared {spec['title']}", flush=True)
