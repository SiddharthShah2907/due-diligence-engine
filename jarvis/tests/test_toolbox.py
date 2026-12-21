import subprocess
from pathlib import Path

import imageio_ffmpeg

from jarvis.memory import Memory
from jarvis.toolbox import build_tools

EXPECTED = {"open_app", "open_website", "save_essay", "generate_image", "make_story_video",
            "remember", "forget", "web_search"}


def tools(tmp_path, **kw):
    return build_tools(client=None, memory=Memory(tmp_path / "m.db"), home=tmp_path,
                       current_model=lambda: "m", voice="v", **kw)


def test_all_tools_declared(tmp_path):
    t = tools(tmp_path)
    assert set(t) == EXPECTED
    for name, (decl, fn) in t.items():
        assert decl["name"] == name and decl["description"]


def test_remember_and_forget(tmp_path):
    t = tools(tmp_path)
    t["remember"][1](fact="Likes chemistry")
    assert "Forgot 1" in t["forget"][1](what="chemistry")


def test_essay_lands_in_essays_folder(tmp_path):
    out = tools(tmp_path)["save_essay"][1](title="T", text="body")
    assert out["media"][0]["kind"] == "file"
    assert Path(out["media"][0]["path"]).parent == tmp_path / "Essays"


async def test_story_video_end_to_end_with_fakes(tmp_path):
    ff = imageio_ffmpeg.get_ffmpeg_exe()

    async def fake_image(prompt, folder):
        p = Path(folder) / f"{abs(hash(prompt))}.png"
        subprocess.run([ff, "-y", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=navy:s=320x180",
                        "-frames:v", "1", str(p)], check=True)
        return p

    async def fake_synth(text, voice):
        out = tmp_path / "n.mp3"
        subprocess.run([ff, "-y", "-loglevel", "error", "-f", "lavfi", "-i", "anullsrc=r=24000:cl=mono",
                        "-t", "2", str(out)], check=True)
        return out.read_bytes()

    t = tools(tmp_path, image_fn=fake_image, synth_fn=fake_synth)
    out = await t["make_story_video"][1](title="Volcanoes", narration="Lava is hot.",
                                         scenes=["volcano", "lava"])
    video = Path(out["media"][0]["path"])
    assert video.exists() and video.parent == tmp_path / "Videos" and video.suffix == ".mp4"


async def test_story_video_without_voice_reports_error(tmp_path):
    async def no_synth(text, voice):
        return None

    t = tools(tmp_path, synth_fn=no_synth, image_fn=None)
    out = await t["make_story_video"][1](title="x", narration="y", scenes=["a"])
    assert "couldn't" in out["result"].lower()
