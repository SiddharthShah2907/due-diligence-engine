// DOM head-up display.
'use strict';
(function () {
  const $ = id => document.getElementById(id);
  J.fmt = t => { const c = Math.round(t * 100), m = Math.floor(c / 6000), s = Math.floor(c / 100) % 60; return `${m}:${String(s).padStart(2, '0')}.${String(c % 100).padStart(2, '0')}`; };
  class Hud {
    constructor() { this.map = $('map').getContext('2d'); this.last = {}; this.v = new THREE.Vector3(); }
    text(id, v) { if (this.last[id] !== v) { this.last[id] = v; $(id).textContent = v; } }
    toast(msg, ms = 1100) { const t = $('toast'); t.textContent = msg; t.classList.add('show'); clearTimeout(this.tt); this.tt = setTimeout(() => t.classList.remove('show'), ms); }
    drawBase(world) { // coastline and course line, drawn once per course
      const c = this.base = document.createElement('canvas'); c.width = c.height = 320; const g = c.getContext('2d'), im = g.createImageData(320, 320), S = J.WORLD_SIZE;
      for (let j = 0; j < 320; j++) for (let i = 0; i < 320; i++) { const h = world.heightAt((i / 320 - .5) * S, (j / 320 - .5) * S), k = (j * 320 + i) * 4; if (h > 0) { const v = 60 + Math.min(150, h * .16); im.data.set([v, v * .95, v * .9, 170], k); } }
      g.putImageData(im, 0, 0); g.beginPath(); const C = world.course; for (let i = 0; i <= C.n; i += 4) { const k = (i % C.n) * 3; g.lineTo((C.pos[k] / S + .5) * 320, (C.pos[k + 2] / S + .5) * 320); } g.closePath();
      g.lineWidth = 7; g.strokeStyle = 'rgba(20,14,12,.7)'; g.stroke(); g.lineWidth = 3.5; g.strokeStyle = '#fbf7f2'; g.stroke();
    }
    update(race, cam, gate) {
      const p = race.player, S = J.WORLD_SIZE;
      this.text('h-pos', String(race.place_)); this.text('h-lap', `Lap ${race.lap} of ${race.laps}`); this.text('h-time', J.fmt(Math.max(0, race.t))); this.text('h-speed', String(Math.round(p.speed * 3.6)));
      const b = $('h-boost'); b.firstElementChild.style.transform = `scaleX(${p.energy.toFixed(3)})`; b.className = 'boost' + (p.boosting ? ' on' : p.low ? ' low' : ''); this.text('h-hint', p.stall > 0 ? 'Gate missed' : p.boosting ? 'Boosting' : p.low ? 'Low pass, recharging' : 'Boost');
      const g = this.map; g.clearRect(0, 0, 320, 320); if (this.base) g.drawImage(this.base, 0, 0);
      const dot = (j, r, c) => { g.beginPath(); g.arc((j.x / S + .5) * 320, (j.z / S + .5) * 320, r, 0, 7); g.fillStyle = c; g.fill(); g.lineWidth = 2; g.strokeStyle = '#14100f'; g.stroke(); };
      race.rivals.forEach(r => dot(r, 6, '#fff')); dot(p, 9, '#ff4a1c');
      // Gate marker, or an edge arrow when the gate is out of view.
      const v = this.v.copy(gate), d = v.distanceTo(cam.position); v.project(cam); const W = innerWidth, H = innerHeight, behind = v.z > 1; let x = v.x, y = v.y; if (behind) { x = -x; y = -y; }
      const out = behind || Math.abs(x) > .92 || Math.abs(y) > .86, mk = $('marker'), ar = $('arrow');
      mk.style.display = !out && d > 340 && !p.finish ? 'block' : 'none'; ar.style.display = out && !p.finish ? 'block' : 'none';
      if (out) { const k = 1 / Math.max(Math.abs(x) / .84, Math.abs(y) / .70, 1e-3), a = Math.atan2(-y * H, x * W); ar.style.transform = `translate(${(x * k * .5 + .5) * W}px,${(-y * k * .5 + .5) * H}px) rotate(${a}rad)`; }
      else { mk.style.transform = `translate(${(x * .5 + .5) * W}px,${(-y * .5 + .5) * H}px)`; mk.lastElementChild.textContent = `${Math.round(d / 10) * 10} m`; }
    }
  }
  J.Hud = Hud;
})();
