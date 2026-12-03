import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import cv2
import numpy as np

from hawkeye.archive import clock
from hawkeye.engine import find_cases, latest_run, write_json
from hawkeye.footage_import import recorder_start, register_upload, upload_name, video_preview
from hawkeye.import_pair import gate, import_pair
from hawkeye.research import read_ground_calibration


class CameraSetupTests(unittest.TestCase):
    def test_upload_visibility_and_source_dimensions(self):
        gradient = np.tile(np.arange(160, dtype=np.uint8), (120, 1)) + 40
        with TemporaryDirectory() as tmp:
            for label, planes, expected in (
                ("dark", [0, 0, gradient], "dark"),
                ("bright", [245, 245, gradient], "bright"),
                ("low-contrast", [120, 120, 120], "low contrast"),
                ("mixed", [0, gradient, gradient], None),
            ):
                with self.subTest(label=label):
                    path = Path(tmp) / (label + ".avi")
                    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), 5, (160, 120))
                    try:
                        for value in planes:
                            gray = np.broadcast_to(value, (120, 160)).astype(np.uint8)
                            writer.write(cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR))
                    finally:
                        writer.release()
                    info, jpeg = video_preview(path, inspect_visibility=True)
                    self.assertEqual((info["width"], info["height"], info["fps"]), (160, 120, 5))
                    self.assertEqual(info["visibility"]["sampled_frames"], 3)
                    warnings = info["visibility"]["warnings"]
                    if expected:
                        self.assertIn(expected, warnings[0])
                    else:
                        self.assertEqual(warnings, [])
                    preview = cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_GRAYSCALE)
                    self.assertAlmostEqual(float(preview.mean()), float(np.mean(planes[0])), delta=2)
                    self.assertNotIn("visibility", video_preview(path, at=.2)[0])

    def test_failed_json_write_closes_staging_file_before_cleanup(self):
        with TemporaryDirectory() as tmp:
            target = Path(tmp) / "result.json"
            write_json(target, {"status": "ok"})
            with self.assertRaises(ValueError):
                write_json(target, {"bad": float("nan")})
            self.assertEqual(json.loads(target.read_text()), {"status": "ok"})
            self.assertEqual(list(Path(tmp).iterdir()), [target])

    def test_browser_import_reuses_checkpoint_from_destination_data_folder(self):
        with TemporaryDirectory() as tmp, patch("hawkeye.footage_import.yolo_available", return_value=True):
            root = Path(tmp)
            a, b = root / "a.mp4", root / "b.mp4"
            a.write_bytes(b"first")
            b.write_bytes(b"second")
            points = [(0.2, .2), (.8, .2), (.8, .7), (.2, .7)]
            case = register_upload(root, "Pair", "relative", "floor", "yolo",
                                   [(a, points, None), (b, points, None)])
            self.assertEqual(case["weights"], "yolo11n.pt")

    def test_uploaded_clips_can_be_calibrated_without_recorder_times(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            a, b = root / "cam-a.mp4", root / "cam-b.mov"
            a.write_bytes(b"camera a")
            b.write_bytes(b"camera b")
            points = [(0.2, .2), (.8, .2), (.8, .7), (.2, .7)]
            case = register_upload(root, "Clips", "relative", "floor", "motion",
                                   [(a, points, None), (b, points, None)])
            manifest, saved = find_cases(root)[case["id"]]
            self.assertEqual(saved["time_basis"], "relative")
            self.assertEqual([len(cam["gates"]) for cam in saved["cameras"]], [8, 8])
            self.assertEqual([cam["clips"][0]["recorded_start"] for cam in saved["cameras"]], [0, 0])
            self.assertEqual((manifest.parent / "A-cam-a.mp4").read_bytes(), a.read_bytes())
            self.assertEqual((manifest.parent / "B-cam-b.mov").read_bytes(), b.read_bytes())
            self.assertEqual(clock(-3.5, relative=True), "−00:00:03.500")

    def test_identical_uploads_fail_without_registering_a_case(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            a, b = root / "first.mp4", root / "second.mov"
            a.write_bytes(b"the same footage")
            b.write_bytes(a.read_bytes())
            points = [(0.2, .3), (.8, .3), (.6, .8)]
            with self.assertRaisesRegex(ValueError, "different camera recordings"):
                register_upload(root, "Duplicate", "relative", "line", "motion",
                                [(a, points, None), (b, points, None)])
            self.assertFalse(find_cases(root))

    def test_upload_names_and_times(self):
        self.assertEqual(upload_name(r"C:\test\Camera A.MOV"), "Camera-A.mov")
        self.assertEqual(recorder_start("20:00:22.250"), 72022.25)
        with self.assertRaisesRegex(ValueError, "valid 24-hour"):
            recorder_start("25:00:22")
        with self.assertRaisesRegex(ValueError, "MP4"):
            upload_name("recording.txt")

    def test_ground_point_maps_back_to_its_known_image_pixel(self):
        with TemporaryDirectory() as tmp:
            p = Path(tmp) / "calibration.txt"
            p.write_text("# Ground plane homography\n2 0 10\n0 3 5\n0 0 1\n")
            np.testing.assert_allclose(read_ground_calibration(p)[0] @ [30, 20, 1], [10, 5, 1])

    def test_import_preserves_local_files_and_recorder_times(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            a, b, weights = [root / name for name in ("a.mov", "b.mp4", "weights.pt")]
            for file in (a, b, weights):
                file.touch()
            key = import_pair(root, [a, b], ["12:00:00", "12:01:23"], "Team trial", weights,
                              marker=lambda source, label: gate([(0.1, .5), (.9, .5), (.5, .8)]), gate_count=2)
            manifest, case = find_cases(root)[key]
            for cam, source, start in zip(case["cameras"], (a, b), (43200, 43283)):
                self.assertEqual([g["zone"] for g in cam["gates"]], ["Shared crossing 1", "Shared crossing 2"])
                clip = cam["clips"][0]
                self.assertTrue((manifest.parent / clip["file"]).samefile(source))
                self.assertEqual(clip["recorded_start"], start)
            with self.assertRaises(ValueError):
                gate([(.2, .2), (.5, .5), (.3, .3)])

    def test_legacy_result_is_hidden_until_new_reconstruction(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            run = root / "runs/test/old"
            run.mkdir(parents=True)
            (run.parent / "latest.json").write_text(json.dumps({"run": "old"}))
            (run / "result.json").write_text(json.dumps({"alignment": {"offset": 3}}))
            self.assertIsNone(latest_run(root, "test"))
