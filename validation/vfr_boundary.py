"""Stress the PDF's 15-minute example with alternating 3/8 fps timestamps and opposed color casts."""
from pathlib import Path
import subprocess
import sys
import cv2
from imageio_ffmpeg import get_ffmpeg_exe
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from hawkeye.demo import DATA, Scene
from hawkeye.engine import reconstruct, write_json


def run():
    work=DATA/"research/vfr-boundary"
    work.mkdir(parents=True,exist_ok=True)
    cams=[]
    for idx,label in enumerate("AB"):
        scene=Scene(label,(352,288),1,True)
        date=["2026-12-01T20:04:00","2026-12-01T19:49:00"][idx]
        name=label+"_"+date.replace("-","").replace(":","")+".mp4"
        cast=["colorchannelmixer=rr=.65:gg=1.24:bb=.72","colorchannelmixer=rr=1.28:gg=.91:bb=.62"][idx]
        vf="select='if(mod(floor(t/4),2),not(mod(n,3)),not(mod(n,8)))',"+cast+",gblur=sigma=0.6"
        cmd=[get_ffmpeg_exe(),"-nostdin","-loglevel","error","-y","-f","rawvideo","-pix_fmt","bgr24","-s","352x288","-r","24",
             "-i","-","-vf",vf,"-fps_mode","vfr","-c:v","libx264","-crf","33","-threads","2","-pix_fmt","yuv420p",
             "-metadata","creation_time="+date+"Z",str(work/name)]
        with subprocess.Popen(cmd,stdin=subprocess.PIPE) as proc:
            with proc.stdin as pipe:
                for n in range(40*24):
                    pipe.write(scene.frame(n/24,[5.3,10.1,16.1,23.4,29.4,35.4],[1,-1,1,-1,1,-1],1).tobytes())
            if proc.wait(): raise RuntimeError("VFR encoding failed")
        cams.append({"id":label,"gates":[scene.gate(0,"Outside the lab",True)],"clips":[{"file":name,"clock_source":"filename_and_metadata"}]})
    manifest=work/"case.json"
    write_json(manifest,{"id":"boundary-vfr","title":"Variable-rate recorder boundary","description":"Synthetic stress test",
                         "provenance":"Known +4 and -11 minute recorder shifts","source":"synthetic","detector":"motion",
                         "recorder_date":"2026-12-01","cameras":cams})
    r=reconstruct(manifest,work)
    reader=cv2.VideoCapture(str(work/cams[0]["clips"][0]["file"]))
    stamps=[]
    while reader.grab():stamps.append(reader.get(cv2.CAP_PROP_POS_MSEC)/1000)
    reader.release()
    report={"known_offset":900,"measured_offset":r["alignment"]["offset"],"reason":r["alignment"].get("reason"),
            "frame_intervals_seconds":sorted({round(b-a,3) for a,b in zip(stamps,stamps[1:])}),"matches":len(r["alignment"]["anchors"])}
    write_json(work/"score.json",report)
    print(report)

if __name__=="__main__":
    run()
