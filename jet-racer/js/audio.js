// Synthesised sound: turbine, wind roar, boost and cues. No samples.
'use strict';
(function () {
  class Sound {
    constructor() { this.muted = false; }
    start() {
      if (this.ctx) { this.ctx.resume(); return; } const A = window.AudioContext || window.webkitAudioContext; if (!A) return;
      try {
        const c = this.ctx = new A(), out = this.out = c.createGain(), comp = c.createDynamicsCompressor(); out.gain.value = this.muted ? 0 : .5; out.connect(comp).connect(c.destination);
        const b = c.createBuffer(1, c.sampleRate * 3, c.sampleRate), d = b.getChannelData(0); let l = 0; for (let i = 0; i < d.length; i++) { l = l * .94 + (Math.random() * 2 - 1) * .06; d[i] = l * 6 * .5 + (Math.random() * 2 - 1) * .25; }
        const noise = (type, f, q) => { const s = c.createBufferSource(), fl = c.createBiquadFilter(), g = c.createGain(); s.buffer = b; s.loop = true; fl.type = type; fl.frequency.value = f; fl.Q.value = q; g.gain.value = 0; s.connect(fl).connect(g).connect(out); s.start(0, Math.random() * 2); return { f: fl.frequency, g: g.gain }; };
        const tone = (type, f) => { const o = c.createOscillator(), g = c.createGain(); o.type = type; o.frequency.value = f; g.gain.value = 0; o.connect(g).connect(out); o.start(); return { f: o.frequency, g: g.gain }; };
        this.rumble = noise('lowpass', 180, .8); this.wind = noise('bandpass', 900, .6); this.jet = noise('bandpass', 420, 1.2); this.whine = tone('sine', 1500); this.whine2 = tone('triangle', 740); this.buf = b;
      } catch (e) { this.ctx = null; }
    }
    set(m) { this.muted = m; if (this.ctx) this.out.gain.setTargetAtTime(m ? 0 : .5, this.ctx.currentTime, .05); }
    update(j, on) {
      if (!this.ctx) return; const t = this.ctx.currentTime, k = (p, v) => p.setTargetAtTime(v, t, .12), s = j.speed / 345, a = on && !(j.crashed > 0) ? 1 : 0, b = j.boosting ? 1 : 0;
      k(this.rumble.g, a * (.30 + .35 * b)); k(this.rumble.f, 130 + 190 * s + 160 * b); k(this.jet.g, a * (.10 + .28 * b)); k(this.jet.f, 320 + 420 * s); k(this.wind.g, a * (.05 + .22 * s * s + (j.low ? .10 : 0))); k(this.wind.f, 500 + 1500 * s);
      k(this.whine.g, a * .010); k(this.whine.f, 900 + 1100 * s); k(this.whine2.g, a * .012); k(this.whine2.f, 420 + 560 * s);
    }
    blip(f, dur = .18, type = 'triangle', vol = .2, slide = 1, when = 0) { if (!this.ctx) return; const c = this.ctx, o = c.createOscillator(), g = c.createGain(), t = c.currentTime + when; o.type = type; o.frequency.setValueAtTime(f, t); o.frequency.exponentialRampToValueAtTime(f * slide, t + dur); g.gain.setValueAtTime(0, t); g.gain.linearRampToValueAtTime(vol, t + .008); g.gain.exponentialRampToValueAtTime(.0008, t + dur); o.connect(g).connect(this.out); o.start(t); o.stop(t + dur + .02); }
    burst(v = .9, f = 700, dur = 1.4) { if (!this.ctx) return; const c = this.ctx, s = c.createBufferSource(), l = c.createBiquadFilter(), g = c.createGain(), t = c.currentTime; s.buffer = this.buf; l.type = 'lowpass'; l.frequency.setValueAtTime(f, t); l.frequency.exponentialRampToValueAtTime(60, t + dur); g.gain.setValueAtTime(v, t); g.gain.exponentialRampToValueAtTime(.001, t + dur); s.connect(l).connect(g).connect(this.out); s.start(t, Math.random()); s.stop(t + dur); }
    play(e) { ({ count: () => this.blip(440, .16), go: () => { this.blip(880, .5); this.burst(.5, 900, .9); }, gate: () => { this.blip(784, .16); this.blip(1175, .26, 'triangle', .18, 1, .07); }, miss: () => this.blip(190, .4, 'sawtooth', .12, .5), lap: () => [659, 784, 988].forEach((f, i) => this.blip(f, .25, 'triangle', .2, 1, i * .09)), finish: () => [523, 659, 784, 1047].forEach((f, i) => this.blip(f, .5, 'triangle', .22, 1, i * .12)), crash: () => this.burst(1.2, 1600, 1.8), boost: () => this.burst(.45, 1500, .7) }[e] || (() => {}))(); }
  }
  J.Sound = Sound;
})();
