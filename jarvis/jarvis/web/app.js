"use strict";

const $ = (id) => document.getElementById(id);
const log = $("log");
const input = $("input");
const STATE_LABELS = { idle: "Standing by", listening: "Listening…", thinking: "Thinking…", speaking: "Speaking", error: "Problem" };

let ws = null;
let busy = false;
let currentBubble = null;
let currentText = "";

// ---------- orb state ----------
function setState(s) {
  document.body.className = s;
  $("stateLabel").textContent = STATE_LABELS[s] || s;
}

// ---------- minimal, safe markdown ----------
function escapeHtml(s) {
  return s.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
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

// ---------- chat log ----------
function addMsg(cls, html) {
  $("welcome")?.remove();
  const div = document.createElement("div");
  div.className = `msg ${cls}`;
  div.innerHTML = html;
  log.appendChild(div);
  log.scrollTop = log.scrollHeight;
  return div;
}
function jarvisBubble() {
  if (!currentBubble) { currentBubble = addMsg("jarvis", ""); currentText = ""; }
  return currentBubble;
}

function addMedia(ev) {
  const b = jarvisBubble();
  const url = ev.url;
  if (!url) return;
  if (ev.kind === "image") {
    b.insertAdjacentHTML("beforeend", `<a href="${url}" target="_blank"><img src="${url}" alt="Generated picture"></a>`);
  } else if (ev.kind === "video") {
    b.insertAdjacentHTML("beforeend", `<video src="${url}" controls></video>`);
  } else {
    const name = decodeURIComponent(url.split("/").pop());
    const btn = document.createElement("button");
    btn.className = "file";
    btn.textContent = `📄 Open ${name}`;
    btn.onclick = () => fetch("/api/open", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ url }) });
    b.appendChild(btn);
  }
  log.scrollTop = log.scrollHeight;
}

// ---------- audio: play sentences in order ----------
const audio = { pending: new Map(), next: 0, playing: false, el: null, ctx: null, analyser: null };

function resetAudio() {
  audio.pending.clear();
  audio.next = 0;
  audio.playing = false;
  if (audio.el) { audio.el.pause(); audio.el = null; }
  speechSynthesis.cancel();
}

// The visualiser needs an AudioContext, which browsers only allow after a click
// or key press. Until then audio plays directly (never routed into a muted context).
function unlockAudio() {
  try { audio.ctx = audio.ctx || new AudioContext(); audio.ctx.resume(); } catch { /* no Web Audio */ }
}
addEventListener("pointerdown", unlockAudio);
addEventListener("keydown", unlockAudio);

function ensureAnalyser(el) {
  audio.analyser = null;
  if (!audio.ctx || audio.ctx.state !== "running") return;
  try {
    const src = audio.ctx.createMediaElementSource(el);
    audio.analyser = audio.ctx.createAnalyser();
    audio.analyser.fftSize = 256;
    src.connect(audio.analyser);
    audio.analyser.connect(audio.ctx.destination);
  } catch { audio.analyser = null; }
}

function pulse() {
  let level = 0;
  if (audio.analyser && audio.playing) {
    const data = new Uint8Array(audio.analyser.frequencyBinCount);
    audio.analyser.getByteFrequencyData(data);
    level = data.reduce((a, b) => a + b, 0) / data.length / 128;
  } else if (audio.playing || speechSynthesis.speaking) {
    level = 0.3 + Math.random() * 0.3;
  }
  document.documentElement.style.setProperty("--level", Math.min(level, 1).toFixed(3));
  requestAnimationFrame(pulse);
}
requestAnimationFrame(pulse);

let britishVoice = null;
function pickVoice() {
  const voices = speechSynthesis.getVoices();
  britishVoice = voices.find((v) => /en-GB/i.test(v.lang) && /Ryan|George|Thomas|male/i.test(v.name))
    || voices.find((v) => /en-GB/i.test(v.lang)) || null;
}
speechSynthesis.onvoiceschanged = pickVoice;
pickVoice();

function playNext() {
  if (audio.playing) return;
  const item = audio.pending.get(audio.next);
  if (!item) {
    if (!busy) setState("idle");
    return;
  }
  audio.pending.delete(audio.next);
  audio.next += 1;
  audio.playing = true;
  setState("speaking");
  const done = () => { audio.playing = false; playNext(); };
  if (item.mp3) {
    const el = new Audio("data:audio/mpeg;base64," + item.mp3);
    audio.el = el;
    ensureAnalyser(el);
    el.onended = done;
    el.onerror = done;
    el.play().catch(done);
  } else {
    const u = new SpeechSynthesisUtterance(item.text);
    if (britishVoice) u.voice = britishVoice;
    u.lang = "en-GB";
    u.onend = done;
    u.onerror = done;
    speechSynthesis.speak(u);
  }
}

// ---------- websocket ----------
function connect() {
  ws = new WebSocket(`ws://${location.host}/ws`);
  ws.onmessage = (e) => handle(JSON.parse(e.data));
  ws.onclose = () => setTimeout(connect, 1000);
}

function handle(ev) {
  switch (ev.type) {
    case "text": {
      const b = jarvisBubble();
      currentText += ev.text;
      let textDiv = b.querySelector(".text");
      if (!textDiv) { textDiv = document.createElement("div"); textDiv.className = "text"; b.prepend(textDiv); }
      textDiv.innerHTML = renderMarkdown(currentText);
      log.scrollTop = log.scrollHeight;
      break;
    }
    case "status":
      addMsg("status", escapeHtml(ev.text));
      currentBubble = null;
      setState("thinking");
      break;
    case "media":
      addMedia(ev);
      break;
    case "error":
      addMsg("error", escapeHtml(ev.text));
      currentBubble = null;
      break;
    case "audio":
      audio.pending.set(ev.seq, { mp3: ev.mp3 });
      playNext();
      break;
    case "speak":
      audio.pending.set(ev.seq, { text: ev.text });
      playNext();
      break;
    case "done":
      busy = false;
      currentBubble = null;
      $("sendBtn").disabled = false;
      if (!audio.playing && audio.pending.size === 0) setState("idle");
      break;
  }
}

function send(text) {
  text = text.trim();
  if (!text || busy || !ws || ws.readyState !== 1) return;
  resetAudio();
  busy = true;
  $("sendBtn").disabled = true;
  addMsg("user", renderMarkdown(text));
  currentBubble = null;
  setState("thinking");
  ws.send(JSON.stringify({ type: "user", text }));
}

$("composer").addEventListener("submit", (e) => {
  e.preventDefault();
  send(input.value);
  input.value = "";
  input.style.height = "";
});
input.addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); $("composer").requestSubmit(); }
});
input.addEventListener("input", () => { input.style.height = ""; input.style.height = input.scrollHeight + "px"; });

$("newChat").onclick = () => {
  if (busy) return;
  resetAudio();
  log.innerHTML = '<div class="welcome" id="welcome">Fresh page, sir. I still remember what you\'ve told me about yourself.</div>';
  ws?.send(JSON.stringify({ type: "reset" }));
};

// ---------- speech recognition ----------
const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
let rec = null, listening = false;

function startListening() {
  if (!SR) { addMsg("error", "Voice input isn't available in this browser. Typing still works."); return; }
  if (listening || busy) return;
  resetAudio();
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
    if (e.error === "not-allowed") addMsg("error", "I need permission to use the microphone. Allow it in the address bar, sir.");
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
function stopListening() { rec?.stop(); }
function toggleListening() { listening ? stopListening() : startListening(); }

$("micBtn").onclick = toggleListening;
$("reactor").onclick = toggleListening;
document.addEventListener("keydown", (e) => {
  if (e.ctrlKey && e.code === "Space") { e.preventDefault(); toggleListening(); }
  if (e.key === "Escape") { resetAudio(); stopListening(); if (!busy) setState("idle"); }
});

// ---------- setup / API key ----------
function showSetup(show) { $("setup").classList.toggle("hidden", !show); if (show) $("keyInput").focus(); }
$("settingsBtn").onclick = () => showSetup(true);
$("closeSetup").onclick = () => showSetup(false);
$("saveKey").onclick = async () => {
  const key = $("keyInput").value.trim();
  if (!key) { $("setupMsg").textContent = "Paste the key first."; return; }
  const r = await fetch("/api/key", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ api_key: key }) });
  if (r.ok) { $("keyInput").value = ""; $("setupMsg").textContent = ""; showSetup(false); addMsg("status", "Key saved. Systems online."); }
  else $("setupMsg").textContent = "That didn't save. Try again?";
};

fetch("/api/status").then((r) => r.json()).then((s) => { if (!s.has_key) showSetup(true); });
connect();
setState("idle");
