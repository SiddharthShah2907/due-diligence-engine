// Drives the real jarvis.html in Chromium; Gemini is replaced by scripted replies.
const { test, before, after } = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");
const { chromium } = require("playwright");

const PAGE = "file://" + path.join(__dirname, "..", "dist", "jarvis.html");
let browser;
before(async () => { browser = await chromium.launch(); });
after(async () => { await browser.close(); });

const sse = (...chunks) => chunks.map((c) => `data: ${JSON.stringify(c)}\n\n`).join("");
const text = (t) => ({ candidates: [{ content: { role: "model", parts: [{ text: t }] } }] });
const call = (name, args) => ({ candidates: [{ content: { role: "model", parts: [{ functionCall: { name, args } }] } }] });

// script: array of handlers, consumed one per Gemini request: {status, body} or fn(req)->{status, body}
async function open({ key = "test-key", script = [], storage = {} } = {}) {
  const ctx = await browser.newContext({ acceptDownloads: true });
  const page = await ctx.newPage();
  const requests = [];
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.route("**/generativelanguage.googleapis.com/**", async (route) => {
    const req = route.request();
    requests.push({ url: req.url(), body: req.postDataJSON() });
    let h = script.shift() || { status: 500, body: "no script left" };
    if (typeof h === "function") h = h(req);
    await route.fulfill({ status: h.status || 200, contentType: h.type || "text/event-stream", body: h.body });
  });
  await page.route("**/image.pollinations.ai/**", (r) => r.fulfill({ status: 404, body: "" }));
  await page.addInitScript(({ key, storage }) => {
    if (key) localStorage.setItem("jarvis.apiKey", key);
    for (const [k, v] of Object.entries(storage)) localStorage.setItem(k, v);
    window.__spoken = [];
    window.speechSynthesis.speak = (u) => { window.__spoken.push(u.text); setTimeout(() => u.onend && u.onend(), 5); };
    window.__opened = [];
    window.open = (url) => { window.__opened.push(url); return {}; };
    window.JARVIS_TEST = { secondsPerScene: 0.4 };
  }, { key, storage });
  await page.goto(PAGE);
  return { page, ctx, requests, errors };
}

async function ask(page, q) {
  await page.fill("#input", q);
  await page.press("#input", "Enter");
  await page.waitForFunction(() => document.body.dataset.busy === "false", null, { timeout: 15000 });
}
const jarvisText = (page) => page.$$eval(".msg.jarvis, .msg.error", (els) => els.map((e) => e.innerText.trim()));

test("asks for a key when none is stored, then remembers it", async () => {
  const { page, ctx } = await open({ key: null });
  await page.waitForSelector("#setup:not(.hidden)");
  await page.fill("#keyInput", "  abc123 ");
  await page.click("#saveKey");
  assert.equal(await page.evaluate(() => localStorage.getItem("jarvis.apiKey")), "abc123");
  assert.ok(await page.$("#setup.hidden"));
  await ctx.close();
});

test("streams a reply, shows it and speaks it sentence by sentence", async () => {
  const { page, ctx, requests, errors } = await open({
    script: [{ body: sse(text("Good evening, sir. The sky "), text("is blue because of scattering.")) }],
  });
  await ask(page, "Why is the sky blue?");
  assert.deepEqual(await jarvisText(page), ["Good evening, sir. The sky is blue because of scattering."]);
  assert.deepEqual(await page.evaluate(() => window.__spoken), ["Good evening, sir.", "The sky is blue because of scattering."]);
  const body = requests[0].body;
  assert.match(JSON.stringify(body.system_instruction), /JARVIS/);
  assert.equal(body.contents.at(-1).parts[0].text, "Why is the sky blue?");
  assert.ok(requests[0].url.includes(":streamGenerateContent"));
  assert.deepEqual(errors, []);
  await ctx.close();
});

test("runs a tool, sends its result back, then shows the answer", async () => {
  const { page, ctx, requests } = await open({
    script: [{ body: sse(call("open_website", { target: "bbc.co.uk" })) }, { body: sse(text("Opened the BBC.")) }],
  });
  await ask(page, "open the bbc");
  assert.deepEqual(await page.evaluate(() => window.__opened), ["https://bbc.co.uk"]);
  const second = requests[1].body.contents;
  assert.equal(second.at(-2).parts[0].functionCall.name, "open_website");
  assert.equal(second.at(-1).parts[0].functionResponse.name, "open_website");
  assert.ok((await jarvisText(page)).includes("Opened the BBC."));
  await ctx.close();
});

test("falls back to the next model when one is missing", async () => {
  const { page, ctx, requests } = await open({
    script: [{ status: 404, type: "application/json", body: '{"error":{"code":404}}' }, { body: sse(text("Hello.")) }],
  });
  await ask(page, "hi");
  assert.notEqual(requests[0].url.split("models/")[1].split(":")[0], requests[1].url.split("models/")[1].split(":")[0]);
  assert.deepEqual(await jarvisText(page), ["Hello."]);
  await ctx.close();
});

test("says plainly when the free allowance is used up", async () => {
  const quota = { status: 429, type: "application/json", body: '{"error":{"code":429,"status":"RESOURCE_EXHAUSTED"}}' };
  const { page, ctx } = await open({ script: Array(10).fill(quota) });
  await ask(page, "hi");
  assert.match((await jarvisText(page)).join(" "), /free allowance/);
  await ctx.close();
});

test("bad key gives a clear message", async () => {
  const bad = { status: 400, type: "application/json", body: '{"error":{"code":400,"message":"API key not valid.","status":"INVALID_ARGUMENT"}}' };
  const { page, ctx } = await open({ script: Array(10).fill(bad) });
  await ask(page, "hi");
  assert.match((await jarvisText(page)).join(" "), /didn't accept the API key/);
  await ctx.close();
});

test("remembers facts and past conversation after a reload", async () => {
  const { page, ctx, requests } = await open({
    script: [{ body: sse(call("remember", { fact: "Studies A-level chemistry" })) }, { body: sse(text("Noted.")) },
             { body: sse(text("Chemistry, sir.")) }],
  });
  await ask(page, "remember I study chemistry");
  await page.reload();
  await ask(page, "what do I study?");
  const last = requests.at(-1).body;
  assert.match(JSON.stringify(last.system_instruction), /Studies A-level chemistry/);
  assert.ok(last.contents.some((c) => c.role === "user" && c.parts[0].text === "remember I study chemistry"));
  assert.equal(last.contents[0].role, "user");
  await ctx.close();
});

test("saves an essay as a Word document download", async () => {
  const { page, ctx } = await open({
    script: [{ body: sse(call("save_essay", { title: "Causes of WW1", text: "Intro.\n\n## Alliances\nText." })) },
             { body: sse(text("Saved your essay.")) }],
  });
  const dl = page.waitForEvent("download");
  await ask(page, "write an essay");
  const d = await dl;
  assert.equal(d.suggestedFilename(), "Causes of WW1.doc");
  assert.ok(await page.$(".msg.jarvis a[download]"));
  await ctx.close();
});

test("shows a Gemini picture inline", async () => {
  const png = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==";
  const { page, ctx } = await open({
    script: [{ body: sse(call("generate_image", { prompt: "a fox" })) },
             { type: "application/json", body: JSON.stringify({ candidates: [{ content: { parts: [{ inlineData: { mimeType: "image/png", data: png } }] } }] }) },
             { body: sse(text("Here it is.")) }],
  });
  await ask(page, "draw a fox");
  const src = await page.$eval(".msg.jarvis img", (i) => i.src);
  assert.ok(src.startsWith("data:image/png;base64,"));
  await ctx.close();
});

test("makes a slideshow video", async () => {
  const png = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==";
  const img = { type: "application/json", body: JSON.stringify({ candidates: [{ content: { parts: [{ inlineData: { mimeType: "image/png", data: png } }] } }] }) };
  const { page, ctx, errors } = await open({
    script: [{ body: sse(call("make_story_video", { title: "Water cycle", scenes: [
                 { picture: "clouds", caption: "Water evaporates." }, { picture: "rain", caption: "Then it rains." }] })) },
             img, img, { body: sse(text("Your video is ready.")) }],
  });
  await ask(page, "make a video");
  const src = await page.$eval(".msg.jarvis video", (v) => v.src);
  assert.ok(src.startsWith("blob:"));
  assert.ok(await page.$(".msg.jarvis a[download$='.webm']"));
  assert.deepEqual(errors, []);
  await ctx.close();
});
