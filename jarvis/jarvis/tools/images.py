"""Make pictures: Gemini's image model first, a free no-key service as backup."""
import time
from pathlib import Path
from urllib.parse import quote

FALLBACK_URL = "https://image.pollinations.ai/prompt/{}?width=1280&height=720&nologo=true"


async def _http_fetch(url: str) -> bytes:
    import aiohttp

    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=120)) as s:
        async with s.get(url) as r:
            r.raise_for_status()
            return await r.read()


async def generate_image(prompt: str, folder: Path, gemini=None, fetch=None) -> Path:
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    data = None
    errors = []
    if gemini is not None:
        try:
            data = await gemini(prompt)
        except Exception as e:  # free tier may not include image models
            errors.append(f"Gemini: {e}")
    if not data:
        try:
            data = await (fetch or _http_fetch)(FALLBACK_URL.format(quote(prompt)))
        except Exception as e:
            errors.append(f"backup service: {e}")
    if not data:
        raise RuntimeError("I couldn't make that picture (" + "; ".join(errors) + ")")
    slug = "".join(c if c.isalnum() else "-" for c in prompt.lower())[:40].strip("-") or "image"
    path = folder / f"{slug}-{int(time.time() * 1000)}.png"
    path.write_bytes(data)
    return path
