"""Open Windows apps and websites."""
import difflib
import os
import re
import webbrowser
from pathlib import Path
from urllib.parse import quote_plus

KNOWN_APPS = {
    "spotify": "spotify:",
    "settings": "ms-settings:",
    "calculator": "calc",
    "calc": "calc",
    "notepad": "notepad",
    "word": "winword",
    "microsoft word": "winword",
    "excel": "excel",
    "powerpoint": "powerpnt",
    "edge": "msedge",
    "microsoft edge": "msedge",
    "file explorer": "explorer",
    "explorer": "explorer",
    "files": "explorer",
    "camera": "microsoft.windows.camera:",
    "paint": "mspaint",
    "clock": "ms-clock:",
    "alarms": "ms-clock:",
    "store": "ms-windows-store:",
    "microsoft store": "ms-windows-store:",
    "mail": "outlookmail:",
    "outlook": "outlookmail:",
    "calendar": "outlookcal:",
    "photos": "ms-photos:",
    "teams": "msteams:",
    "onenote": "onenote:",
    "whatsapp": "whatsapp:",
    "xbox": "xbox:",
}


def _start_menu_shortcuts() -> list[Path]:
    roots = [
        Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData")) / "Microsoft/Windows/Start Menu/Programs",
        Path(os.environ.get("APPDATA", "")) / "Microsoft/Windows/Start Menu/Programs",
    ]
    found = []
    for root in roots:
        if root.is_dir():
            found.extend(root.rglob("*.lnk"))
    return found


def _default_launcher(target: str) -> None:
    os.startfile(target)  # type: ignore[attr-defined]  # Windows only


def open_app(name: str, launcher=None, start_menu=None) -> str:
    launcher = launcher or _default_launcher
    key = name.lower().strip().removesuffix(" app")
    target = KNOWN_APPS.get(key)
    if target is None:
        shortcuts = _start_menu_shortcuts() if start_menu is None else start_menu
        by_name = {p.stem.lower(): p for p in shortcuts}
        hit = next((n for n in by_name if n.startswith(key) or key in n.split()), None)
        if hit is None:
            close = difflib.get_close_matches(key, list(by_name), n=1, cutoff=0.6)
            hit = close[0] if close else None
        target = str(by_name[hit]) if hit else None
    if target is None:
        return f"I couldn't find an app called {name} on this computer."
    try:
        launcher(target)
    except OSError as e:
        return f"I couldn't open {name}: {e}"
    return f"Opened {name}."


_DOMAIN = re.compile(r"^(https?://)?[\w-]+(\.[\w-]+)+(/\S*)?$", re.I)


def open_website(target: str, opener=webbrowser.open) -> str:
    t = target.strip()
    if _DOMAIN.match(t):
        url = t if t.lower().startswith("http") else f"https://{t}"
    elif t.lower().startswith("youtube "):
        url = "https://www.youtube.com/results?search_query=" + quote_plus(t[8:].strip())
    else:
        url = "https://www.google.com/search?q=" + quote_plus(t)
    opener(url)
    return f"Opened {url}"
