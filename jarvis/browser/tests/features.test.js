// New features: homework photos, stop button, "Hey Jarvis" hands-free mode.
const { test, before, after } = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");
const fs = require("node:fs");
const os = require("node:os");
const { open, ask, jarvisText, sse, text, launch, close } = require("./helpers");

before(launch);
after(close);

const PNG = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==", "base64");

test("a homework photo is sent to Gemini with the question, then forgotten from history", async () => {
  const file = path.join(fs.mkdtempSync(path.join(os.tmpdir(), "hw-")), "worksheet.png");
  fs.writeFileSync(file, PNG);
  const { page, ctx, requests } = await open({ script: [{ body: sse(text("Question 1 is 12.")) }, { body: sse(text("Sure.")) }] });
  await page.setInputFiles("#fileInput", file);
  await page.waitForSelector(".chip");
  await ask(page, "check my answers");
  const parts = requests[0].body.contents.at(-1).parts;
  assert.equal(parts[0].text, "check my answers");
  assert.match(parts[1].inlineData.mimeType, /^image\//);
  assert.ok(parts[1].inlineData.data.length > 20);
  assert.ok(await page.$(".msg.user img"), "the photo shows in the chat");
  assert.equal(await page.$(".chip"), null, "attachment cleared after sending");
  await ask(page, "thanks");
  const hist = requests[1].body.contents;
  assert.ok(hist.every((c) => c.parts.every((p) => !p.inlineData)), "old photos aren't re-sent");
  assert.match(JSON.stringify(hist), /worksheet\.png/);
  await ctx.close();
});

test("a PDF can be attached", async () => {
  const file = path.join(fs.mkdtempSync(path.join(os.tmpdir(), "hw-")), "sheet.pdf");
  fs.writeFileSync(file, "%PDF-1.4\n%fake\n");
  const { page, ctx, requests } = await open({ script: [{ body: sse(text("Got it.")) }] });
  await page.setInputFiles("#fileInput", file);
  await page.waitForSelector(".chip");
  await ask(page, "summarise");
  assert.equal(requests[0].body.contents.at(-1).parts[1].inlineData.mimeType, "application/pdf");
  await ctx.close();
});

test("a photo alone can be sent without typing", async () => {
  const file = path.join(fs.mkdtempSync(path.join(os.tmpdir(), "hw-")), "q.png");
  fs.writeFileSync(file, PNG);
  const { page, ctx, requests } = await open({ script: [{ body: sse(text("That's a 1-pixel image, sir.")) }] });
  await page.setInputFiles("#fileInput", file);
  await page.waitForSelector(".chip");
  await page.click("#sendBtn");
  await page.waitForFunction(() => document.body.dataset.busy === "false" && document.querySelector(".msg.jarvis"));
  assert.ok(requests[0].body.contents.at(-1).parts.some((p) => p.inlineData));
  await ctx.close();
});

test("the stop button cuts off a long answer", async () => {
  // Gemini that streams forever.
  const { page, ctx } = await open({ script: [] });
  await page.unroute("**/generativelanguage.googleapis.com/**");
  await page.route("**/generativelanguage.googleapis.com/**", () => { /* never answers */ });
  await page.fill("#input", "write a very long story");
  await page.press("#input", "Enter");
  await page.waitForFunction(() => document.body.dataset.busy === "true");
  await page.click("#sendBtn"); // now the stop button
  await page.waitForFunction(() => document.body.dataset.busy === "false", null, { timeout: 5000 });
  assert.match((await jarvisText(page)).join(" "), /Stopped/);
  await ctx.close();
});

test('hands-free: "Jarvis, ..." runs a command; other chatter is ignored', async () => {
  const { page, ctx, requests } = await open({ script: [{ body: sse(text("It's sunny.")) }] });
  await page.evaluate(() => {
    // Fake microphone: tests push phrases in.
    window.__recs = [];
    window.SpeechRecognition = class {
      constructor() { window.__recs.push(this); }
      start() { this.running = true; }
      stop() { this.running = false; this.onend && this.onend(); }
      abort() { this.stop(); }
    };
    window.__hear = (t) => {
      const r = window.__recs.at(-1);
      const res = [{ transcript: t }]; res.isFinal = true;
      r.onresult({ resultIndex: 0, results: [res] });
    };
  });
  await page.click("#handsFree");
  assert.equal(await page.getAttribute("#handsFree", "aria-pressed"), "true");
  await page.evaluate(() => window.__hear("I think we should go to the park"));
  await page.waitForTimeout(200);
  assert.equal(requests.length, 0, "ignores speech without the wake word");
  await page.evaluate(() => window.__hear("Jarvis what's the weather like"));
  await page.waitForFunction(() => document.querySelector(".msg.jarvis"));
  await page.waitForFunction(() => document.body.dataset.busy === "false");
  assert.equal(requests[0].body.contents.at(-1).parts[0].text, "what's the weather like");
  await page.click("#handsFree");
  assert.equal(await page.getAttribute("#handsFree", "aria-pressed"), "false");
  await ctx.close();
});
