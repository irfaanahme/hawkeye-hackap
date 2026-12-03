"""Generate and score a controlled PS7 lab incident. No ground-truth timings go into the manifest."""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import random
import subprocess
import sys

import cv2
from imageio_ffmpeg import get_ffmpeg_exe
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from hawkeye.demo import DATA, Scene
from hawkeye.door import region, signature
from hawkeye.engine import reconstruct, write_json, install_case

RECT = [.58, .035, .84, .235]


def panel(frame, openness):
    h, w = frame.shape[:2]
    x, y, r, b = region(RECT, w, h)
    frame[y:b, x:r] = (24,31,32)
    leaf = round((r-x)*(1-.87*openness))
    cv2.rectangle(frame,(x,y),(x+leaf-1,b-1),(122,148,160),-1)
    for t in (.22,.48,.74):
        cx = x+round(t*leaf)
        cv2.line(frame,(cx,y+2),(cx,b-3),(54,77,81),max(1,leaf//18))
    cv2.rectangle(frame,(x,y),(r-1,b-1),(160,158,140),2)


def run():
    folder = DATA / "research/lab-door"
    folder.mkdir(parents=True, exist_ok=True)
    reference = datetime(2026,12,1,20,5,0,tzinfo=timezone.utc)
    rng = random.Random(179)
    skews = [rng.randint(-300,300) for _ in range(2)]
    cameras = []
    for i, cam in enumerate("AB"):
        scene = Scene(cam, (426,240), 1, True)
        camera = {"id":cam, "gates":[scene.gate(0,"Outside the lab",True)],"clips":[]}
        if cam == "A":
            door = {"rect": RECT,"zone":"Outside the lab"}
            for label, level in (("closed",0),("open",1)):
                ref = scene.background.copy()
                panel(ref,level)
                door[label] = signature(ref,RECT).astype(int).tolist()
            camera["door"] = door
        else:
            camera["presence_region"] = {"zone":"Hallway","rect":[.1,.36,.93,.95]}
        cut = 18 if i == 0 else 26
        for start,end in [(0,cut),(cut+2,46)]:
            stamp = reference + timedelta(seconds=skews[i]+start)
            name = f"{cam}_{stamp:%Y%m%dT%H%M%S}.mp4"
            cmd = [get_ffmpeg_exe(),"-nostdin","-loglevel","error","-y","-f","rawvideo","-pix_fmt","bgr24",
                   "-s","426x240","-r","5","-i","-","-c:v","libx264","-threads","2","-crf","33","-pix_fmt","yuv420p",
                   "-metadata","creation_time="+stamp.isoformat(),str(folder/name)]
            with subprocess.Popen(cmd,stdin=subprocess.PIPE) as proc:
                with proc.stdin as pipe:
                    for k in range((end-start)*5):
                        t=start+k/5
                        frame=scene.frame(t,[5.3,10.1,16.1,23.4,29.4,35.4,42.1],[1,-1,1,-1,1,-1,1],1)
                        if cam=="A":
                            panel(frame,float(np.clip((t-12)*2,0,1)*np.clip((17-t)*2,0,1)))
                        pipe.write(frame.tobytes())
                if proc.wait():raise RuntimeError("Encoding failed")
            camera["clips"].append({"file":name,"clock_source":"filename_and_metadata"})
        cameras.append(camera)
    case={"id":"lab-door-incident","title":"Lab door · incident reconstruction","source":"synthetic",
          "description":"Low-rate laboratory simulation with fragmented exports, a calibrated door and a hallway.",
          "provenance":"Controlled simulation; both recorder clocks shifted in filenames and MP4 metadata.",
          "detector":"motion","recorder_date":"2026-12-01","cameras":cameras}
    manifest=folder/"case.json"
    write_json(manifest,case)
    run=reconstruct(manifest,DATA)
    install_case(manifest,DATA)
    openings=[e["aligned"] for e in run["events"] if e["event"]=="door_opened"]
    expected_t=20*3600+5*60+skews[0]+12.5
    score={"offset_expected":skews[0]-skews[1],"offset":run["alignment"]["offset"],"matches":len(run["alignment"]["anchors"]),
           "door_expected_ref_seconds":expected_t,"door_openings":openings,
           "hallway_observations":sum(e["event"]=="seen" for e in run["events"]),"skews":skews}
    write_json(folder/"score.json",score)
    print(json.dumps(score,indent=2))
    assert run["alignment"]["offset"] is not None and abs(score["offset"]-score["offset_expected"]) <= .55
    assert len(openings)==1 and abs(openings[0]-expected_t)<=.55 and score["hallway_observations"]>0

if __name__ == "__main__":
    run()
