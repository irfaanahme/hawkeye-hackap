"""Render two verified source excerpts on one relative timeline."""
import math
from pathlib import Path
import subprocess

from imageio_ffmpeg import get_ffmpeg_exe

from .archive import clock, digest, moment, stamp


def _ass_time(t):
    centis = round(t * 100)
    hours, rem = divmod(centis, 360000)
    minutes, rem = divmod(rem, 6000)
    return f"{hours}:{minutes:02d}:{rem//100:02d}.{rem%100:02d}"


def _captions(path, views, frames, fps, relative=False):
    header = """[Script Info]
ScriptType: v4.00+
PlayResX: 960
PlayResY: 324
[V4+ Styles]
Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding
Style: Clock,Arial,19,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,0,0,7,0,0,0,1
[Events]
Format: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text
"""
    with path.open("w", encoding="utf-8") as out:
        out.write(header)
        for i in range(frames):
            start, end = _ass_time(i / fps), _ass_time((i + 1) / fps)
            for side, view in enumerate(views):
                clock_text = clock(view["recorder_seconds"] + i / fps, relative)
                basis = "clip time" if relative else "recorder time"
                text = f"Camera {view['camera']}   |   {basis}   {clock_text}"
                out.write(f"Dialogue: 0,{start},{end},Clock,,0,0,0,,{{\\pos({12 + 480*side},282)}}{text}\n")


def render_replay(manifest, result, directory, seconds=None, duration=5.):
    if result["alignment"]["offset"] is None:
        raise ValueError("A synchronized replay requires a supported clock correction.")
    if "evidence_sha256" not in result:
        raise ValueError("Re-index the source recordings before rendering a replay.")
    if not math.isfinite(duration) or not .5 <= duration <= 15:
        raise ValueError("Choose a replay duration between 0.5 and 15 seconds.")
    if seconds is None:
        first = result["alignment"]["anchors"][0]["reference"]
        t = next(e["aligned"] for e in result["events"] if e["id"] == first)
        start = next((a for a,b in result["coverage"]["common_intervals"] if a <= t < b), t)
        seconds = max(start, t - 1)
    views = moment(result, seconds)["views"]
    paths, seeks, stamps = [], [], []
    for view in views:
        if not view["clips"]:
            raise ValueError("One camera has no recording at that instant.")
        # Prefer the covering part with the longest remaining duration if two DVR exports overlap.
        parts = [c for c in result["clips"] if c["camera"] == view["camera"]
                 and c["recorded_start"] <= view["recorder_seconds"] < c["recorded_start"] + c["duration"]]
        clip = max(parts, key=lambda c: c["recorded_start"] + c["duration"])
        relative = view["recorder_seconds"] - clip["recorded_start"]
        duration = min(duration, clip["duration"] - relative)
        source = (manifest.parent / clip["clip"]).resolve()
        before = stamp(source)
        if digest(source) != clip["sha256"]:
            raise ValueError("The source changed after indexing. Re-index before rendering a replay.")
        paths.append(source)
        stamps.append(before)
        seeks.append(relative)
    fps = 12
    frames = math.floor(duration * fps + 1e-6)
    if frames < 1:
        raise ValueError("Less than one replay frame remains before a recording gap.")
    directory = Path(directory).resolve()
    _captions(directory / "stamps.ass", views, frames, fps, result.get("time_basis") == "relative")
    cmd = [get_ffmpeg_exe(), "-nostdin", "-hide_banner", "-loglevel", "error", "-y"]
    for path, seek in zip(paths, seeks):
        cmd.extend(["-ss", f"{seek:.6f}", "-i", str(path)])
    prepare = ("setpts=PTS-STARTPTS,fps=12,scale=480:270:force_original_aspect_ratio=decrease,"
               "pad=480:270:(ow-iw)/2:(oh-ih)/2,setsar=1")
    filters = f"[0:v:0]{prepare}[a];[1:v:0]{prepare}[b];[a][b]hstack=shortest=1,pad=960:324:0:0,ass=stamps.ass[v]"
    output = directory / "replay.mp4"
    cmd.extend(["-filter_complex", filters, "-map", "[v]", "-an", "-frames:v", str(frames),
                "-c:v", "libx264", "-threads", "2", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(output)])
    done = subprocess.run(cmd, cwd=directory, capture_output=True, timeout=90)
    if done.returncode or not output.is_file() or output.stat().st_size == 0:
        raise ValueError("The local video encoder could not render these source excerpts.")
    if any(stamp(p) != old for p, old in zip(paths, stamps)):
        raise ValueError("A recording changed during replay export. Retry with stable inputs.")
    return output
