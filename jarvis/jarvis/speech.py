"""Turning streamed text into speech, a sentence at a time."""
import re

_END = re.compile(r"(?<=[.!?…])[\"')\]]*\s+|\n+")


def split_sentences(buf: str) -> tuple[list[str], str]:
    """Return the complete sentences in buf and the unfinished remainder."""
    done = []
    start = 0
    for m in _END.finditer(buf):
        piece = buf[start:m.end()].strip()
        if piece:
            done.append(piece)
        start = m.end()
    return done, buf[start:]


def clean_for_speech(text: str) -> str:
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)  # links -> their words
    text = re.sub(r"[*_`#>]+", "", text)
    return re.sub(r"\s+", " ", text).strip()


async def synthesize(text: str, voice: str) -> bytes | None:
    """MP3 bytes from Microsoft's free neural voices, or None if unavailable."""
    try:
        import edge_tts

        audio = bytearray()
        async for chunk in edge_tts.Communicate(text, voice).stream():
            if chunk.get("type") == "audio":
                audio.extend(chunk["data"])
        return bytes(audio) or None
    except Exception:
        return None
