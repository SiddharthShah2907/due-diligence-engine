"""Stitch pictures and narration into an MP4 with slow zooms and crossfades."""
import re
import subprocess
from pathlib import Path

import imageio_ffmpeg

FPS = 25
FADE = 0.8


def _ff() -> str:
    return imageio_ffmpeg.get_ffmpeg_exe()


def media_duration(path: Path) -> float:
    out = subprocess.run([_ff(), "-i", str(path)], capture_output=True, text=True).stderr
    m = re.search(r"Duration: (\d+):(\d+):([\d.]+)", out)
    if not m:
        raise RuntimeError(f"Couldn't read the length of {path}")
    h, mnt, s = m.groups()
    return int(h) * 3600 + int(mnt) * 60 + float(s)


def build_video(images: list[Path], audio: Path, out: Path) -> Path:
    if not images:
        raise ValueError("A video needs at least one picture")
    n = len(images)
    total = max(media_duration(audio), 1.0)
    fade = FADE if n > 1 else 0.0
    each = (total + (n - 1) * fade) / n
    frames = max(int(round(each * FPS)), 2)
    args = [_ff(), "-y", "-loglevel", "error"]
    for img in images:
        args += ["-i", str(img)]
    args += ["-i", str(audio)]
    parts = []
    for i in range(n):
        zin = i % 2 == 0  # alternate zooming in and out
        z = f"1+0.12*on/{frames}" if zin else f"1.12-0.12*on/{frames}"
        parts.append(
            f"[{i}:v]scale=1920:1080:force_original_aspect_ratio=increase,crop=1920:1080,"
            f"zoompan=z='{z}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s=1280x720:fps={FPS},"
            f"setsar=1,format=yuv420p[v{i}]"
        )
    last = "v0"
    for i in range(1, n):
        offset = i * (each - fade)
        parts.append(f"[{last}][v{i}]xfade=transition=fade:duration={fade}:offset={offset:.3f}[x{i}]")
        last = f"x{i}"
    args += ["-filter_complex", ";".join(parts), "-map", f"[{last}]", "-map", f"{n}:a",
             "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(out)]
    result = subprocess.run(args, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError("Video stitching failed: " + result.stderr[-500:])
    return Path(out)
