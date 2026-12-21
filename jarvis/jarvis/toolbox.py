"""The things JARVIS can do, described for Gemini and wired to real code."""
import asyncio
import re
import tempfile
import time
from pathlib import Path

from .speech import synthesize
from .tools.apps import open_app, open_website
from .tools.essays import save_essay
from .tools.images import generate_image
from .tools.video import build_video

IMAGE_MODELS = ["gemini-3.1-flash-image-preview", "gemini-3.1-flash-lite-image", "gemini-2.5-flash-image"]


def _obj(props: dict, required: list[str]) -> dict:
    return {"type": "object", "properties": props, "required": required}


S = {"type": "string"}


def build_tools(client, memory, home: Path, current_model, voice: str,
                image_fn=None, synth_fn=None) -> dict:
    home = Path(home)
    for sub in ("Essays", "Images", "Videos"):
        (home / sub).mkdir(parents=True, exist_ok=True)
    synth_fn = synth_fn or synthesize
    gemini_images_off = {"until": 0.0}

    async def gemini_image(prompt: str):
        if client is None or time.time() < gemini_images_off["until"]:
            return None
        from google.genai import types

        for model in IMAGE_MODELS:
            try:
                resp = await client.aio.models.generate_content(
                    model=model, contents=prompt,
                    config=types.GenerateContentConfig(response_modalities=["IMAGE"]))
            except Exception:
                continue
            for cand in resp.candidates or []:
                for part in (cand.content.parts if cand.content else None) or []:
                    if part.inline_data and part.inline_data.data:
                        return part.inline_data.data
        gemini_images_off["until"] = time.time() + 3600  # free tier likely lacks images; skip for an hour
        return None

    async def make_image(prompt, folder):
        return await generate_image(prompt, folder, gemini=gemini_image)

    image_fn = image_fn or make_image

    # ---- tool functions -------------------------------------------------
    def t_open_app(name: str):
        return open_app(name)

    def t_open_website(target: str):
        return open_website(target)

    def t_save_essay(title: str, text: str):
        path = save_essay(title, text, home / "Essays")
        return {"result": f"Saved to {path}", "media": [{"kind": "file", "path": str(path)}]}

    async def t_generate_image(prompt: str):
        path = await image_fn(prompt, home / "Images")
        return {"result": f"Image saved to {path}", "media": [{"kind": "image", "path": str(path)}]}

    async def t_make_story_video(title: str, narration: str, scenes: list):
        scenes = [str(s) for s in scenes][:6] or [title]
        audio = await synth_fn(narration, voice)
        if not audio:
            return {"result": "I couldn't record the narration (the voice service is unreachable)."}
        try:
            images = await asyncio.gather(*(image_fn(s, home / "Images") for s in scenes))
        except Exception as e:
            return {"result": f"I couldn't make the pictures for the video: {e}"}
        out_dir = home / "Videos"
        out_dir.mkdir(parents=True, exist_ok=True)
        safe = re.sub(r"[^\w\- ]", "", title).strip()[:60] or "Video"
        out = out_dir / f"{safe} {time.strftime('%Y-%m-%d %H%M%S')}.mp4"
        with tempfile.TemporaryDirectory() as tmp:
            mp3 = Path(tmp) / "narration.mp3"
            mp3.write_bytes(audio)
            await asyncio.to_thread(build_video, list(images), mp3, out)
        return {"result": f"Video saved to {out}", "media": [{"kind": "video", "path": str(out)}]}

    def t_remember(fact: str):
        memory.add_fact(fact)
        return "Remembered."

    def t_forget(what: str):
        n = memory.forget(what)
        return f"Forgot {n} thing(s)." if n else "I had nothing stored about that."

    async def t_web_search(query: str):
        from google.genai import types

        resp = await client.aio.models.generate_content(
            model=current_model(), contents=query,
            config=types.GenerateContentConfig(tools=[types.Tool(google_search=types.GoogleSearch())]))
        return resp.text or "No results."

    # ---- declarations ---------------------------------------------------
    specs = [
        ("open_app", "Open an app on this Windows computer, e.g. Spotify, Word, Calculator, Settings.",
         _obj({"name": S}, ["name"]), t_open_app),
        ("open_website", "Open a website (domain or URL) or search for something in the browser. "
                         "Prefix with 'youtube ' to search YouTube.",
         _obj({"target": S}, ["target"]), t_open_website),
        ("save_essay", "Save a finished essay or piece of writing as a Word document. Use markdown ## for headings.",
         _obj({"title": S, "text": S}, ["title", "text"]), t_save_essay),
        ("generate_image", "Create a picture from a detailed description.",
         _obj({"prompt": S}, ["prompt"]), t_generate_image),
        ("make_story_video", "Make a narrated slideshow video (MP4). Write the narration script "
                             "(about 20-60 seconds when read aloud) and 3-6 detailed picture descriptions, one per scene.",
         _obj({"title": S, "narration": S, "scenes": {"type": "array", "items": S}},
              ["title", "narration", "scenes"]), t_make_story_video),
        ("remember", "Store a lasting fact about the user.", _obj({"fact": S}, ["fact"]), t_remember),
        ("forget", "Delete stored facts that contain this text.", _obj({"what": S}, ["what"]), t_forget),
        ("web_search", "Search the web for current information (news, weather, scores, prices, recent events).",
         _obj({"query": S}, ["query"]), t_web_search),
    ]
    return {name: ({"name": name, "description": desc, "parameters": params}, fn)
            for name, desc, params, fn in specs}
