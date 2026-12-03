import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import numpy as np

from hawkeye.engine import find_cases, latest_run
from hawkeye.import_pair import gate, import_pair
from hawkeye.research import read_ground_calibration


class CameraSetupTests(unittest.TestCase):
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
