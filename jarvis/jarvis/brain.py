"""The conversation loop: Gemini + function calling + memory."""
import asyncio
import inspect

from google.genai import types

from .memory import Memory
from .prompt import system_prompt

QUOTA_MSG = "I've used up today's free allowance with Google. It resets tomorrow, sir."
MAX_ROUNDS = 6


def _code(err: Exception) -> int | None:
    code = getattr(err, "code", None)
    if isinstance(code, int):
        return code
    text = str(err)
    for c, words in ((429, ("RESOURCE_EXHAUSTED", "429")), (404, ("NOT_FOUND", "404"))):
        if any(w in text for w in words):
            return c
    return None


def _as_part(part) -> types.Part:
    if isinstance(part, types.Part):
        return part
    fc = getattr(part, "function_call", None)
    if fc is not None:
        return types.Part(function_call=types.FunctionCall(name=fc.name, args=dict(fc.args or {}),
                                                           id=getattr(fc, "id", None)))
    return types.Part(text=getattr(part, "text", "") or "")


class Brain:
    def __init__(self, client, memory: Memory, tools: dict, models: list[str], user_name: str = ""):
        """tools: name -> (declaration dict with name/description/parameters, callable)."""
        self.client = client
        self.memory = memory
        self.tools = tools
        self.models = list(models)
        self.user_name = user_name

    def _config(self) -> types.GenerateContentConfig:
        decls = [
            types.FunctionDeclaration(
                name=d["name"], description=d.get("description", ""),
                parameters_json_schema=d.get("parameters") or {"type": "object", "properties": {}},
            )
            for d, _ in self.tools.values()
        ]
        return types.GenerateContentConfig(
            system_instruction=system_prompt(self.memory.facts(), self.user_name),
            tools=[types.Tool(function_declarations=decls)] if decls else None,
        )

    def _history(self, text: str) -> list[types.Content]:
        turns = [(r, t) for r, t in self.memory.recent() if t.strip()]
        while turns and turns[0][0] != "user":  # Gemini wants the user to speak first
            turns.pop(0)
        contents = [
            types.Content(role="user" if r == "user" else "model", parts=[types.Part(text=t)])
            for r, t in turns
        ]
        contents.append(types.Content(role="user", parts=[types.Part(text=text)]))
        return contents

    async def _open_stream(self, contents, config):
        """Try each model in order; the one that works moves to the front.

        The SDK only sends the request when the stream is first read, so the
        first chunk is fetched here, where "not found"/"quota" can still fall back."""
        last, saw_quota = None, False
        for model in list(self.models):
            try:
                stream = await self.client.aio.models.generate_content_stream(
                    model=model, contents=contents, config=config)
                try:
                    first = await anext(stream)
                except StopAsyncIteration:
                    first = None
            except Exception as e:  # noqa: BLE001 - classify below
                code = _code(e)
                if code in (404, 429):
                    saw_quota = saw_quota or code == 429
                    last = e
                    continue
                raise
            if self.models[0] != model:
                self.models.remove(model)
                self.models.insert(0, model)
            return _prepend(first, stream)
        if saw_quota:
            raise QuotaExhausted()
        raise last or RuntimeError("No models configured")

    async def _run_tool(self, name: str, args: dict):
        entry = self.tools.get(name)
        if entry is None:
            return {"result": f"Unknown tool {name}"}
        fn = entry[1]
        try:
            if inspect.iscoroutinefunction(fn):
                out = await fn(**args)
            else:
                out = await asyncio.to_thread(fn, **args)
        except Exception as e:  # report to the model so it can apologise
            return {"result": f"Error: {e}"}
        return out if isinstance(out, dict) else {"result": str(out)}

    async def respond(self, text: str):
        contents = self._history(text)
        config = self._config()
        spoken = []
        try:
            for _ in range(MAX_ROUNDS):
                stream = await self._open_stream(contents, config)
                parts, calls = [], []
                async for chunk in stream:
                    for cand in (getattr(chunk, "candidates", None) or [])[:1]:
                        for part in (getattr(cand.content, "parts", None) or []) if cand.content else []:
                            parts.append(part)
                            if getattr(part, "function_call", None):
                                calls.append(part.function_call)
                            elif getattr(part, "text", None) and not getattr(part, "thought", None):
                                spoken.append(part.text)
                                yield {"type": "text", "text": part.text}
                if not calls:
                    break
                contents.append(types.Content(role="model", parts=[_as_part(p) for p in parts]))
                responses = []
                for call in calls:
                    yield {"type": "status", "text": _status(call.name)}
                    out = await self._run_tool(call.name, dict(call.args or {}))
                    for m in out.get("media", []):
                        yield {"type": "media", **m}
                    responses.append(types.Part.from_function_response(
                        name=call.name, response={"result": out.get("result", "")},
                        id=getattr(call, "id", None)))
                contents.append(types.Content(role="user", parts=responses))
        except QuotaExhausted:
            yield {"type": "error", "text": QUOTA_MSG}
            return
        except Exception as e:  # network down, bad key, etc.
            yield {"type": "error", "text": _friendly(e)}
            return
        if not "".join(spoken).strip():
            spoken = ["Done."]
            yield {"type": "text", "text": "Done."}
        self.memory.add_message("user", text)
        self.memory.add_message("assistant", "".join(spoken))


async def _prepend(first, stream):
    if first is not None:
        yield first
    async for chunk in stream:
        yield chunk


class QuotaExhausted(Exception):
    pass


_STATUS = {
    "web_search": "Searching the web…",
    "generate_image": "Painting that for you…",
    "make_story_video": "Making your video — this takes a minute or two…",
    "save_essay": "Saving the document…",
    "open_app": "Opening…",
    "open_website": "Opening…",
}


def _status(name: str) -> str:
    return _STATUS.get(name, "Working on it…")


def _friendly(e: Exception) -> str:
    code = _code(e)
    text = str(e)
    if code in (400, 401, 403) and ("API key" in text or "API_KEY" in text or "PERMISSION" in text):
        return "Google didn't accept the API key. Click the gear icon to paste it again, sir."
    if "connect" in text.lower() or "timeout" in text.lower() or isinstance(e, OSError):
        return "I can't reach Google right now. Is the Wi-Fi connected?"
    return f"Something went wrong: {text[:200]}"

