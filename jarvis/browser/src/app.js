"use strict";
/* JARVIS, browser edition: everything runs in this page. Gemini is called
   directly with the user's free key; memory lives in localStorage. */

const API = "https://generativelanguage.googleapis.com/v1beta";
// Tried in order; a retired or rate-limited model is skipped automatically.
const MODELS = ["gemini-3.8-flash", "gemini-3.6-flash", "gemini-3.5-flash-lite", "gemini-2.5-flash", "gemini-flash-latest"];
const IMAGE_MODELS = ["gemini-3.1-flash-image-preview", "gemini-3.1-flash-lite-image", "gemini-2.5-flash-image"];
const QUOTA_MSG = "I've used up today's free allowance with Google. It resets tomorrow, sir.";
const HISTORY_LIMIT = 30;
const MAX_ROUNDS = 6;

const $ = (id) => document.getElementById(id);
const log = $("log");
const input = $("input");

// ===================== storage =====================
const store = {
  get key() { return localStorage.getItem("jarvis.apiKey") || ""; },
  set key(v) { localStorage.setItem("jarvis.apiKey", v); },
  get messages() { try { return JSON.parse(localStorage.getItem("jarvis.messages")) || []; } catch { return []; } },
  set messages(v) { localStorage.setItem("jarvis.messages", JSON.stringify(v.slice(-200))); },
  get facts() { try { return JSON.parse(localStorage.getItem("jarvis.facts")) || []; } catch { return []; } },
  set facts(v) { localStorage.setItem("jarvis.facts", JSON.stringify(v)); },
  get voice() { return localStorage.getItem("jarvis.voice") || ""; },
  set voice(v) { localStorage.setItem("jarvis.voice", v); },
  get models() { try { return JSON.parse(localStorage.getItem("jarvis.models")) || MODELS.slice(); } catch { return MODELS.slice(); } },
  set models(v) { localStorage.setItem("jarvis.models", JSON.stringify(v)); },
};

function addMessage(role, text) {
  const m = store.messages;
  m.push({ role, text });
  store.messages = m;
}

// ===================== personality =====================
function systemPrompt() {
  const facts = store.facts.map((f) => `- ${f}`).join("\n") || "- (nothing yet)";
  const now = new Date().toLocaleString("en-GB", { dateStyle: "full", timeStyle: "short" });
  return `You are JARVIS, a personal AI assistant running in the user's Chrome browser on their Microsoft Surface laptop.
Personality: calm, quick-witted, impeccably polite British butler with dry humour. Address the user as "sir" now and then (not every sentence).
Your replies are read aloud, so:
- Keep spoken answers short and natural: usually 1-4 sentences. Start with the answer.
- No tables. Use markdown lists only when the user really needs steps.
- For longer explanations (schoolwork), go step by step, but keep each step brief.

Schoolwork: explain clearly, check the user's working, and teach rather than only give answers when they're learning.
Essays and long writing: write the full piece, then call save_essay to save it as a Word document; aloud, just say what you wrote. Don't read the whole essay out.
Pictures: call generate_image with a rich, detailed description.
Videos: call make_story_video with 3-6 scenes, each a detailed picture description and a short caption (one sentence). It makes a silent slideshow video with captions, zooms and fades; real AI video footage isn't available for free, so say so if the user expects more.
Websites: call open_website. Apps: call open_app (only some apps can be opened from a browser).
For current events, weather, sports scores, prices or anything after your training, call web_search.
Memory: when the user tells you something lasting about themselves (name, school subjects, likes, plans), call remember. When they ask you to forget something, call forget.
Never claim to have done something you didn't do with a tool.

Current date and time: ${now}.
Things you remember about the user:
${facts}`;
}

// ===================== Gemini =====================
class ApiError extends Error {
  constructor(status, body) {
    super(`${status} ${body}`);
    this.status = status;
    this.body = body;
  }
}

let turnAbort = null; // AbortController for the turn in progress (the Stop button)

async function post(model, method, body, query = "") {
  const res = await fetch(`${API}/models/${model}:${method}${query}`, {
    method: "POST",
    signal: turnAbort?.signal,
    headers: { "content-type": "application/json", "x-goog-api-key": store.key },
    body: JSON.stringify(body),
  });
  if (!res.ok) throw new ApiError(res.status, await res.text().catch(() => ""));
  return res;
}

async function* readSSE(res) {
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buf = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (value) buf += decoder.decode(value, { stream: true });
    let i;
    while ((i = buf.indexOf("\n")) >= 0) {
      const line = buf.slice(0, i).trim();
      buf = buf.slice(i + 1);
      if (line.startsWith("data:")) {
        const data = line.slice(5).trim();
        if (data && data !== "[DONE]") yield JSON.parse(data);
      }
    }
    if (done) break;
  }
  const rest = buf.trim();
  if (rest.startsWith("data:")) yield JSON.parse(rest.slice(5).trim());
}

const isQuota = (e) => e instanceof ApiError && (e.status === 429 || /RESOURCE_EXHAUSTED/.test(e.body));
const isMissing = (e) => e instanceof ApiError && (e.status === 404 || /NOT_FOUND/.test(e.body)
  || (e.status === 400 && !/API key/i.test(e.body) && /not (enabled|supported|available)|is not found/i.test(e.body)));

/** Run fn(model) on each model in turn until one answers; the winner goes first next time. */
async function withModels(fn) {
  const models = store.models;
  let sawQuota = false, last = null;
  for (const model of models) {
    try {
      const out = await fn(model);
      if (models[0] !== model) store.models = [model, ...models.filter((m) => m !== model)];
      return out;
    } catch (e) {
      if (isQuota(e) || isMissing(e)) { sawQuota ||= isQuota(e); last = e; continue; }
      throw e;
    }
  }
  if (sawQuota) throw new Error(QUOTA_MSG);
  throw last || new Error("No models available");
}

/** Open a stream on the first model that answers. */
async function openStream(body) {
  return withModels(async (model) => readSSE(await post(model, "streamGenerateContent", body, "?alt=sse")));
}

function friendly(e) {
  if (e.message === QUOTA_MSG) return QUOTA_MSG;
  if (e instanceof ApiError) {
    if (/API key|API_KEY|PERMISSION_DENIED/.test(e.body) || e.status === 401 || e.status === 403)
      return "Google didn't accept the API key. Click the gear icon to paste it again, sir.";
    return `Google returned an error (${e.status}). Try again in a moment.`;
  }
  if (e instanceof TypeError) return "I can't reach Google right now. Is the Wi-Fi connected?";
  return `Something went wrong: ${String(e.message || e).slice(0, 200)}`;
}

function history() {
  let turns = store.messages.slice(-HISTORY_LIMIT).filter((m) => m.text && m.text.trim());
  while (turns.length && turns[0].role !== "user") turns.shift(); // Gemini wants the user first
  return turns.map((m) => ({ role: m.role === "user" ? "user" : "model", parts: [{ text: m.text }] }));
}

/** JSON-schema-ish → Gemini's documented Schema (upper-case types), which every model accepts. */
function toGoogleSchema(x) {
  if (Array.isArray(x)) return x.map(toGoogleSchema);
  if (!x || typeof x !== "object") return x;
  const out = {};
  for (const [k, v] of Object.entries(x)) out[k] = k === "type" ? String(v).toUpperCase() : toGoogleSchema(v);
  return out;
}

/** One user turn: stream text, run tools, loop until the model is done. */
async function respond(userText, ui, files = []) {
  const userParts = [{ text: userText }, ...files.map((f) => ({ inlineData: { mimeType: f.mimeType, data: f.data } }))];
  const contents = [...history(), { role: "user", parts: userParts }];
  const tools = [{ functionDeclarations: TOOLS.map(({ name, description, parameters }) => ({ name, description, parameters: toGoogleSchema(parameters) })) }];
  let spoken = "", usedTools = false, blocked = false;
  for (let round = 0; round < MAX_ROUNDS; round++) {
    const stream = await openStream({ contents, tools, system_instruction: { parts: [{ text: systemPrompt() }] } });
    const parts = [], calls = [];
    for await (const chunk of stream) {
      const cand = chunk.candidates?.[0];
      if (chunk.promptFeedback?.blockReason || /SAFETY|BLOCK|PROHIBITED|RECITATION/.test(cand?.finishReason || "")) blocked = true;
      const cParts = cand?.content?.parts || [];
      for (const p of cParts) {
        parts.push(p);
        if (p.functionCall) calls.push(p.functionCall);
        else if (p.text && !p.thought) { spoken += p.text; ui.text(p.text); }
      }
    }
    if (!calls.length) break;
    usedTools = true;
    contents.push({ role: "model", parts });
    const responses = [];
    for (const c of calls) {
      ui.status(STATUS[c.name] || "Working on it…");
      let result;
      try {
        const tool = TOOLS.find((t) => t.name === c.name);
        result = tool ? await tool.run(c.args || {}, ui) : `Unknown tool ${c.name}`;
      } catch (e) {
        result = `Error: ${e.message || e}`;
      }
      responses.push({ functionResponse: { name: c.name, response: { result: String(result) }, ...(c.id ? { id: c.id } : {}) } });
    }
    contents.push({ role: "user", parts: responses });
  }
  if (!spoken.trim()) {
    spoken = blocked ? "I'm afraid I can't help with that one, sir."
      : usedTools ? "Done." : "I didn't get an answer from Google that time. Could you ask again?";
    ui.text(spoken);
  }
  // Photos aren't kept in memory (too big); just note what was attached.
  addMessage("user", files.length ? `${userText}\n[Attached: ${files.map((f) => f.name).join(", ")}]` : userText);
  addMessage("assistant", spoken);
}

// ===================== tools =====================
const STATUS = {
  web_search: "Searching the web…",
  generate_image: "Painting that for you…",
  make_story_video: "Making your video. Keep this tab open, it takes a minute…",
  save_essay: "Saving the document…",
  open_app: "Opening…",
  open_website: "Opening…",
};

const S = { type: "string" };
const obj = (properties, required) => ({ type: "object", properties, required });

const APP_LINKS = {
  spotify: "spotify:", settings: "ms-settings:", calculator: "calculator:", calc: "calculator:",
  word: "ms-word:", "microsoft word": "ms-word:", excel: "ms-excel:", powerpoint: "ms-powerpoint:",
  onenote: "onenote:", teams: "msteams:", "microsoft teams": "msteams:", outlook: "outlookmail:", mail: "outlookmail:",
  calendar: "outlookcal:", clock: "ms-clock:", alarms: "ms-clock:", photos: "ms-photos:", camera: "microsoft.windows.camera:",
  store: "ms-windows-store:", "microsoft store": "ms-windows-store:", whatsapp: "whatsapp:", xbox: "xbox:",
  edge: "microsoft-edge:", "file explorer": "file:///C:/", minecraft: "minecraft:", steam: "steam://open/main",
  discord: "discord://", zoom: "zoommtg://", "snipping tool": "ms-screenclip:",
};

function websiteUrl(target) {
  const t = target.trim();
  if (/^(https?:\/\/)?[\w-]+(\.[\w-]+)+(\/\S*)?$/i.test(t)) return /^https?:/i.test(t) ? t : `https://${t}`;
  if (/^youtube\s+/i.test(t)) return "https://www.youtube.com/results?search_query=" + encodeURIComponent(t.replace(/^youtube\s+/i, "")).replace(/%20/g, "+");
  return "https://www.google.com/search?q=" + encodeURIComponent(t).replace(/%20/g, "+");
}

function safeName(title) {
  return (title.replace(/[<>:"/\\|?*\x00-\x1f]/g, " ").replace(/\s+/g, " ").trim().slice(0, 80)) || "Untitled";
}

function downloadBlob(blob, filename) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  return url;
}

function essayDoc(title, text) {
  const esc = (s) => s.replace(/[&<>]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" }[c]));
  const body = text.trim().split(/\n/).map((line) => {
    const l = line.trim();
    if (!l) return "";
    const h = l.match(/^(#{1,3})\s+(.*)/);
    if (h) return `<h${h[1].length + 1}>${esc(h[2])}</h${h[1].length + 1}>`;
    return `<p>${esc(l).replace(/\*\*([^*]+)\*\*/g, "<b>$1</b>")}</p>`;
  }).join("\n");
  return `<html xmlns:o="urn:schemas-microsoft-com:office:office" xmlns:w="urn:schemas-microsoft-com:office:word"><head><meta charset="utf-8"><title>${esc(title)}</title>
<style>body{font-family:Calibri,sans-serif;font-size:12pt;line-height:1.5} h1{font-size:20pt} h2{font-size:15pt} h3{font-size:13pt}</style></head>
<body><h1>${esc(title)}</h1>\n${body}</body></html>`;
}

let imageModelsOffUntil = 0;
async function makeImage(prompt) {
  if (Date.now() > imageModelsOffUntil) {
    for (const model of IMAGE_MODELS) {
      try {
        const res = await post(model, "generateContent", {
          contents: [{ role: "user", parts: [{ text: prompt }] }],
          generationConfig: { responseModalities: ["IMAGE"] },
        });
        const data = await res.json();
        for (const p of data.candidates?.[0]?.content?.parts || []) {
          const inline = p.inlineData || p.inline_data;
          if (inline?.data) return `data:${inline.mimeType || inline.mime_type || "image/png"};base64,${inline.data}`;
        }
      } catch { /* try the next model */ }
    }
    imageModelsOffUntil = Date.now() + 3600_000; // the free tier may not include pictures; skip for an hour
  }
  // Free, no-key backup service.
  const url = `https://image.pollinations.ai/prompt/${encodeURIComponent(prompt)}?width=1280&height=720&nologo=true`;
  const res = await fetch(url);
  if (!res.ok) throw new Error("I couldn't make that picture right now.");
  const blob = await res.blob();
  return await new Promise((ok) => { const r = new FileReader(); r.onload = () => ok(r.result); r.readAsDataURL(blob); });
}

function loadImage(src) {
  return new Promise((ok, fail) => {
    const img = new Image();
    img.onload = () => ok(img);
    img.onerror = () => fail(new Error("A picture failed to load"));
    img.src = src;
  });
}

/** Draw scenes onto a canvas with slow zooms, fades and captions; record to WebM. */
async function renderSlideshow(images, captions) {
  const W = 1280, H = 720, FPS = 30;
  const per = (window.JARVIS_TEST?.secondsPerScene) || 0;
  const durations = captions.map((c) => per || Math.max(4, c.split(/\s+/).length * 0.45));
  const fade = per ? per / 4 : 0.8;
  const canvas = document.createElement("canvas");
  canvas.width = W; canvas.height = H;
  const g = canvas.getContext("2d");
  const stream = canvas.captureStream(FPS);
  const type = ["video/webm;codecs=vp9", "video/webm;codecs=vp8", "video/webm"].find((t) => MediaRecorder.isTypeSupported(t));
  const rec = new MediaRecorder(stream, { mimeType: type, videoBitsPerSecond: 5_000_000 });
  const chunks = [];
  rec.ondataavailable = (e) => e.data.size && chunks.push(e.data);
  const stopped = new Promise((ok) => (rec.onstop = ok));

  const drawScene = (i, t, alpha) => {
    const img = images[i], d = durations[i];
    const zoom = i % 2 === 0 ? 1 + 0.12 * (t / d) : 1.12 - 0.12 * (t / d);
    const scale = Math.max(W / img.width, H / img.height) * zoom;
    const w = img.width * scale, h = img.height * scale;
    g.globalAlpha = alpha;
    g.drawImage(img, (W - w) / 2, (H - h) / 2, w, h);
    if (captions[i]) {
      g.font = "600 38px 'Segoe UI', system-ui, sans-serif";
      g.textAlign = "center";
      const lines = wrap(g, captions[i], W - 160);
      const top = H - 40 - lines.length * 48;
      g.fillStyle = `rgba(0,0,0,${0.55 * alpha})`;
      g.fillRect(0, top - 20, W, lines.length * 48 + 40);
      g.fillStyle = "#fff";
      lines.forEach((ln, k) => g.fillText(ln, W / 2, top + 30 + k * 48));
    }
    g.globalAlpha = 1;
  };

  const starts = []; let acc = 0;
  for (const d of durations) { starts.push(acc); acc += d; }
  const total = acc;
  rec.start(250);
  const t0 = performance.now();
  await new Promise((done) => {
    const frame = () => {
      const t = (performance.now() - t0) / 1000;
      if (t >= total) return done();
      let i = starts.findLastIndex((s) => s <= t);
      g.fillStyle = "#000"; g.fillRect(0, 0, W, H);
      drawScene(i, t - starts[i], 1);
      const next = i + 1;
      if (next < images.length && starts[next] - t < fade) drawScene(next, 0, 1 - (starts[next] - t) / fade);
      setTimeout(frame, 1000 / FPS);
    };
    frame();
  });
  rec.stop();
  await stopped;
  return new Blob(chunks, { type: "video/webm" });
}

function wrap(g, text, max) {
  const words = text.split(/\s+/), lines = [];
  let line = "";
  for (const w of words) {
    const test = line ? `${line} ${w}` : w;
    if (g.measureText(test).width > max && line) { lines.push(line); line = w; } else line = test;
  }
  if (line) lines.push(line);
  return lines.slice(0, 3);
}

const TOOLS = [
  {
    name: "open_website",
    description: "Open a website (domain or URL) or search for something in a new tab. Prefix with 'youtube ' to search YouTube.",
    parameters: obj({ target: S }, ["target"]),
    run({ target }, ui) {
      const url = websiteUrl(String(target || ""));
      const w = window.open(url, "_blank", "noopener");
      if (!w) ui.action(`Open ${url}`, url);
      return w ? `Opened ${url}` : `Chrome blocked the pop-up, so I put a button in the chat for ${url}.`;
    },
  },
  {
    name: "open_app",
    description: "Open an app on this computer. From a browser this only works for some apps, e.g. Spotify, Word, Excel, PowerPoint, Teams, Settings, Calculator, WhatsApp.",
    parameters: obj({ name: S }, ["name"]),
    run({ name }, ui) {
      const key = String(name || "").toLowerCase().trim().replace(/ app$/, "");
      const link = APP_LINKS[key];
      if (!link) return `I can't open ${name} from the browser. Only apps with web shortcuts work (e.g. Spotify, Word, Teams, Settings).`;
      ui.action(`Open ${name}`, link);
      try { window.location.href = link; } catch { /* button is there */ }
      return `Asked Chrome to open ${name}. If Chrome asks, click "Open". There's also a button in the chat.`;
    },
  },
  {
    name: "save_essay",
    description: "Save a finished essay or piece of writing as a Word document the user downloads. Use markdown ## for headings.",
    parameters: obj({ title: S, text: S }, ["title", "text"]),
    run({ title, text }, ui) {
      const name = `${safeName(String(title))}.doc`;
      const url = downloadBlob(new Blob([essayDoc(String(title), String(text))], { type: "application/msword" }), name);
      ui.download(`📄 ${name}`, url, name);
      return `Saved as ${name} in the Downloads folder.`;
    },
  },
  {
    name: "generate_image",
    description: "Create a picture from a detailed description.",
    parameters: obj({ prompt: S }, ["prompt"]),
    async run({ prompt }, ui) {
      const src = await makeImage(String(prompt));
      ui.image(src);
      return "Picture shown to the user.";
    },
  },
  {
    name: "make_story_video",
    description: "Make a silent slideshow video (WebM) with captions, slow zooms and fades. Give 3-6 scenes, each a detailed picture description and a one-sentence caption.",
    parameters: obj({
      title: S,
      scenes: { type: "array", items: obj({ picture: S, caption: S }, ["picture", "caption"]) },
    }, ["title", "scenes"]),
    async run({ title, scenes }, ui) {
      const list = (Array.isArray(scenes) ? scenes : []).slice(0, 6);
      if (!list.length) return "No scenes were given.";
      const sources = [];
      for (const s of list) sources.push(await makeImage(String(s.picture || title)));
      const images = await Promise.all(sources.map(loadImage));
      const blob = await renderSlideshow(images, list.map((s) => String(s.caption || "")));
      const name = `${safeName(String(title))}.webm`;
      const url = URL.createObjectURL(blob);
      ui.video(url);
      ui.download(`🎬 Save ${name}`, url, name);
      return "Video shown to the user with a button to save it.";
    },
  },
  {
    name: "remember",
    description: "Store a lasting fact about the user.",
    parameters: obj({ fact: S }, ["fact"]),
    run({ fact }) { store.facts = [...store.facts, String(fact).trim()]; return "Remembered."; },
  },
  {
    name: "forget",
    description: "Delete stored facts that contain this text.",
    parameters: obj({ what: S }, ["what"]),
    run({ what }) {
      const q = String(what).toLowerCase().trim();
      const before = store.facts;
      store.facts = before.filter((f) => !f.toLowerCase().includes(q));
      const n = before.length - store.facts.length;
      return n ? `Forgot ${n} thing(s).` : "I had nothing stored about that.";
    },
  },
  {
    name: "web_search",
    description: "Search the web for current information (news, weather, scores, prices, recent events).",
    parameters: obj({ query: S }, ["query"]),
    async run({ query }, ui) {
      const data = await withModels(async (model) => (await post(model, "generateContent", {
        contents: [{ role: "user", parts: [{ text: String(query) }] }],
        tools: [{ googleSearch: {} }],
      })).json());
      const cand = data.candidates?.[0] || {};
      const seen = new Set();
      for (const ch of cand.groundingMetadata?.groundingChunks || []) {
        const uri = ch.web?.uri;
        if (uri && /^https?:/i.test(uri) && !seen.has(uri) && seen.size < 4) {
          seen.add(uri);
          ui.action(ch.web.title || new URL(uri).hostname, uri);
        }
      }
      return (cand.content?.parts || []).map((p) => p.text || "").join("") || "No results.";
    },
  },
];

// ===================== speech out =====================
const SENTENCE_END = /(?<=[.!?…])["')\]]*\s+|\n+/g;

function splitSentences(buf) {
  const done = [];
  let start = 0, m;
  SENTENCE_END.lastIndex = 0;
  while ((m = SENTENCE_END.exec(buf))) {
    const piece = buf.slice(start, m.index + m[0].length).trim();
    if (piece) done.push(piece);
    start = m.index + m[0].length;
  }
  return [done, buf.slice(start)];
}

function cleanForSpeech(t) {
  return t.replace(/\[([^\]]+)\]\([^)]+\)/g, "$1").replace(/[*_`#>]+/g, "").replace(/^\s*(?:[-•]|\d+[.)])\s+/, "").replace(/\s+/g, " ").trim();
}

let voices = [];
function loadVoices() {
  voices = speechSynthesis.getVoices();
  const sel = $("voiceSelect");
  const english = voices.filter((v) => /^en/i.test(v.lang));
  sel.innerHTML = english.map((v) => `<option value="${escapeHtml(v.name)}">${escapeHtml(v.name)} (${v.lang})</option>`).join("");
  const v = pickVoice();
  if (v) sel.value = v.name;
}
function pickVoice() {
  const saved = voices.find((v) => v.name === store.voice);
  if (saved) return saved;
  const gb = voices.filter((v) => /en[-_]GB/i.test(v.lang));
  return gb.find((v) => /Ryan|Thomas/i.test(v.name) && /Natural|Online/i.test(v.name))
    || gb.find((v) => /Google UK English Male/i.test(v.name))
    || gb.find((v) => /Ryan|George|Thomas|Male/i.test(v.name))
    || gb[0] || voices.find((v) => /^en/i.test(v.lang)) || null;
}
speechSynthesis.onvoiceschanged = loadVoices;

let speaking = 0;
const liveUtterances = new Set();
function say(text) {
  const t = cleanForSpeech(text);
  if (!t) return;
  const u = new SpeechSynthesisUtterance(t);
  const v = pickVoice();
  if (v) u.voice = v;
  u.lang = v?.lang || "en-GB";
  u.rate = 1.05;
  speaking++;
  setState("speaking");
  liveUtterances.add(u);
  const end = () => { liveUtterances.delete(u); speaking = Math.max(0, speaking - 1); if (!speaking && !busy) setState("idle"); };
  u.onend = end;
  u.onerror = end;
  speechSynthesis.speak(u);
}
function hush() { speaking = 0; liveUtterances.clear(); speechSynthesis.cancel(); }

// ===================== UI =====================
const STATE_LABELS = { idle: "Standing by", listening: "Listening…", thinking: "Thinking…", speaking: "Speaking", error: "Problem" };
let busy = false;

function setState(s) {
  document.body.className = s;
  $("stateLabel").textContent = STATE_LABELS[s] || s;
}
function setBusy(b) {
  busy = b;
  document.body.dataset.busy = String(b);
  $("sendBtn").textContent = b ? "■" : "➤";
  $("sendBtn").title = b ? "Stop" : "Send";
  $("sendBtn").setAttribute("aria-label", b ? "Stop" : "Send");
  if (!b && !speaking) setState("idle");
}

function escapeHtml(s) {
  return String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}
function inline(s) {
  return s
    .replace(/`([^`]+)`/g, "<code>$1</code>")
    .replace(/\*\*([^*]+)\*\*/g, "<b>$1</b>")
    .replace(/(^|[^*])\*([^*\n]+)\*/g, "$1<i>$2</i>")
    .replace(/\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>');
}
function renderMarkdown(md) {
  const lines = escapeHtml(md).split("\n");
  let html = "", list = null, para = [];
  const flushPara = () => { if (para.length) { html += `<p>${inline(para.join("<br>"))}</p>`; para = []; } };
  const closeList = () => { if (list) { html += `</${list}>`; list = null; } };
  for (const raw of lines) {
    const line = raw.trim();
    let m;
    if (!line) { flushPara(); closeList(); continue; }
    if ((m = line.match(/^#{1,6}\s+(.*)/))) { flushPara(); closeList(); html += `<h4>${inline(m[1])}</h4>`; continue; }
    if ((m = line.match(/^[-*•]\s+(.*)/)) || (m = line.match(/^\d+[.)]\s+(.*)/))) {
      flushPara();
      const kind = /^\d/.test(line) ? "ol" : "ul";
      if (list !== kind) { closeList(); html += `<${kind}>`; list = kind; }
      html += `<li>${inline(m[1])}</li>`;
      continue;
    }
    closeList();
    para.push(line);
  }
  flushPara(); closeList();
  return html;
}

function addMsg(cls, html) {
  $("welcome")?.remove();
  const div = document.createElement("div");
  div.className = `msg ${cls}`;
  div.innerHTML = html;
  log.appendChild(div);
  log.scrollTop = log.scrollHeight;
  return div;
}

/** A UI handle for one turn: what respond() and the tools use to show things. */
function turnUI() {
  let bubble = null, textDiv = null, full = "", speechBuf = "";
  const ensure = () => {
    if (!bubble) { bubble = addMsg("jarvis", ""); textDiv = null; full = ""; }
    return bubble;
  };
  const actions = () => {
    const b = ensure();
    let a = b.querySelector(".actions");
    if (!a) { a = document.createElement("div"); a.className = "actions"; b.appendChild(a); }
    return a;
  };
  return {
    text(t) {
      const b = ensure();
      if (!textDiv) { textDiv = document.createElement("div"); textDiv.className = "text"; b.prepend(textDiv); }
      full += t;
      textDiv.innerHTML = renderMarkdown(full);
      log.scrollTop = log.scrollHeight;
      speechBuf += t;
      const [done, rest] = splitSentences(speechBuf);
      speechBuf = rest;
      done.forEach(say);
    },
    flush() { if (speechBuf.trim()) say(speechBuf); speechBuf = ""; },
    status(t) { this.flush(); addMsg("status", escapeHtml(t)); bubble = null; setState("thinking"); },
    error(t) { this.flush(); addMsg("error", escapeHtml(t)); bubble = null; say(t); },
    image(src) {
      const a = document.createElement("a");
      a.href = src; a.download = "jarvis-picture.png"; a.title = "Click to save";
      const img = document.createElement("img"); img.src = src; img.alt = "Generated picture";
      a.appendChild(img);
      ensure().appendChild(a);
      log.scrollTop = log.scrollHeight;
    },
    video(url) {
      const v = document.createElement("video");
      v.src = url; v.controls = true;
      ensure().appendChild(v);
      log.scrollTop = log.scrollHeight;
    },
    download(label, url, name) {
      const a = document.createElement("a");
      a.href = url; a.download = name; a.textContent = label;
      actions().appendChild(a);
    },
    action(label, url) {
      const a = document.createElement("a");
      a.href = url; a.target = "_blank"; a.rel = "noopener"; a.textContent = `↗ ${label}`;
      actions().appendChild(a);
    },
  };
}

async function send(text) {
  text = text.trim();
  if (busy || (!text && !attachments.length)) return;
  if (!store.key) { showSetup(true); return; }
  const files = attachments.splice(0);
  renderChips();
  if (!text) text = files.length > 1 ? "Please look at these." : "Please look at this.";
  hush();
  setBusy(true);
  const bubble = addMsg("user", renderMarkdown(text));
  for (const f of files) {
    if (f.preview) { const img = document.createElement("img"); img.src = f.preview; img.alt = f.name; bubble.appendChild(img); }
    else bubble.insertAdjacentHTML("beforeend", `<div class="small">📄 ${escapeHtml(f.name)}</div>`);
  }
  setState("thinking");
  const ui = turnUI();
  turnAbort = new AbortController();
  try {
    await respond(text, ui, files);
    ui.flush();
  } catch (e) {
    if (turnAbort.signal.aborted) { hush(); ui.text(" Stopped."); }
    else { console.warn(e); ui.error(friendly(e)); }
  } finally {
    turnAbort = null;
    setBusy(false);
  }
}

function stopTurn() {
  if (turnAbort) turnAbort.abort();
  hush();
}

$("composer").addEventListener("submit", (e) => {
  e.preventDefault();
  if (busy) { stopTurn(); return; }
  const t = input.value;
  input.value = "";
  input.style.height = "";
  send(t);
});
input.addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); $("composer").requestSubmit(); }
});
input.addEventListener("input", () => { input.style.height = ""; input.style.height = input.scrollHeight + "px"; });

$("newChat").onclick = () => {
  if (busy) return;
  hush();
  store.messages = [];
  log.innerHTML = '<div class="welcome" id="welcome">Fresh page, sir. I still remember what you\'ve told me about yourself.</div>';
};

// ===================== attachments =====================
const MAX_FILE_BYTES = 15 * 1024 * 1024;
const attachments = []; // {name, mimeType, data (base64), preview?}

const readAs = (file, how) => new Promise((ok, fail) => {
  const r = new FileReader();
  r.onload = () => ok(r.result);
  r.onerror = () => fail(r.error);
  r[how](file);
});

/** Shrink big photos so they upload fast and stay within Gemini's limits. */
async function shrinkImage(dataUrl, max = 1600) {
  const img = await loadImage(dataUrl);
  const scale = Math.min(1, max / Math.max(img.width, img.height));
  if (scale === 1 && dataUrl.length < 1_500_000) return dataUrl;
  const c = document.createElement("canvas");
  c.width = Math.round(img.width * scale);
  c.height = Math.round(img.height * scale);
  c.getContext("2d").drawImage(img, 0, 0, c.width, c.height);
  return c.toDataURL("image/jpeg", 0.85);
}

async function addFiles(fileList) {
  for (const file of fileList) {
    const okType = /^image\//.test(file.type) || file.type === "application/pdf" || file.type === "text/plain";
    if (!okType) { addMsg("error", `I can read photos, PDFs and text files, but not ${escapeHtml(file.name)}.`); continue; }
    if (file.size > MAX_FILE_BYTES) { addMsg("error", `${escapeHtml(file.name)} is too big (over 15 MB).`); continue; }
    let url = await readAs(file, "readAsDataURL");
    if (/^image\//.test(file.type)) { try { url = await shrinkImage(url); } catch { /* keep original */ } }
    const [, mimeType, data] = url.match(/^data:([^;]+);base64,(.*)$/s) || [];
    if (!data) continue;
    attachments.push({ name: file.name || "pasted image", mimeType, data, preview: /^image\//.test(mimeType) ? url : null });
  }
  renderChips();
  input.focus();
}

function renderChips() {
  const box = $("chips");
  box.innerHTML = "";
  attachments.forEach((f, i) => {
    const chip = document.createElement("div");
    chip.className = "chip";
    chip.innerHTML = (f.preview ? `<img src="${f.preview}" alt="">` : "📄") + `<span>${escapeHtml(f.name)}</span>`;
    const x = document.createElement("button");
    x.type = "button"; x.textContent = "✕"; x.title = "Remove"; x.setAttribute("aria-label", `Remove ${f.name}`);
    x.onclick = () => { attachments.splice(i, 1); renderChips(); };
    chip.appendChild(x);
    box.appendChild(chip);
  });
}

$("attachBtn").onclick = () => $("fileInput").click();
$("fileInput").onchange = (e) => { addFiles([...e.target.files]); e.target.value = ""; };
document.addEventListener("paste", (e) => {
  const files = [...(e.clipboardData?.files || [])];
  if (files.length) { e.preventDefault(); addFiles(files); }
});
document.addEventListener("dragover", (e) => { e.preventDefault(); document.body.classList.add("dragging"); });
document.addEventListener("dragleave", (e) => { if (!e.relatedTarget) document.body.classList.remove("dragging"); });
document.addEventListener("drop", (e) => {
  e.preventDefault();
  document.body.classList.remove("dragging");
  if (e.dataTransfer?.files?.length) addFiles([...e.dataTransfer.files]);
});

// ===================== speech in =====================
const getSR = () => window.SpeechRecognition || window.webkitSpeechRecognition;
let rec = null, listening = false;

function startListening() {
  const SR = getSR();
  if (handsFree) { awaitingCommand = true; setState("listening"); return; }
  if (!SR) { addMsg("error", "Voice input isn't available in this browser. Typing still works."); return; }
  if (listening || busy) return;
  hush();
  rec = new SR();
  rec.lang = "en-GB";
  rec.interimResults = true;
  rec.continuous = false;
  let finalText = "";
  rec.onresult = (e) => {
    let interim = "";
    for (let i = e.resultIndex; i < e.results.length; i++) {
      const r = e.results[i];
      if (r.isFinal) finalText += r[0].transcript; else interim += r[0].transcript;
    }
    input.value = finalText + interim;
  };
  rec.onerror = (e) => {
    if (e.error === "not-allowed") addMsg("error", "I need permission to use the microphone. Click the icon at the right of the address bar and allow it, sir.");
    else if (e.error === "network") addMsg("error", "Chrome's voice recognition couldn't reach Google. Typing still works.");
    else if (e.error !== "no-speech" && e.error !== "aborted") addMsg("error", `Voice input problem: ${e.error}`);
  };
  rec.onend = () => {
    listening = false;
    if (!busy) setState("idle");
    const t = input.value.trim();
    input.value = "";
    if (t) send(t);
  };
  listening = true;
  setState("listening");
  rec.start();
}
const toggleListening = () => (listening ? rec?.stop() : startListening());

// ---- Hands-free: keep listening, act on "Jarvis, ..." ----
let handsFree = false, wakeRec = null, awaitingCommand = false, awaitTimer = null;
const WAKE = /\b(?:hey\s+|ok\s+|okay\s+)?jarvis\b[\s,.!?:;-]*(.*)$/i;

function onWakeResult(e) {
  for (let i = e.resultIndex; i < e.results.length; i++) {
    const r = e.results[i];
    if (!r.isFinal) continue;
    const heard = String(r[0].transcript || "").trim();
    if (!heard || busy || speechSynthesis.speaking) continue; // don't answer my own voice
    if (awaitingCommand) { clearTimeout(awaitTimer); awaitingCommand = false; send(heard.replace(WAKE, "$1") || heard); continue; }
    const m = heard.match(WAKE);
    if (!m) continue;
    const command = m[1].trim();
    if (command) send(command);
    else { // just "Jarvis": wait a few seconds for the request
      awaitingCommand = true;
      setState("listening");
      say("Yes, sir?");
      clearTimeout(awaitTimer);
      awaitTimer = setTimeout(() => { awaitingCommand = false; if (!busy) setState("idle"); }, 8000);
    }
  }
}

function startHandsFree() {
  const SR = getSR();
  if (!SR) { addMsg("error", "Hands-free needs Chrome's voice recognition, which isn't available here."); return false; }
  wakeRec = new SR();
  wakeRec.lang = "en-GB";
  wakeRec.continuous = true;
  wakeRec.interimResults = false;
  wakeRec.onresult = onWakeResult;
  wakeRec.onerror = (e) => {
    if (e.error === "not-allowed") { addMsg("error", "I need microphone permission for hands-free mode, sir."); setHandsFree(false); }
  };
  wakeRec.onend = () => { if (handsFree) setTimeout(() => { if (handsFree) { try { wakeRec.start(); } catch { /* already running */ } } }, 300); };
  try { wakeRec.start(); } catch { /* already running */ }
  return true;
}

function setHandsFree(on) {
  handsFree = on && startHandsFree();
  if (!handsFree && wakeRec) { const r = wakeRec; wakeRec = null; r.onend = null; try { r.abort(); } catch { /* ignore */ } }
  awaitingCommand = false;
  $("handsFree").setAttribute("aria-pressed", String(handsFree));
  if (handsFree) addMsg("status", 'Hands-free on. Say "Jarvis" and then your request.');
}
$("handsFree").onclick = () => setHandsFree(!handsFree);
$("micBtn").onclick = toggleListening;
$("reactor").onclick = toggleListening;
document.addEventListener("keydown", (e) => {
  if (e.ctrlKey && e.code === "Space") { e.preventDefault(); toggleListening(); }
  if (e.key === "Escape") { hush(); rec?.stop(); if (!busy) setState("idle"); }
});

// Orb pulse while talking.
(function pulse() {
  const level = speechSynthesis.speaking ? 0.3 + Math.random() * 0.35 : 0;
  document.documentElement.style.setProperty("--level", level.toFixed(3));
  setTimeout(() => requestAnimationFrame(pulse), 90);
})();

// ===================== settings =====================
function showSetup(show) {
  $("setup").classList.toggle("hidden", !show);
  if (show) { loadVoices(); $("keyInput").focus(); }
}
$("settingsBtn").onclick = () => showSetup(true);
$("closeSetup").onclick = () => showSetup(false);
$("voiceSelect").onchange = (e) => { store.voice = e.target.value; say("This is my voice, sir."); };
$("saveKey").onclick = () => {
  const key = $("keyInput").value.trim();
  if (!key && !store.key) { $("setupMsg").textContent = "Paste the key first."; return; }
  if (key) store.key = key;
  $("keyInput").value = "";
  showSetup(false);
  addMsg("status", "Key saved. Systems online.");
};
$("wipe").onclick = () => {
  if (!confirm("Forget everything I know about you and our past conversations?")) return;
  store.facts = [];
  store.messages = [];
  addMsg("status", "Memory wiped.");
};

loadVoices();
setState("idle");
if (!store.key) showSetup(true);
