import unittest
from unittest.mock import patch
from pathlib import Path
from tempfile import TemporaryDirectory
import sqlite3

import numpy as np

from hawkeye.door import DoorMonitor, signature
from hawkeye.query import answer, live_answer
from hawkeye.engine import database, reconcile


class BriefTests(unittest.TestCase):
    def test_signed_search_boundary_with_noisy_crossings(self):
        for sign in (1, -1):
            events = []
            for i, (time, noise) in enumerate(zip([5, 10, 16, 23, 29, 35], [-.14, .25, -.09, .08, -.04, .22])):
                for camera, timestamp in (("A", 2000 + time), ("B", 2000 + time - sign*(900 + noise))):
                    events.append({"id":f"{camera}-{i}", "camera":camera, "recorded":timestamp,
                                   "zone":"Hall", "shared":True, "event":["entered", "exited"][i%2]})
            self.assertEqual(reconcile(events,"A","B")["offset"],sign*900)
            for event in events:
                if event["camera"] == "B":
                    event["recorded"] -= sign*100
            self.assertIsNone(reconcile(events,"A","B")["offset"])

    def test_occluded_gap_and_first_open_do_not_establish_an_opening(self):
        a=np.zeros((32,32,3),dtype=np.uint8)
        a[:, :16] = 160
        b=np.flip(a,axis=1).copy()
        rect=[0,0,1,1]
        spec={"zone":"Door","rect":rect,"open":signature(b,rect),"closed":signature(a,rect)}
        door=DoorMonitor(spec)
        for t,f,boxes in [(0,b,[]),(.4,b,[]),(1,a,[]),(1.4,a,[]),(2,b,[(0,0,32,32)]),(3.5,b,[]),(4,b,[])]:
            self.assertIsNone(door.observe(f,t,boxes))
        for t,f in [(5,a),(5.4,a),(6,b)]:
            self.assertIsNone(door.observe(f,t,[]))
        self.assertEqual(door.observe(b,6.4,[])[0],6)

    def test_grounded_window_excludes_far_tracks_and_one_crossing_is_not_identity(self):
        def event(t,kind,track):
            return {"id":str(t), "recorded":t,"aligned":t,"event":kind,"camera":"A","track":track,"entity":track,
                    "zone":"Outside the lab" if kind=="door_opened" else "Hallway","group":None,"bbox":[1,1,2,2]}
        events=[event(1000,"door_opened","door"),event(698,"seen","outside"),event(710,"seen","p"),
                event(1005,"seen","p"),event(1200,"seen","q"),event(1004,"entered","line-only")]
        r={"alignment":{"status":"aligned"},"events":events}
        with TemporaryDirectory() as tmp:
            db=Path(tmp)/"events.sqlite"
            database(db,events)
            got=answer("Who was in the hallway within 5 minutes of the door opening?",r,db)
            with patch("hawkeye.query.interpret", return_value=({"mode":"unsupported"}, "test interpreter")):
                crossings = answer("Show all crossings", r, db)
            self.assertEqual([e["event"] for e in crossings["events"]], ["entered"])
        self.assertEqual(got["anchor"]["event"],"door_opened")
        self.assertEqual([e["id"] for e in got["events"]],["1005","1200"])
        self.assertEqual(got["track_count"],2)

    def test_live_query_uses_recorded_evidence(self):
        with TemporaryDirectory() as tmp:
            directory=Path(tmp)
            record={"id":"live-1","camera":"Webcam","zone":"Live center line","event":"entered","recorded":1800000000,
                    "aligned":None,"entity":"live-1","group":None,"bbox":[1,2,3,4]}
            database(directory/"events.sqlite",[record])
            with patch("hawkeye.query.interpret",return_value=({"mode":"timeline"},"test interpreter")):
                got=live_answer("Show all crossings",directory)
                missing=live_answer("Who exited?",directory)
            with patch("hawkeye.query.interpret",return_value=({"mode":"unsupported"},"test interpreter")):
                self.assertEqual(live_answer("Show all crossings", directory)["events"][0]["id"], "live-1")
            self.assertEqual(got["events"][0]["bbox"],record["bbox"])
            self.assertTrue(got["events"][0]["crop_url"].endswith("live-1-crop.jpg"))
            self.assertEqual(missing["events"],[])
