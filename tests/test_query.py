import unittest

from hawkeye.query import DOOR_STATE, answer, normalise


class QueryGroundingTests(unittest.TestCase):
    def test_model_cannot_add_unrequested_time_or_direction_filters(self):
        result = normalise(
            "What happened at the shared doorway?",
            {"mode": "timeline", "event": "entered", "start": "18:00:00", "end": "18:00:05"},
            ["Shared doorway"],
        )
        self.assertEqual(result["zone"], "Shared doorway")
        self.assertIsNone(result["event"])
        self.assertIsNone(result["start"])
        self.assertIsNone(result["end"])

    def test_relative_window_distinguishes_the_anchor_from_matches(self):
        result = normalise(
            "What happened within five seconds after the first entry at the shared doorway?",
            {"mode": "timeline", "event": "entered"},
            ["Shared doorway"],
        )
        self.assertEqual(result["mode"], "near_event")
        self.assertEqual(result["seconds"], 5)
        self.assertEqual(result["anchor_event"], "entered")
        self.assertEqual(result["anchor_zone"], "Shared doorway")
        self.assertIsNone(result["zone"])
        self.assertIsNone(result["event"])

    def test_door_state_question_is_answered_without_inventing_evidence(self):
        for question in ("Who entered after the door was opened?", "Who opened the door?", "When was the door closed?"):
            reply = answer(question, {"alignment": {"status": "aligned"}}, None)
            self.assertEqual(reply["events"], [])
            self.assertIn("Door position", reply["text"])
        self.assertIsNone(DOOR_STATE.search("Who entered the doorway?"))

    def test_person_names_are_outside_the_event_index(self):
        parsed = normalise("What is the name of this person?", {"mode": "timeline"}, ["Shared doorway"])
        self.assertEqual(parsed["mode"], "unsupported")


if __name__ == "__main__":
    unittest.main()
