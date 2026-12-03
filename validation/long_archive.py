"""Run two actual two-hour, low-frame-rate synthetic DVR files through normal indexing."""
from pathlib import Path
import json
import subprocess
import sys
from imageio_ffmpeg import get_ffmpeg_exe
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from hawkeye.engine import reconstruct, write_json
from hawkeye.demo import DATA


def run():
    source = DATA / "cases/service-entrance"
    work = DATA / "research/two-hour"
    work.mkdir(parents=True, exist_ok=True)
    case = json.loads((source / "case.json").read_text())
    case.update(id="two-hour-soak", title="Two-hour synthetic archive")
    for cam in case["cameras"]:
        clip = cam["clips"][0]
        path = work / clip["file"]
        subprocess.run([get_ffmpeg_exe(), "-nostdin", "-loglevel", "error", "-y", "-i", str(source / path.name),
                        "-vf", "fps=3,scale=352:288,tpad=start_duration=3600:start_mode=clone:stop_duration=3600:stop_mode=clone",
                        "-t", "7200", "-an", "-c:v", "libx264", "-threads","2","-preset","veryfast","-crf","31",
                        str(path)], check=True)
    manifest = work / "case.json"
    write_json(manifest, case)
    result = reconstruct(manifest, work)
    report = {"clips": [{k:c[k] for k in ("camera","fps","duration","frames")} for c in result["clips"]],
              "elapsed_seconds": result["elapsed"], "expected_offset": 47, "offset": result["alignment"]["offset"],
              "observations": len(result["events"]), "matches":len(result["alignment"]["anchors"])}
    write_json(work / "score.json", report)
    print(json.dumps(report,indent=2))

if __name__ == "__main__":
    run()
