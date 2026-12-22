// Shared harness: opens the real jarvis.html in Chromium with Gemini scripted.
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { chromium } = require("playwright");

const PAGE = "file://" + path.join(__dirname, "..", "dist", "jarvis.html");
let browser;
const launch = async () => { browser = await chromium.launch(); };
const close = async () => { await browser.close(); };

const sse = (...chunks) => chunks.map((c) => `data: ${JSON.stringify(c)}\n\n`).join("");
const text = (t) => ({ candidates: [{ content: { role: "model", parts: [{ text: t }] } }] });
const call = (name, args) => ({ candidates: [{ content: { role: "model", parts: [{ functionCall: { name, args } }] } }] });

/** script: one entry per Gemini request: {status, type, body}, a function(req), or "abort" (network down). */
async function open({ key = "test-key", script = [], storage = {}, speech = "ok", persistent = false } = {}) {
  // persistent: a real on-disk profile like the user's Chrome. Throwaway (incognito-style)
  // contexts occasionally drop file:// localStorage on reload, which real profiles don't.
  const ctx = persistent
    ? await chromium.launchPersistentContext(fs.mkdtempSync(path.join(os.tmpdir(), "jarvis-profile-")), { acceptDownloads: true })
    : await browser.newContext({ acceptDownloads: true });
  const page = ctx.pages()[0] || await ctx.newPage();
  const requests = [];
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.route("**/generativelanguage.googleapis.com/**", async (route) => {
    const req = route.request();
    requests.push({ url: req.url(), body: req.postDataJSON() });
    let h = script.shift() || { status: 500, body: "no script left" };
    if (h === "abort") return route.abort("internetdisconnected");
    if (typeof h === "function") h = h(req);
    await route.fulfill({ status: h.status || 200, contentType: h.type || "text/event-stream", body: h.body });
  });
  await page.route("**/image.pollinations.ai/**", (r) => r.fulfill({ status: 404, body: "" }));
  await page.addInitScript(({ key, storage, speech }) => {
    if (key && !localStorage.getItem("jarvis.apiKey")) localStorage.setItem("jarvis.apiKey", key);
    for (const [k, v] of Object.entries(storage)) localStorage.setItem(k, v);
    window.__spoken = [];
    let talking = false;
    Object.defineProperty(window.speechSynthesis, "speaking", { get: () => talking });
    window.speechSynthesis.speak = (u) => {
      window.__spoken.push(u.text);
      talking = true;
      if (speech === "ok") setTimeout(() => { talking = false; u.onend && u.onend(); }, 5);
    };
    window.speechSynthesis.cancel = () => { talking = false; };
    window.__opened = [];
    window.open = (url) => { window.__opened.push(url); return {}; };
    window.JARVIS_TEST = { secondsPerScene: 0.4 };
  }, { key, storage, speech });
  await page.goto(PAGE);
  return { page, ctx, requests, errors };
}

async function ask(page, q) {
  await page.fill("#input", q);
  await page.press("#input", "Enter");
  await page.waitForFunction(() => document.body.dataset.busy === "false", null, { timeout: 15000 });
}
const jarvisText = (page) => page.$$eval(".msg.jarvis .text, .msg.error", (els) => els.map((e) => e.innerText.trim()));

module.exports = { launch, close, open, ask, jarvisText, sse, text, call };
