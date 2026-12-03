"""Local HawkEye dashboard and archive inspection API."""

from datetime import datetime
from pathlib import Path
from subprocess import TimeoutExpired
from tempfile import TemporaryDirectory
from threading import Lock
from time import monotonic
from uuid import uuid4

import cv2
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
import numpy as np
from pydantic import BaseModel
from starlette.background import BackgroundTask

from .archive import digest, make_report, moment, stamp
from .engine import IDENTIFIER, database, find_cases, latest_run, reconstruct
from .query import answer, live_answer
from .replay import render_replay
from .vision import MotionTracker, evidence_images, foot

STATIC = Path(__file__).resolve().parent / "static"


class AnalyzeRequest(BaseModel):
    shift_target_seconds: int = 0
    reuse_detections: bool = False


class QuestionRequest(BaseModel):
    question: str


class LiveMonitor:
    def __init__(self, directory):
        self.directory = directory
        directory.mkdir(parents=True)
        self.start = monotonic()
        self.tracker = None
        self.sides = {}
        self.events = 0
        self.lock = Lock()

    def frame(self, frame):
        with self.lock:
            return self._frame(frame)

    def _frame(self, frame):
        t = monotonic() - self.start
        if self.tracker is None or self.tracker.background.shape != frame.shape:
            self.sides.clear()
            self.tracker = MotionTracker(frame)
            return {"baseline": True, "events": []}
        found = []
        height, width = frame.shape[:2]
        for track, box in self.tracker.detect(frame, t):
            x, _ = foot(box)
            if abs(x - width * 0.5) <= width * 0.02:
                continue
            state = x > width * 0.5
            previous = self.sides.get(track)
            self.sides[track] = (state, t)
            if previous is None or previous[0] == state or t - previous[1] > 1.0:
                continue
            self.events += 1
            event_id = f"live-{self.events}"
            evidence_images(frame, box, self.directory, event_id)
            now = datetime.now().astimezone()
            event = {
                "id": event_id, "camera": "Webcam", "zone": "Live center line",
                "event": "entered" if state else "exited", "recorded": now.timestamp(),
                "aligned": None, "entity": f"live-{track}", "group": None,
                "observed_at": now.isoformat(timespec="seconds"), "bbox": list(box),
                "clip_seconds": round(t, 2),
            }
            database(self.directory / "events.sqlite", [event])
            found.append(event)
        self.sides = {key: value for key, value in self.sides.items() if t - value[1] < 2.0}
        return {"baseline": False, "events": found}


def create_app(data_root):
    app = FastAPI(title="HawkEye", docs_url=None, redoc_url=None)
    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    processing = Lock()
    rendering = Lock()
    live_sessions = {}
    sessions_lock = Lock()

    def lookup(case_id):
        result = find_cases(data_root).get(case_id)
        if result is None:
            raise HTTPException(404, "Case not found.")
        return result

    def run_path(case_id, run):
        if not IDENTIFIER.fullmatch(case_id) or not IDENTIFIER.fullmatch(run):
            raise HTTPException(404, "Run not found.")
        return data_root / "runs" / case_id / run

    @app.get("/")
    def index():
        return FileResponse(STATIC / "index.html")

    @app.get("/api/cases")
    def cases():
        return [
            {key: case[key] for key in ("id", "title", "description", "source", "provenance")}
            for _, case in find_cases(data_root).values()
        ]

    @app.get("/api/cases/{case_id}/result")
    def result(case_id: str):
        lookup(case_id)
        return latest_run(data_root, case_id)

    @app.post("/api/cases/{case_id}/analyze")
    def analyze(case_id: str, request: AnalyzeRequest):
        manifest, case = lookup(case_id)
        delta = request.shift_target_seconds
        if not -300 <= delta <= 300 or (delta and case["source"] != "synthetic"):
            raise HTTPException(422, "Use a test shift from −300 to +300 seconds on simulated archives.")
        if not processing.acquire(blocking=False):
            raise HTTPException(409, "A reconstruction is already running.")
        try:
            return reconstruct(manifest, data_root, extra_target_shift=delta, reuse_detections=request.reuse_detections or bool(delta))
        except (OSError, ValueError, RuntimeError) as error:
            raise HTTPException(422, str(error)) from error
        finally:
            processing.release()

    @app.post("/api/cases/{case_id}/ask")
    def ask(case_id: str, request: QuestionRequest):
        lookup(case_id)
        result = latest_run(data_root, case_id)
        if result is None:
            raise HTTPException(409, "Run reconstruction to index the footage first.")
        try:
            return answer(request.question, result, run_path(case_id, result["run"]) / "events.sqlite")
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
        except RuntimeError as error:
            raise HTTPException(503, str(error)) from error

    @app.get("/api/cases/{case_id}/footage/{filename}")
    def footage(case_id: str, filename: str):
        manifest, case = lookup(case_id)
        allowed = {clip["file"] for camera in case["cameras"] for clip in camera["clips"]}
        path = manifest.parent / filename
        if filename not in allowed or not path.is_file():
            raise HTTPException(404, "Clip not found.")
        saved = latest_run(data_root, case_id)
        if saved:
            clip = next((c for c in saved["clips"] if c["clip"] == filename), None)
            if clip and clip.get("source_stamp") and tuple(clip["source_stamp"]) != stamp(path):
                if digest(path) != clip["sha256"]:
                    raise HTTPException(409, "This source changed after analysis. Re-index the recordings.")
        return FileResponse(path)

    @app.get("/api/cases/{case_id}/moment")
    def seek_moment(case_id: str, seconds: float):
        lookup(case_id)
        saved = latest_run(data_root, case_id)
        if not saved:
            raise HTTPException(409, "Analyze the recordings before seeking.")
        try:
            return moment(saved, seconds)
        except ValueError as error:
            raise HTTPException(422, str(error)) from error

    @app.get("/api/cases/{case_id}/replay")
    def replay(case_id: str, seconds: float | None = None, duration: float = 5.0):
        manifest, _ = lookup(case_id)
        saved = latest_run(data_root, case_id)
        if not saved:
            raise HTTPException(409, "Analyze the recordings before replaying.")
        if not rendering.acquire(blocking=False):
            raise HTTPException(409, "Another replay is rendering. Try again shortly.")
        try:
            tmp = TemporaryDirectory(prefix="hawkeye-replay-")
            try:
                path = render_replay(manifest, saved, tmp.name, seconds, duration)
                return FileResponse(path, media_type="video/mp4", filename=f"replay-{saved['run']}.mp4",
                                    background=BackgroundTask(tmp.cleanup))
            except BaseException:
                tmp.cleanup()
                raise
        except (TimeoutExpired, OSError, ValueError) as error:
            raise HTTPException(422, str(error)) from error
        finally:
            rendering.release()

    @app.get("/api/cases/{case_id}/report")
    def latest_report(case_id: str):
        lookup(case_id)
        saved = latest_run(data_root, case_id)
        if not saved:
            raise HTTPException(409, "Analyze the recordings before exporting.")
        return export_report(case_id, saved["run"])

    @app.get("/api/cases/{case_id}/runs/{run}/report")
    def export_report(case_id: str, run: str):
        import json
        directory = run_path(case_id, run)
        result_path = directory / "result.json"
        if not result_path.is_file():
            raise HTTPException(404, "Run not found.")
        try:
            path = make_report(directory, json.loads(result_path.read_text()))
        except (OSError, ValueError) as error:
            raise HTTPException(409, str(error)) from error
        return FileResponse(path, media_type="application/zip", filename=f"hawkeye-{case_id}-{run}.zip")

    @app.get("/api/cases/{case_id}/runs/{run}/evidence/{filename}")
    def evidence(case_id: str, run: str, filename: str):
        if not filename.endswith(".jpg") or not IDENTIFIER.fullmatch(Path(filename).stem):
            raise HTTPException(404, "Evidence not found.")
        path = run_path(case_id, run) / "evidence" / filename
        if not path.is_file():
            raise HTTPException(404, "Evidence not found.")
        return FileResponse(path, media_type="image/jpeg")

    @app.post("/api/live", status_code=201)
    def start_live():
        with sessions_lock:
            for token, session in list(live_sessions.items()):
                if monotonic() - session.start > 3600:
                    del live_sessions[token]
            if len(live_sessions) >= 5:
                raise HTTPException(429, "Stop another live monitor to open a new one.")
            token = uuid4().hex
            live_sessions[token] = LiveMonitor(data_root / "live" / token)
            return {"id": token}

    @app.delete("/api/live/{token}")
    def stop_live(token: str):
        with sessions_lock:
            live_sessions.pop(token, None)
        return {"status": "stopped"}

    @app.post("/api/live/{token}/frame")
    async def live_frame(token: str, request: Request):
        from starlette.concurrency import run_in_threadpool

        with sessions_lock:
            session = live_sessions.get(token)
            if session and monotonic() - session.start > 3600:
                del live_sessions[token]
                session = None
        if session is None:
            raise HTTPException(404, "Live monitor has stopped.")
        data = bytearray()
        async for part in request.stream():
            if len(data) + len(part) > 400_000:
                raise HTTPException(422, "Expected a webcam JPEG under 400 kB.")
            data.extend(part)
        if not data:
            raise HTTPException(422, "Expected a webcam JPEG under 400 kB.")
        frame = cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_COLOR)
        if frame is None or max(frame.shape[:2]) > 1280:
            raise HTTPException(422, "Expected a valid webcam JPEG.")
        return await run_in_threadpool(session.frame, frame)

    @app.post("/api/live/{token}/ask")
    def ask_live(token: str, request: QuestionRequest):
        if not IDENTIFIER.fullmatch(token) or not (data_root / "live" / token).is_dir():
            raise HTTPException(404, "Live session not found.")
        try:
            return live_answer(request.question, data_root / "live" / token)
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
        except RuntimeError as error:
            raise HTTPException(503, str(error)) from error

    @app.get("/api/live/{token}/evidence/{filename}")
    def live_evidence(token: str, filename: str):
        if not IDENTIFIER.fullmatch(token) or not filename.endswith(".jpg") or not IDENTIFIER.fullmatch(Path(filename).stem):
            raise HTTPException(404, "Evidence not found.")
        path = data_root / "live" / token / filename
        if not path.is_file():
            raise HTTPException(404, "Evidence not found.")
        return FileResponse(path, media_type="image/jpeg")

    return app
