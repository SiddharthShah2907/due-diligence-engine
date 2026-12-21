import subprocess

import imageio_ffmpeg
import pytest

from jarvis.tools.images import generate_image
from jarvis.tools.video import build_video, media_duration

PNG = None


def _png(path, colour):
    ff = imageio_ffmpeg.get_ffmpeg_exe()
    subprocess.run([ff, "-y", "-loglevel", "error", "-f", "lavfi", "-i",
                    f"color=c={colour}:s=640x360", "-frames:v", "1", str(path)], check=True)
    return path


async def test_image_falls_back_when_gemini_gives_nothing(tmp_path):
    fetched = []

    async def gemini(prompt):
        return None

    async def fetch(url):
        fetched.append(url)
        return b"\x89PNG fake"

    p = await generate_image("a red fox", tmp_path, gemini=gemini, fetch=fetch)
    assert p.read_bytes() == b"\x89PNG fake"
    assert fetched[0].startswith("https://image.pollinations.ai/prompt/a%20red%20fox")


async def test_image_prefers_gemini(tmp_path):
    async def gemini(prompt):
        return b"gem"

    async def fetch(url):
        raise AssertionError("should not fetch")

    p = await generate_image("x", tmp_path, gemini=gemini, fetch=fetch)
    assert p.read_bytes() == b"gem" and p.parent == tmp_path


async def test_image_both_fail_raises(tmp_path):
    async def gemini(prompt):
        raise RuntimeError("quota")

    async def fetch(url):
        raise OSError("offline")

    with pytest.raises(RuntimeError):
        await generate_image("x", tmp_path, gemini=gemini, fetch=fetch)


def test_build_video_matches_audio_length(tmp_path):
    imgs = [_png(tmp_path / f"{i}.png", c) for i, c in enumerate(["red", "green", "blue"])]
    audio = tmp_path / "a.mp3"
    subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-loglevel", "error", "-f", "lavfi",
                    "-i", "anullsrc=r=24000:cl=mono", "-t", "3", str(audio)], check=True)
    out = build_video(imgs, audio, tmp_path / "out.mp4")
    assert 2.5 <= media_duration(out) <= 3.6
