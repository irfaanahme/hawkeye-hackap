from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.error import URLError
from zipfile import ZipFile
import json

import numpy as np

from hawkeye.archive import intervals, make_report, moment, verify_run
from hawkeye.calibration import floor_grid
from hawkeye.engine import find_cases, latest_run, reconcile, reconstruct
from hawkeye.query import answer
from hawkeye.replay import render_replay
import cv2
from hawkeye.vision import Gate
from hawkeye.demo import prepare


class CalibrationTests(unittest.TestCase):
    def test_projective_positions_are_independent_of_perspective(self):
        # Deliberate non-affine ground-to-image mapping.
        m = np.array([[.8, .02, .05], [.02, .85, .07], [.1, .7, 1.]])

        def project(x, y):
            u, v, w = m @ [x, y, 1]
            return [u/w, v/w]

        corners = [project(x, y) for x, y in [(0, 0), (1, 0), (1, 1), (0, 1)]]
        g = Gate.from_manifest(floor_grid(corners)[0])
        dist, f = g.measure(np.array(project(.2, .37)) * [360, 288], 360, 288)
        self.assertAlmostEqual(dist, 0, places=3)
        self.assertAlmostEqual(f / (f + (1-f)*g.end_weight_ratio), .37, places=5)
        with self.assertRaises(ValueError):
            floor_grid([corners[0], corners[2], corners[1], corners[3]])

    def test_positions_distinguish_two_similar_timing_sequences(self):
        path = [(0,.1),(5,.75),(14,.35),(33,.85),(46,.15),(62,.7)]
        events = []
        for cam, rows in (("A", path), ("B", [(t+100,x) for t,x in path] + [(t+300,1-x) for t,x in path[:5]])):
            for i, (t, x) in enumerate(rows):
                events.append({"id": f"{cam}{i}", "camera": cam, "recorded": t, "position": x,
                               "zone": "door", "event": "entered", "shared": True})
        self.assertIsNone(reconcile([{**e, "position": None} for e in events], "A", "B")["offset"])
        result = reconcile(events, "A", "B")
        self.assertEqual((result["offset"], result["method"]), (-100, "crossing_times_and_positions"))

    def test_swapped_clock_preserves_anchor_ids_and_public_offset(self):
        times = [1, 6, 17, 30, 39, 47]
        ev = [{"camera": cam, "id": f"{cam}{t}", "zone": "door", "event": "entered",
               "recorded": t+delta, "shared": True} for cam,delta in (("A",0),("B",50)) for t in times]
        clips = [{"camera": c, "recorded_start": 0, "duration": d} for c,d in [("A",400),("B",100)]]
        res = reconcile(ev, "A", "B", clips=clips)
        self.assertEqual((res["offset"],res["validation_camera"]), (-50,"B"))
        self.assertTrue(all(x["reference"].startswith("A") and x["target"].startswith("B") for x in res["anchors"]))

    def test_seek_respects_clip_ends_and_unknown_time(self):
        clips = [{"camera": cam, "clip": name, "recorded_start": start, "duration": length}
                 for cam,name,start,length in [("A","a",0,10),("B","b",4,2),("B","c",8,3)]]
        res = {"clips": clips, "reference":"A", "target":"B", "alignment":{"offset":-3},"run":"x"}
        self.assertEqual(intervals(clips, "A", -3)["common_intervals"], [[1,3],[5,8]])
        self.assertEqual(moment(res,3)["views"][1]["status"],"no_recording")
        self.assertEqual(moment(res,5)["views"][1]["clips"][0]["clip_seconds"],0)
        res["alignment"]["offset"] = None
        self.assertEqual(moment(res,5)["views"][1]["status"],"unresolved")


class ArchiveTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = TemporaryDirectory()
        cls.root = Path(cls.folder.name)
        prepare(cls.root)
        cls.manifest = find_cases(cls.root)["service-entrance"][0]
        cls.result = reconstruct(cls.manifest, cls.root)
        cls.run_dir = cls.root / "runs/service-entrance" / cls.result["run"]

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    def test_export_and_verify(self):
        with ZipFile(make_report(self.run_dir, self.result)) as z:
            self.assertIsNone(z.testzip())
            report = z.read("index.html").decode()
            self.assertIn("Crossing 1", report)
            self.assertIn("SHA-256", report)
            self.assertEqual(json.loads(z.read("result.json"))["run"], self.result["run"])
            self.assertEqual(len(z.read("timeline.csv").splitlines()), 1+len(self.result["events"]))
            self.assertEqual(len(z.namelist()), 3 + 2 * len(self.result["events"]))
        self.assertTrue(verify_run(self.manifest, self.run_dir, self.result)["verified"])

    def test_replay_contains_both_clocks_and_rejects_uncovered_time(self):
        with TemporaryDirectory() as tmp:
            path = render_replay(self.manifest, self.result, tmp, duration=1)
            reader = cv2.VideoCapture(str(path))
            try:
                self.assertEqual(round(reader.get(cv2.CAP_PROP_FRAME_COUNT)), 12)
                ok, frame = reader.read()
                self.assertTrue(ok)
                for x in (0, 480):
                    self.assertGreater((frame[277:312, x:x+480].min(axis=2)>150).sum(), 20)
            finally:
                reader.release()
            with self.assertRaisesRegex(ValueError, "no recording"):
                render_replay(self.manifest, self.result, tmp, seconds=0)

    def test_cached_clock_change_matches_fresh_reconstruction(self):
        with patch("hawkeye.engine.process_clip", side_effect=AssertionError("unexpected second decode")):
            cached = reconstruct(self.manifest, self.root, extra_target_shift=17, reuse_detections=True)
        raw = reconstruct(self.manifest, self.root, extra_target_shift=17)
        self.assertEqual(raw["alignment"], cached["alignment"])
        self.assertEqual(raw["events"], cached["events"])
        self.assertEqual(raw["evidence_sha256"], cached["evidence_sha256"])
        self.assertTrue(all(c["reused_from_run"] for c in cached["clips"]))

    def test_failed_retry_preserves_prior_result_and_cleans_stage(self):
        previous = latest_run(self.root, "service-entrance")["run"]
        before = set(self.run_dir.parent.iterdir())
        with patch("hawkeye.engine.process_clip", side_effect=OSError("disk full")), self.assertRaises(OSError):
            reconstruct(self.manifest, self.root)
        self.assertEqual(latest_run(self.root,"service-entrance")["run"], previous)
        self.assertEqual(set(self.run_dir.parent.iterdir()),before)

    def test_damaged_evidence_is_detected(self):
        name = next(iter(self.result["evidence_sha256"]))
        path = self.run_dir / "evidence" / name
        original = path.read_bytes()
        try:
            path.write_bytes(b"damaged")
            self.assertFalse(verify_run(self.manifest, self.run_dir, self.result)["verified"])
        finally:
            path.write_bytes(original)

    def test_answer_for_busiest_chip_and_local_model_outage(self):
        with patch("hawkeye.query.interpret", side_effect=URLError("offline")):
            db = self.run_dir / "events.sqlite"
            result = answer("When was the doorway busiest?", self.result, db)
            self.assertGreater(result["count"],0)
            self.assertEqual(len({e["group"] or e["id"] for e in result["events"]}), result["count"])
            self.assertTrue(answer("What happened at the shared doorway?",self.result,db)["events"])
            with self.assertRaises(RuntimeError):
                answer("What happened at an unknown location?",self.result,db)
