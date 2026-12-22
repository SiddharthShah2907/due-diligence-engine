// Real-world edge cases: Google's actual stream format, signatures, failures, safety.
const { test, before, after } = require("node:test");
const assert = require("node:assert/strict");
const { open, ask, jarvisText, sse, text, call, launch, close } = require("./helpers");

before(launch);
after(close);

test("returns thought signatures and call ids exactly as Gemini sent them", async () => {
  const fc = { candidates: [{ content: { role: "model", parts: [
    { functionCall: { name: "remember", args: { fact: "Likes chess" }, id: "call-1" }, thoughtSignature: "SIG_A" },
    { functionCall: { name: "remember", args: { fact: "Plays piano" }, id: "call-2" } },
  ] } }] };
  const { page, ctx, requests } = await open({ script: [{ body: sse(fc) }, { body: sse(text("Noted both.")) }] });
  await ask(page, "I like chess and play piano");
  const c = requests[1].body.contents;
  const model = c.at(-2), user = c.at(-1);
  assert.equal(model.role, "model");
  assert.equal(model.parts[0].thoughtSignature, "SIG_A");
  assert.deepEqual(user.parts.map((p) => [p.functionResponse.name, p.functionResponse.id]),
    [["remember", "call-1"], ["remember", "call-2"]]);
  await ctx.close();
});

test("declares tools in Google's documented format (parameters with upper-case types)", async () => {
  const { page, ctx, requests } = await open({ script: [{ body: sse(text("Hi.")) }] });
  await ask(page, "hi");
  const decls = requests[0].body.tools[0].functionDeclarations;
  const video = decls.find((d) => d.name === "make_story_video");
  assert.equal(video.parameters.type, "OBJECT");
  assert.equal(video.parameters.properties.scenes.type, "ARRAY");
  assert.equal(video.parameters.properties.scenes.items.properties.caption.type, "STRING");
  assert.ok(!("parametersJsonSchema" in video));
  await ctx.close();
});

test("handles Google's real stream format (CRLF line endings)", async () => {
  const body = sse(text("One. "), text("Two.")).replace(/\n/g, "\r\n");
  const { page, ctx } = await open({ script: [{ body }] });
  await ask(page, "count");
  assert.deepEqual(await jarvisText(page), ["One. Two."]);
  await ctx.close();
});

test("no Wi-Fi gives a clear message", async () => {
  const { page, ctx } = await open({ script: ["abort"] });
  await ask(page, "hi");
  assert.match((await jarvisText(page)).join(" "), /can't reach Google/);
  await ctx.close();
});

test("a blocked or empty answer is explained, not reported as 'Done'", async () => {
  const blocked = { candidates: [{ finishReason: "SAFETY", content: { parts: [] } }] };
  const { page, ctx } = await open({ script: [{ body: sse(blocked) }] });
  await ask(page, "something");
  const t = (await jarvisText(page)).join(" ");
  assert.doesNotMatch(t, /^Done\.$/);
  assert.match(t, /can't help with that|didn't get an answer/i);
  await ctx.close();
});

test("model that can't use tools is skipped like a missing one", async () => {
  const unsupported = { status: 400, type: "application/json",
    body: '{"error":{"code":400,"message":"Function calling is not enabled for models/x","status":"INVALID_ARGUMENT"}}' };
  const { page, ctx } = await open({ script: [unsupported, { body: sse(text("Fine.")) }] });
  await ask(page, "hi");
  assert.deepEqual(await jarvisText(page), ["Fine."]);
  await ctx.close();
});

test("text from the AI can't inject HTML into the page", async () => {
  const { page, ctx } = await open({ script: [{ body: sse(text('<img src=x onerror="window.__pwned=1"> [x](javascript:alert(1))')) }] });
  await ask(page, "hi");
  assert.equal(await page.evaluate(() => window.__pwned), undefined);
  assert.equal(await page.$$eval(".msg.jarvis img, .msg.jarvis a[href^='javascript']", (e) => e.length), 0);
  await ctx.close();
});

test("the circle doesn't get stuck on 'Speaking' if the voice never finishes", async () => {
  const { page, ctx } = await open({ script: [{ body: sse(text("Hello there.")) }], speech: "never-ends" });
  await ask(page, "hi");
  await page.keyboard.press("Escape");
  assert.equal(await page.evaluate(() => document.body.className), "idle");
  await ctx.close();
});

test("web search falls back across models and shows its sources", async () => {
  const grounded = { candidates: [{ content: { parts: [{ text: "Arsenal won 2-1." }] },
    groundingMetadata: { groundingChunks: [{ web: { uri: "https://www.bbc.co.uk/sport", title: "BBC Sport" } }] } }] };
  const { page, ctx, requests } = await open({ script: [
    { body: sse(call("web_search", { query: "arsenal score" })) },
    { status: 404, type: "application/json", body: '{"error":{"code":404}}' },
    { type: "application/json", body: JSON.stringify(grounded) },
    { body: sse(text("They won 2-1, sir.")) },
  ] });
  await ask(page, "how did arsenal do?");
  assert.ok(requests[2].body.tools[0].googleSearch);
  assert.ok(await page.$(".msg.jarvis a[href='https://www.bbc.co.uk/sport']"));
  await ctx.close();
});
