"""Read an explicitly configured recorder clock encoded in both a filename and MP4 metadata."""
from datetime import datetime, timezone
from pathlib import Path
import re
import subprocess

from imageio_ffmpeg import get_ffmpeg_exe


def recorder_start(path: Path, day: str):
    match = re.search(r"(?:^|_)(\d{8}T\d{6})(?:_|$)", path.stem)
    if not match:
        raise ValueError(f"{path.name} requires a YYYYMMDDTHHMMSS timestamp.")
    filename_clock = datetime.strptime(match[1], "%Y%m%dT%H%M%S").replace(tzinfo=timezone.utc)
    process = subprocess.run([get_ffmpeg_exe(), "-nostdin", "-loglevel", "error", "-i", str(path),
                              "-map_metadata", "0", "-f", "ffmetadata", "pipe:1"],
                             capture_output=True, text=True, timeout=30)
    tag = re.search(r"(?mi)^creation_time=([^\r\n]+)", process.stdout)
    if process.returncode or not tag:
        raise ValueError(f"No readable container creation_time in {path.name}.")
    metadata = datetime.fromisoformat(tag[1].replace("Z", "+00:00"))
    if metadata.tzinfo is None or abs((metadata - filename_clock).total_seconds()) >= 1:
        raise ValueError(f"Filename and container clocks disagree in {path.name}.")
    base = datetime.strptime(day, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    return (metadata - base).total_seconds()
