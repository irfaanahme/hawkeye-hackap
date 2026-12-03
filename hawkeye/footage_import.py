"""Stage local uploads, preview calibration frames, and register two-camera cases."""

from datetime import time
from importlib.util import find_spec
import math
from pathlib import Path
import re
from shutil import copyfile, rmtree
from tempfile import TemporaryDirectory
from time import time as now
from uuid import uuid4

import cv2
import numpy as np

from .calibration import floor_grid
from .engine import read_case, write_json
from .import_pair import gate

VIDEO_SUFFIXES = {".mp4", ".mov", ".avi", ".mkv"}
MAX_CLIP_BYTES = 512 * 1024 * 1024
CLIP_ID = re.compile(r"[a-f0-9]{32}")
DRAFT_AGE = 24 * 60 * 60


def upload_name(filename):
    basename = Path(filename.replace("\\", "/")).name
    suffix = Path(basename).suffix.lower()
    if suffix not in VIDEO_SUFFIXES:
        raise ValueError("Choose an MP4, MOV, AVI or MKV file.")
    stem = re.sub(r"[^\w.-]+", "-", Path(basename).stem).strip(".-")[:100]
    return (stem or "recording") + suffix


def staged_clip(staging, token):
    if not CLIP_ID.fullmatch(token):
        raise FileNotFoundError("Clip upload not found. Choose the recording again.")
    path = next((p for p in (staging / token).glob("*") if p.suffix in VIDEO_SUFFIXES), None)
    if path is None:
        raise FileNotFoundError("Clip upload not found. Choose the recording again.")
    return path


def prune_uploads(staging):
    """Discard expired uploads that were never added to a case."""
    expiry = now() - DRAFT_AGE
    for folder in staging.iterdir():
        try:
            if CLIP_ID.fullmatch(folder.name) and folder.is_dir() and folder.stat().st_mtime < expiry:
                rmtree(folder)
        except OSError:
            continue


def visibility_check(reader, first, frames):
    """Describe sampled visibility without predicting alignment success."""
    positions = sorted({0, frames // 2, frames - 1})
    samples = []
    for index in positions:
        if index == 0:
            frame = first
        else:
            if not reader.set(cv2.CAP_PROP_POS_FRAMES, index):
                continue
            ok, frame = reader.read()
            if not ok:
                continue
        height, width = frame.shape[:2]
        scale = min(1, 256 / max(height, width))
        small = cv2.resize(frame, (max(1, round(width * scale)), max(1, round(height * scale))),
                           interpolation=cv2.INTER_AREA)
        low, high = np.percentile(cv2.cvtColor(small, cv2.COLOR_BGR2GRAY), [10, 90])
        samples.append((low, high))
    warnings = []
    majority = len(samples) // 2 + 1
    if sum(high < 45 for _, high in samples) >= majority:
        warnings.append("Most sampled frames are dark. Check that people and floor landmarks are visible.")
    elif sum(low > 215 for low, _ in samples) >= majority:
        warnings.append("Most sampled frames are very bright. Check that people and floor landmarks are visible.")
    elif sum(high - low < 35 for low, high in samples) >= majority:
        warnings.append("Most sampled frames have low contrast. Check that people stand out from the background.")
    if len(samples) < len(positions):
        warnings.append("Some preview samples could not be read. Scrub through the clip before marking it.")
    return {"sampled_frames": len(samples), "warnings": warnings}


def video_preview(path, at=0, *, inspect_visibility=False):
    reader = cv2.VideoCapture(str(path))
    try:
        fps = reader.get(cv2.CAP_PROP_FPS)
        count = reader.get(cv2.CAP_PROP_FRAME_COUNT)
        if not (math.isfinite(fps) and math.isfinite(count) and fps > 0 and count >= 2):
            raise ValueError("The clip needs a readable frame rate and at least two frames.")
        frames = int(count)
        if at > 0:
            reader.set(cv2.CAP_PROP_POS_FRAMES, min(frames - 1, int(at * fps)))
        ok, image = reader.read()
        if not ok:
            raise ValueError("This frame could not be decoded. Try another preview time or a different clip.")
        height, width = image.shape[:2]
        info = {"duration": round(frames / fps, 3), "last_frame_at": (frames - 1) / fps,
                "width": width, "height": height, "fps": round(fps, 3)}
        if inspect_visibility:
            info["visibility"] = visibility_check(reader, image, frames)
        scale = min(1, 1000 / max(height, width))
        if scale < 1:
            image = cv2.resize(image, (max(1, round(width * scale)), max(1, round(height * scale))),
                               interpolation=cv2.INTER_AREA)
        ok, encoded = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 88])
        if not ok:
            raise ValueError("The preview frame could not be encoded.")
        return info, encoded.tobytes()
    finally:
        reader.release()


def yolo_available(data):
    return (data / "yolo11n.pt").is_file() and all(find_spec(name) is not None for name in ("ultralytics", "lap"))


def recorder_start(value):
    if not value or not re.fullmatch(r"\d{2}:\d{2}:\d{2}(?:\.\d{1,3})?", value):
        raise ValueError("Enter the first frame's recorder time as HH:MM:SS or HH:MM:SS.mmm.")
    try:
        clock = time.fromisoformat(value)
    except ValueError as error:
        raise ValueError("Enter a valid 24-hour recorder time.") from error
    return clock.hour * 3600 + clock.minute * 60 + clock.second + clock.microsecond / 1_000_000


def register_upload(data, title, clock_mode, geometry, detector, clips):
    title = title.strip()
    if not title:
        raise ValueError("Give this case a name.")
    if detector == "yolo" and not yolo_available(data):
        raise ValueError("Install the vision dependencies and YOLO11n weights, or use fixed-view motion.")
    if clips[0][0] == clips[1][0] or (
        clips[0][0].stat().st_size == clips[1][0].stat().st_size and same_content(clips[0][0], clips[1][0])
    ):
        raise ValueError("Choose two different camera recordings.")
    camera_gates = [
        floor_grid(points) if geometry == "floor" else [{**gate(points), "zone": "Shared crossing 1"}]
        for _, points, _ in clips
    ]
    starts = [recorder_start(start) if clock_mode == "recorder" else 0 for _, _, start in clips]
    if clock_mode == "recorder" and abs(starts[0] - starts[1]) > 43_200:
        starts[starts.index(min(starts))] += 86_400
    case_id = "local-" + uuid4().hex[:12]
    cases = data / "cases"
    cases.mkdir(parents=True, exist_ok=True)
    description = ("Local clips with manually entered recorder start times." if clock_mode == "recorder" else
                   "Local clips timed from their first frames. Aligned times are relative to camera A.")
    with TemporaryDirectory(dir=cases) as temporary:
        folder = Path(temporary) / "case"
        folder.mkdir()
        cameras = []
        for label, (source, _, _), gates, start in zip("AB", clips, camera_gates, starts):
            copied = folder / (label + "-" + source.name)
            try:
                copied.hardlink_to(source)
            except OSError:
                copyfile(source, copied)
            cameras.append({"id": label, "gates": gates, "clips": [{"file": copied.name, "recorded_start": start}]})
        manifest_path = folder / "case.json"
        manifest = {
            "id": case_id, "title": title, "description": description,
            "provenance": "Local Camera A and B clips · " + ("recorder clocks" if clock_mode == "recorder" else "relative clip time"),
            "source": "local", "detector": detector, "time_basis": clock_mode, "cameras": cameras,
        }
        if detector == "yolo":
            manifest["weights"] = (data / "yolo11n.pt").resolve().as_posix()
        write_json(manifest_path, manifest)
        read_case(manifest_path)
        folder.rename(cases / case_id)
    return manifest


def same_content(first, second):
    with first.open("rb") as a, second.open("rb") as b:
        while True:
            block = a.read(1024 * 1024)
            if block != b.read(1024 * 1024):
                return False
            if not block:
                return True
