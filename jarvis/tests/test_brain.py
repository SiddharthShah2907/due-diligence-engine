from types import SimpleNamespace as NS

from jarvis.brain import Brain
from jarvis.memory import Memory


class ApiErr(Exception):
    def __init__(self, code):
        super().__init__(f"{code} error")
        self.code = code


def text_chunk(t):
    part = NS(text=t, function_call=None, thought=None)
    return NS(candidates=[NS(content=NS(parts=[part]))])


def call_chunk(name, args):
    part = NS(text=None, function_call=NS(name=name, args=args, id="c1"), thought=None)
    return NS(candidates=[NS(content=NS(parts=[part]))])


class FakeClient:
    """Mimics client.aio.models.generate_content_stream; scripts[model] is a list of
    rounds, each a list of chunks or an exception."""

    def __init__(self, scripts):
        self.scripts = scripts
        self.calls = []
        self.aio = NS(models=NS(generate_content_stream=self._gen))

    async def _gen(self, *, model, contents, config=None):
        self.calls.append((model, contents))
        rnd = self.scripts[model].pop(0)
        if isinstance(rnd, Exception):
            raise rnd

        async def it():
            for c in rnd:
                yield c
        return it()


async def collect(brain, text):
    return [e async for e in brain.respond(text)]


def make(tmp_path, scripts, tools=None, models=("m1", "m2")):
    mem = Memory(tmp_path / "m.db")
    client = FakeClient(scripts)
    return Brain(client, mem, tools or {}, list(models)), client, mem


async def test_plain_text_is_streamed_and_saved(tmp_path):
    brain, _, mem = make(tmp_path, {"m1": [[text_chunk("Good "), text_chunk("evening.")]]})
    events = await collect(brain, "hi")
    assert [e["text"] for e in events if e["type"] == "text"] == ["Good ", "evening."]
    assert mem.recent() == [("user", "hi"), ("assistant", "Good evening.")]


async def test_function_call_runs_tool_then_continues(tmp_path):
    seen = []

    def open_app(name):
        seen.append(name)
        return {"result": "Opened Spotify.", "media": [{"kind": "image", "path": "/x.png"}]}

    tools = {"open_app": ({"name": "open_app", "description": "d",
                           "parameters": {"type": "object", "properties": {"name": {"type": "string"}}}},
                          open_app)}
    brain, client, _ = make(tmp_path, {"m1": [[call_chunk("open_app", {"name": "Spotify"})],
                                              [text_chunk("Done, sir.")]]}, tools)
    events = await collect(brain, "open spotify")
    assert seen == ["Spotify"]
    assert {"type": "media", "kind": "image", "path": "/x.png"} in events
    assert events[-1] == {"type": "text", "text": "Done, sir."}
    assert len(client.calls) == 2


async def test_missing_model_falls_back_and_sticks(tmp_path):
    brain, client, _ = make(tmp_path, {"m1": [ApiErr(404)],
                                       "m2": [[text_chunk("a")], [text_chunk("b")]]})
    await collect(brain, "one")
    await collect(brain, "two")
    assert [c[0] for c in client.calls] == ["m1", "m2", "m2"]


async def test_all_models_out_of_quota_gives_plain_message(tmp_path):
    brain, _, _ = make(tmp_path, {"m1": [ApiErr(429)], "m2": [ApiErr(429)]})
    events = await collect(brain, "hi")
    assert events == [{"type": "error",
                       "text": "I've used up today's free allowance with Google. It resets tomorrow, sir."}]


async def test_tool_crash_is_reported_to_model_not_user_crash(tmp_path):
    def broken():
        raise RuntimeError("kaboom")

    tools = {"broken": ({"name": "broken", "description": "d"}, broken)}
    brain, client, _ = make(tmp_path, {"m1": [[call_chunk("broken", {})], [text_chunk("Sorry.")]]}, tools)
    events = await collect(brain, "x")
    assert events[-1]["text"] == "Sorry."
    assert "kaboom" in str(client.calls[1][1][-1])


async def test_history_is_sent(tmp_path):
    brain, client, mem = make(tmp_path, {"m1": [[text_chunk("ok")]]})
    mem.add_message("user", "earlier question")
    await collect(brain, "now")
    assert "earlier question" in str(client.calls[0][1])


class LazyErrClient(FakeClient):
    """Like the real SDK: the request (and its error) happens on first iteration."""

    async def _gen(self, *, model, contents, config=None):
        self.calls.append((model, contents))
        rnd = self.scripts[model].pop(0)

        async def it():
            if isinstance(rnd, Exception):
                raise rnd
            for c in rnd:
                yield c
        return it()


async def test_lazy_stream_errors_still_fall_back(tmp_path):
    mem = Memory(tmp_path / "m.db")
    client = LazyErrClient({"m1": [ApiErr(429)], "m2": [[text_chunk("hi")]]})
    brain = Brain(client, mem, {}, ["m1", "m2"])
    events = await collect(brain, "x")
    assert events == [{"type": "text", "text": "hi"}]


async def test_lazy_quota_on_all_models(tmp_path):
    mem = Memory(tmp_path / "m.db")
    client = LazyErrClient({"m1": [ApiErr(429)], "m2": [ApiErr(404)]})
    brain = Brain(client, mem, {}, ["m1", "m2"])
    events = await collect(brain, "x")
    assert events[0]["type"] == "error" and "allowance" in events[0]["text"]


async def test_history_starts_with_user_and_skips_empty(tmp_path):
    brain, client, mem = make(tmp_path, {"m1": [[text_chunk("ok")]]})
    mem.add_message("assistant", "dangling reply")
    mem.add_message("user", "q")
    mem.add_message("assistant", "")
    await collect(brain, "now")
    sent = client.calls[0][1]
    assert sent[0].role == "user" and sent[0].parts[0].text == "q"
    assert all(p.text for c in sent for p in c.parts)


async def test_reply_with_no_text_is_not_saved_empty(tmp_path):
    tools = {"open_app": ({"name": "open_app", "description": "d"}, lambda **k: "Opened.")}
    brain, _, mem = make(tmp_path, {"m1": [[call_chunk("open_app", {})], []]}, tools)
    await collect(brain, "open spotify")
    assert mem.recent() == [("user", "open spotify"), ("assistant", "Done.")]
