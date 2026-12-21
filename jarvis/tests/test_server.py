import asyncio
import base64
import json

from aiohttp.test_utils import TestClient, TestServer

from jarvis.server import CLIENTS, make_app
from jarvis.speech import clean_for_speech, split_sentences


def test_split_sentences_keeps_remainder():
    done, rest = split_sentences("Hello there. How are")
    assert done == ["Hello there."] and rest == "How are"


def test_split_on_newline_and_ignores_decimals():
    done, rest = split_sentences("Pi is 3.14 roughly!\n- step one\nand")
    assert done == ["Pi is 3.14 roughly!", "- step one"] and rest == "and"


def test_clean_for_speech_strips_markdown():
    assert clean_for_speech("**Bold** and `code` - [link](http://x)") == "Bold and code - link"


class FakeBrain:
    def __init__(self, events):
        self.events = events

    async def respond(self, text):
        for e in self.events:
            yield e


async def run_ws(tmp_path, monkeypatch, events, synth):
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    app = make_app(lambda cfg: FakeBrain(events), synth=synth)
    async with TestClient(TestServer(app)) as client:
        ws = await client.ws_connect("/ws")
        await ws.send_json({"type": "user", "text": "hi"})
        got = []
        while True:
            msg = await asyncio.wait_for(ws.receive_json(), 5)
            got.append(msg)
            if msg["type"] == "done":
                return got


async def test_each_sentence_gets_audio_in_order(tmp_path, monkeypatch):
    async def synth(text, voice):
        await asyncio.sleep(0.05 if text.startswith("Hello") else 0)
        return text.encode()

    got = await run_ws(tmp_path, monkeypatch,
                       [{"type": "text", "text": "Hello there. How"},
                        {"type": "text", "text": " are you?"}], synth)
    audio = [m for m in got if m["type"] == "audio"]
    assert [base64.b64decode(a["mp3"]).decode() for a in audio] == ["Hello there.", "How are you?"]
    assert [a["seq"] for a in audio] == [0, 1]
    assert [m["text"] for m in got if m["type"] == "text"] == ["Hello there. How", " are you?"]


async def test_no_tts_falls_back_to_browser_speech(tmp_path, monkeypatch):
    async def synth(text, voice):
        return None

    got = await run_ws(tmp_path, monkeypatch, [{"type": "text", "text": "Hi. Bye."}], synth)
    assert [m["text"] for m in got if m["type"] == "speak"] == ["Hi.", "Bye."]


async def test_media_path_becomes_url_and_errors_are_spoken(tmp_path, monkeypatch):
    async def synth(text, voice):
        return None

    img = tmp_path / "Images" / "fox.png"
    img.parent.mkdir()
    img.write_bytes(b"x")
    got = await run_ws(tmp_path, monkeypatch,
                       [{"type": "media", "kind": "image", "path": str(img)},
                        {"type": "error", "text": "Out of allowance."}], synth)
    media = next(m for m in got if m["type"] == "media")
    assert media["url"] == "/files/Images/fox.png"
    assert any(m["type"] == "speak" and m["text"] == "Out of allowance." for m in got)


async def test_files_cannot_escape_data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path / "home"))
    (tmp_path / "secret.txt").write_text("s")
    app = make_app(lambda cfg: None)
    async with TestClient(TestServer(app)) as client:
        r = await client.get("/files/..%2Fsecret.txt")
        assert r.status in (403, 404)


async def test_no_key_asks_for_one_then_key_saves(tmp_path, monkeypatch):
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    app = make_app(lambda cfg: FakeBrain([]) if cfg["api_key"] else None)
    async with TestClient(TestServer(app)) as client:
        assert (await (await client.get("/api/status")).json())["has_key"] is False
        r = await client.post("/api/key", json={"api_key": " abc "})
        assert r.status == 200
        assert json.loads((tmp_path / "config.json").read_text())["api_key"] == "abc"
        assert (await (await client.get("/api/status")).json())["has_key"] is True


async def test_open_file_only_inside_data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path / "home"))
    opened = []
    app = make_app(lambda cfg: None, opener=opened.append)
    essay = tmp_path / "home" / "Essays" / "a.docx"
    essay.parent.mkdir(parents=True)
    essay.write_bytes(b"x")
    async with TestClient(TestServer(app)) as client:
        ok = await client.post("/api/open", json={"url": "/files/Essays/a.docx"})
        bad = await client.post("/api/open", json={"url": "/files/../../etc/passwd"})
        assert ok.status == 200 and bad.status in (403, 404)
        assert opened == [str(essay.resolve())]


async def test_client_count_tracks_open_windows(tmp_path, monkeypatch):
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    app = make_app(lambda cfg: None)
    async with TestClient(TestServer(app)) as client:
        ws = await client.ws_connect("/ws")
        await asyncio.sleep(0.05)
        assert app[CLIENTS]["n"] == 1
        await ws.close()
        await asyncio.sleep(0.05)
        assert app[CLIENTS]["n"] == 0
