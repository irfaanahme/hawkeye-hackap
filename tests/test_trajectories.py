import unittest

from hawkeye.engine import reconcile


def path(camera, track, start, position, shift=0):
    return [{"camera": camera, "id": f"{camera}-{track}-{i}", "track": f"{camera}-{track}",
             "shared": True, "recorded": start + elapsed - shift, "zone": f"Floor X{i + 1}",
             "event": "entered", "position": position, "projective_position": True}
            for i, elapsed in enumerate((0, .9, 2.3, 4.0))]


def pair(shift=21):
    observations = []
    for camera, delta in (("A", 0), ("B", shift)):
        # Each camera also sees activity that is hidden from the other view.
        for i in range(12):
            observations.append({"camera": camera, "id": f"{camera}-other-{i}", "track": "other",
                                 "shared": True, "recorded": i - delta, "zone": f"Floor Y{i % 4 + 1}",
                                 "event": "entered" if camera == "A" else "exited", "position": .5})
        observations.extend(path(camera, "first", 50, .19, delta))
        observations.extend(path(camera, "second", 62, .78, delta))
    return observations


class FloorTrajectoriesTests(unittest.TestCase):
    def test_two_routes_recover_offset_and_individual_anchor_errors(self):
        events = pair()
        for e in events:
            if e["camera"] == "B" and e["track"] == "B-first":
                e["recorded"] += .14
        sol = reconcile(events, "A", "B")
        self.assertEqual(sol["method"], "floor_trajectories")
        self.assertAlmostEqual(sol["offset"], 20.93)
        self.assertEqual(sorted(sol["track_offsets"]), [20.86, 21])
        self.assertEqual(len(sol["anchors"]), 8)
        self.assertTrue(all(a["residual"] == .07 for a in sol["anchors"]))

    def test_camera_reversal_preserves_published_clock_and_anchor_order(self):
        sol = reconcile(pair(), "A", "B", clips=[
            {"camera": "A", "recorded_start": 0, "duration": 300},
            {"camera": "B", "recorded_start": 0, "duration": 90}])
        self.assertEqual(sol["validation_camera"], "B")
        self.assertEqual(sol["offset"], 21)
        self.assertEqual(sol["track_offsets"], [21, 21])
        self.assertTrue(all(a["reference"].startswith("A-") for a in sol["anchors"]))

    def test_indistinguishable_paths_and_fragmented_single_track_are_declined(self):
        for change in ("position", "track"):
            with self.subTest(change=change):
                events = pair()
                for e in events:
                    if e["track"].endswith("second"):
                        e[change] = .19 if change == "position" else e["camera"] + "-first"
                self.assertIsNone(reconcile(events, "A", "B")["offset"])

    def test_repeated_routes_with_two_plausible_offsets_are_declined(self):
        events = pair() + path("B", "third", 120, .19, 21) + path("B", "fourth", 132, .78, 21)
        self.assertIsNone(reconcile(events, "A", "B")["offset"])

    def test_different_clock_corrections_across_routes_are_declined(self):
        events = pair()
        for e in events:
            if e["track"] == "B-second":
                e["recorded"] += 2
        sol = reconcile(events, "A", "B")
        self.assertIsNone(sol["offset"])
        self.assertIn("landmarks", sol["review"]["advice"])

    def test_manually_named_floor_lines_require_actual_calibration(self):
        events = [{**e, "projective_position": False} for e in pair()]
        self.assertIsNone(reconcile(events, "A", "B")["offset"])

    def test_timing_coincidences_on_opposite_sides_of_floor_are_declined(self):
        events = []
        for i, start in enumerate((3, 11, 27, 45)):
            events.extend(path("A", str(i), start, .2))
            events.extend(path("B", str(i), start, .8, 31))
        self.assertIsNone(reconcile(events, "A", "B")["offset"])

    def test_sparse_pair_reports_per_camera_counts(self):
        sol = reconcile(path("A", "only", 10, .2), "A", "B")
        self.assertEqual(sol["review"]["shared_crossings"], {"A": 4, "B": 0})
        self.assertEqual(sol["review"]["common_lines"], 0)
        self.assertIn("longer", sol["review"]["advice"])
