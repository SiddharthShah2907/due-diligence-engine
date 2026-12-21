"""Start JARVIS: local server + an app-style Edge window."""
import os
import shutil
import socket
import subprocess
import sys
import webbrowser
from pathlib import Path

from aiohttp import web

from jarvis import config
from jarvis.brain import Brain
from jarvis.memory import Memory
from jarvis.server import CLIENTS, make_app
from jarvis.toolbox import build_tools

# Tried in order; a model Google has retired or rate-limited is skipped automatically.
MODELS = ["gemini-3.8-flash", "gemini-3.6-flash", "gemini-3.5-flash-lite",
          "gemini-2.5-flash", "gemini-flash-latest"]


def brain_factory(cfg):
    if not cfg.get("api_key"):
        return None
    from google import genai

    client = genai.Client(api_key=cfg["api_key"])
    home = config.data_dir()
    brain = Brain(client, Memory(home / "memory.db"), {}, MODELS, cfg.get("user_name", ""))
    brain.tools = build_tools(client, brain.memory, home, lambda: brain.models[0], cfg["voice"])
    return brain


def free_port(start=8765) -> int:
    for port in range(start, start + 50):
        with socket.socket() as s:
            if s.connect_ex(("127.0.0.1", port)) != 0:
                return port
    raise RuntimeError("No free port")


def open_window(url: str) -> None:
    if sys.platform == "win32":
        candidates = [shutil.which("msedge"),
                      os.path.expandvars(r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe"),
                      os.path.expandvars(r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe")]
        for exe in candidates:
            if exe and Path(exe).exists():
                subprocess.Popen([exe, f"--app={url}", "--window-size=1100,760",
                                  "--autoplay-policy=no-user-gesture-required"])
                return
    webbrowser.open(url)


def main():
    port = free_port()
    url = f"http://127.0.0.1:{port}/"
    app = make_app(brain_factory)

    async def on_start(_):
        if "--no-window" not in sys.argv:
            open_window(url)
        print(f"JARVIS is running at {url}  (close this window to stop him)")

    tasks = []

    async def watchdog(app_):
        # Stop once the JARVIS window has been closed for a little while.
        import asyncio

        async def loop():
            seen, idle = False, 0
            while True:
                await asyncio.sleep(1)
                if app_[CLIENTS]["n"]:
                    seen, idle = True, 0
                elif seen:
                    idle += 1
                    if idle >= 15:
                        os._exit(0)

        tasks.append(asyncio.create_task(loop()))

    app.on_startup.append(on_start)
    if "--keep-running" not in sys.argv:
        app.on_startup.append(watchdog)
    web.run_app(app, host="127.0.0.1", port=port, print=None)


if __name__ == "__main__":
    main()
