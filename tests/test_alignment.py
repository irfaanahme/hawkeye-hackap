import json
from pathlib import Path
import unittest

from hawkeye.engine import match_events, reconcile


def observations(camera, timestamps, types=None):
    if types is None:
        types = ["entered"] * len(timestamps)
    return [
        {"id": f"{camera}-{i}", "camera": camera, "recorded": t,
         "zone": "Doorway", "event": kind, "shared": True}
        for i, (t, kind) in enumerate(zip(timestamps, types))
    ]


class AlignmentTests(unittest.TestCase):
    def test_recovers_fixed_skew_despite_missing_crossing(self):
        reference = observations("A", [10, 18, 29, 46, 77], ["entered", "exited", "entered", "exited", "entered"])
        shifted = observations("B", [-63, -55, -27, 4], ["entered", "exited", "exited", "entered"])
        solution = reconcile(reference + shifted, "A", "B")
        self.assertEqual(solution["offset"], 73)
        self.assertEqual(len(solution["anchors"]), 4)

    def test_rejects_equally_good_repeated_sequences(self):
        reference = observations("A", [4, 8, 15, 44, 48, 55])
        shifted = observations("B", [104, 108, 115])
        solution = reconcile(reference + shifted, "A", "B")
        self.assertEqual(solution["status"], "unresolved")
        self.assertIsNone(solution["offset"])

    def test_disjoint_real_lab_recordings(self):
        fixture = json.loads((Path(__file__).parent / "fixtures/disjoint_lab.json").read_text())
        events = [{"id": str(i), "camera": camera, "recorded": time, "event": event, "zone": zone,
                   "track": track, "shared": True}
                  for i, (camera, time, zone, event, track) in enumerate(fixture["events"])]
        self.assertIsNone(reconcile(events, "A", "B")["offset"])

    def test_clock_jumps_halfway_through_a_recording(self):
        times = [1, 6, 17, 34, 45, 57, 71, 88]
        shifted = [t + (10 if i < 4 else 16) for i, t in enumerate(times)]
        self.assertIsNone(reconcile(observations("A", times) + observations("B", shifted), "A", "B")["offset"])

    def test_cannot_use_one_observation_twice(self):
        reference = observations("A", [8.7, 9])
        shifted = observations("B", [0])
        self.assertEqual(len(match_events(reference, shifted, 9, 0.5)), 1)

    def test_single_shared_crossing_is_insufficient(self):
        solution = reconcile(observations("A", [1, 5, 9]) + observations("B", [45]), "A", "B")
        self.assertEqual(solution["status"], "unresolved")
        self.assertEqual(solution["anchors"], [])


if __name__ == "__main__":
    unittest.main()
