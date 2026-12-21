"""Local web server: serves the UI and talks to it over a WebSocket."""
import asyncio
import base64
from pathlib import Path

from aiohttp import WSMsgType, web

from . import config
from .speech import clean_for_speech, split_sentences, synthesize

WEB = Path(__file__).parent / "web"
CLIENTS = web.AppKey("clients", dict)  # {"n": open JARVIS windows}


def _startfile(path: str) -> None:
    import os
    os.startfile(path)  # type: ignore[attr-defined]  # Windows only


def make_app(brain_factory, synth=synthesize, opener=_startfile) -> web.Application:
    app = web.Application()
    app[CLIENTS] = {"n": 0}
    state = {"cfg": config.load()}
    state["brain"] = brain_factory(state["cfg"])

    async def index(_):
        return web.FileResponse(WEB / "index.html")

    async def status(_):
        return web.json_response({"has_key": state["brain"] is not None,
                                  "voice": state["cfg"]["voice"]})

    async def set_key(request):
        body = await request.json()
        key = str(body.get("api_key", "")).strip()
        if not key:
            return web.json_response({"ok": False, "error": "Empty key"}, status=400)
        state["cfg"]["api_key"] = key
        config.save(state["cfg"])
        state["brain"] = brain_factory(state["cfg"])
        return web.json_response({"ok": True})

    def safe_file(tail: str) -> Path:
        root = config.data_dir().resolve()
        target = (root / tail).resolve()
        if not target.is_relative_to(root) or target.name in ("config.json", "memory.db"):
            raise web.HTTPForbidden()
        if not target.is_file():
            raise web.HTTPNotFound()
        return target

    async def files(request):
        return web.FileResponse(safe_file(request.match_info["tail"]))

    async def open_file(request):
        url = str((await request.json()).get("url", ""))
        if not url.startswith("/files/"):
            raise web.HTTPForbidden()
        from urllib.parse import unquote
        target = safe_file(unquote(url[len("/files/"):]))
        try:
            opener(str(target))
        except OSError as e:
            return web.json_response({"ok": False, "error": str(e)}, status=500)
        return web.json_response({"ok": True})

    def to_url(path: str) -> str:
        root = config.data_dir().resolve()
        try:
            return "/files/" + Path(path).resolve().relative_to(root).as_posix()
        except ValueError:
            return ""

    async def ws_handler(request):
        ws = web.WebSocketResponse(heartbeat=30)
        await ws.prepare(request)
        app[CLIENTS]["n"] += 1
        try:
            await serve_ws(ws)
        finally:
            app[CLIENTS]["n"] -= 1
        return ws

    async def serve_ws(ws):
        lock = asyncio.Lock()

        async def send(msg):
            async with lock:
                if not ws.closed:
                    await ws.send_json(msg)

        async for msg in ws:
            if msg.type != WSMsgType.TEXT:
                continue
            data = msg.json()
            if data.get("type") == "reset" and state["brain"] is not None:
                state["brain"].memory.clear_conversation()
                await send({"type": "done"})
            elif data.get("type") == "user":
                await converse(str(data.get("text", "")), send)

    async def converse(text, send):
        brain = state["brain"]
        if brain is None:
            await send({"type": "error", "text": "I need a Gemini API key first."})
            await send({"type": "done"})
            return
        voice = state["cfg"]["voice"]
        queue: asyncio.Queue = asyncio.Queue()

        async def speaker():
            seq = 0
            while True:
                item = await queue.get()
                if item is None:
                    return
                sentence, task = item
                mp3 = await task
                if mp3:
                    await send({"type": "audio", "seq": seq, "mp3": base64.b64encode(mp3).decode()})
                else:
                    await send({"type": "speak", "seq": seq, "text": sentence})
                seq += 1

        def say(sentence):
            spoken = clean_for_speech(sentence)
            if spoken:
                queue.put_nowait((spoken, asyncio.create_task(synth(spoken, voice))))

        speaking = asyncio.create_task(speaker())
        buf = ""
        try:
            async for event in brain.respond(text):
                if event["type"] == "text":
                    await send(event)
                    buf += event["text"]
                    done, buf = split_sentences(buf)
                    for s in done:
                        say(s)
                elif event["type"] == "media":
                    await send({**event, "url": to_url(event["path"])})
                else:
                    await send(event)
                    if event["type"] == "error":
                        say(event["text"])
            say(buf)
        finally:
            queue.put_nowait(None)
            await speaking
            await send({"type": "done"})

    app.router.add_get("/", index)
    app.router.add_get("/api/status", status)
    app.router.add_post("/api/key", set_key)
    app.router.add_get("/files/{tail:.*}", files)
    app.router.add_post("/api/open", open_file)
    app.router.add_get("/ws", ws_handler)
    app.router.add_static("/static", WEB)
    return app
