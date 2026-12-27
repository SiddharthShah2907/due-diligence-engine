// Boot, input, camera, race flow and the frame loop.
'use strict';
(function () {
  const $ = id => document.getElementById(id), V3 = THREE.Vector3, U = J.U;
  const store = { get(k, d) { try { return JSON.parse(localStorage.getItem('fjordline.' + k)) ?? d; } catch (e) { return d; } }, set(k, v) { try { localStorage.setItem('fjordline.' + k, JSON.stringify(v)); } catch (e) { /* storage may be blocked */ } } };
  const QUALITY = { low: { dpr: .7, vol: .34, steps: 38, trees: 76 }, medium: { dpr: 1, vol: .42, steps: 52, trees: 124 }, high: { dpr: 1.5, vol: .5, steps: 72, trees: 168 } };
  const LIVERY = [['#dedad2', '#e62a06'], ['#17191c', '#f5c518'], ['#0f5c57', '#f4f1ea'], ['#e8e6e1', '#1746c7'], ['#7d0f1c', '#f0e6da'], ['#e3a11a', '#1b1b1d']];
  const calm = matchMedia('(prefers-reduced-motion: reduce)').matches;
  const screen = s => { document.body.dataset.screen = s; };

  class Game {
    constructor() {
      const canvas = $('view'), gl = canvas.getContext('webgl2', { antialias: false, alpha: false, depth: false, stencil: false, powerPreference: 'high-performance' });
      if (!gl || !gl.getExtension('EXT_color_buffer_float')) throw new Error('This game needs WebGL 2 with floating-point render targets. Try a current desktop browser with hardware acceleration on.');
      const r = this.r = new THREE.WebGLRenderer({ canvas, context: gl }); r.autoClear = false; r.setClearColor(0, 0); r.outputColorSpace = THREE.LinearSRGBColorSpace; r.info.autoReset = false;
      canvas.addEventListener('webglcontextlost', e => { e.preventDefault(); this.dead = true; fail('The graphics driver reset. Reload the page to carry on, and try a lower graphics setting.'); });
      this.world = new J.World(r); this.scene = new THREE.Scene(); this.fx = new THREE.Scene(); this.cam = new THREE.PerspectiveCamera(62, 1, 1.5, 42000); this.cam.rotation.order = 'YXZ';
      this.post = new J.Post(r); this.surf = new J.Surfaces(this.scene); const pu = this.post.fxUniforms;
      this.models = LIVERY.map(l => { const m = new J.JetModel(...l); this.scene.add(m.mesh); return m; });
      this.gates = new J.Gates(this.scene, this.fx, pu); this.trails = new J.Trails(this.fx, pu, 6); this.flames = this.models.map(() => new J.Flame(this.fx, pu)); this.parts = new J.Particles(this.fx, pu); this.streaks = new J.Streaks(this.fx, pu);
      this.hud = new J.Hud(); this.sound = new J.Sound(); this.keys = new Set(); this.touch = { x: 0, y: 0, boost: false, brake: false };
      this.courseIndex = Math.min(J.COURSES.length - 1, store.get('course', 0)); this.quality = store.get('quality', matchMedia('(pointer: coarse)').matches ? 'low' : 'medium'); if (!QUALITY[this.quality]) this.quality = 'medium';
      this.scale = 1; this.cq = new THREE.Quaternion(); this.tq = new THREE.Quaternion(); this.eu = new THREE.Euler(0, 0, 0, 'YXZ'); this.v = new V3(); this.shake = 0; this.view = 0; this.time = 0; this.ms = []; this.wait = 0; this.cap = 1;
      if (calm) this.post.blurAmount = .35;
      this.applyQuality(); this.bindUI();
      addEventListener('resize', () => { this.dirty = true; });
    }

    applyQuality() { const q = QUALITY[this.quality]; this.post.m.vol.uniforms.uSteps.value = q.steps; this.surf.setTrees(q.trees); this.scale = 1; this.cap = 1; this.dirty = true; }
    resize() {
      const q = QUALITY[this.quality], w = innerWidth, h = innerHeight, d = Math.min(q.dpr, (devicePixelRatio || 1) * (q.dpr < 1 ? q.dpr : 1)) * this.scale;
      this.r.setPixelRatio(1); this.r.setSize(Math.max(2, Math.round(w * d)), Math.max(2, Math.round(h * d)), false); this.post.resize(this.r.domElement.width, this.r.domElement.height, q.vol);
      this.cam.aspect = w / h; this.dirty = false;
    }
    adapt(ms) { // drop internal resolution when frames run long; creep back up when there is room
      this.ms.push(ms); if (this.ms.length < (ms > 60 ? 12 : 45)) return; const a = this.ms.sort((x, y) => x - y)[Math.floor(this.ms.length * .6)]; this.ms = [];
      if (a > 21 && this.scale > .45) { this.cap = this.scale; this.scale = Math.max(.45, this.scale * .88); this.wait = 10; this.dirty = true; }
      else if (a < 17.6 && --this.wait < 0 && this.scale < 1 && this.scale * 1.1 < this.cap) { this.scale = Math.min(1, this.scale * 1.1); this.wait = 10; this.dirty = true; }
    }

    async load(index, label = 'Raising mountains') {
      this.busy = true; screen('load'); this.courseIndex = index; store.set('course', index); const def = this.def = J.COURSES[index]; $('load-text').textContent = `${label} for ${def.name}`;
      const pause = () => new Promise(r => window.FJORD_MANUAL ? setTimeout(r) : requestAnimationFrame(() => setTimeout(r)));
      await pause(); for (const p of this.world.build(def)) { $('bar').style.transform = `scaleX(${p * .95})`; await pause(); }
      this.post.setGrade(def, this.world.exposure); this.hud.drawBase(this.world); this.attract();
      this.busy = false; this.frame(1 / 60); $('bar').style.transform = 'scaleX(1)'; await pause();
    }
    newRace() { this.race = new J.Race(this.world.course, this.world.env); this.trails.reset(); this.parts.p = []; this.post.keep = 0; this.snap = true; this.shake = 0; this.models.forEach(m => { m.mat.uniforms.uBurn.value = 0; }); }
    attract() { this.newRace(); const r = this.race; r.autopilot = true; r.t = 0; r.state = 'racing'; r.laps = 999; r.total = 1e9; this.mode = 'attract'; screen('menu'); this.renderCourses(); }
    begin() { this.sound.start(); this.newRace(); this.mode = 'race'; this.post.fade = 0; this.hud.text('h-last', ''); screen('race'); document.activeElement?.blur(); }
    togglePause() { if (this.mode === 'race') { this.mode = 'pause'; screen('pause'); $('resume').focus(); this.sound.update(this.race.player, false); } else if (this.mode === 'pause') { this.mode = 'race'; screen('race'); document.activeElement?.blur(); } }

    renderCourses() {
      const best = store.get('best', {}), box = $('courses');
      box.replaceChildren(...J.COURSES.map((c, i) => { const b = document.createElement('button'); b.className = 'course'; b.id = 'course-' + c.id; b.setAttribute('role', 'radio'); b.setAttribute('aria-checked', i === this.courseIndex);
        for (const [t, v] of [['b', c.name], ['em', best[c.id] ? `Best lap ${J.fmt(best[c.id])}` : ''], ['span', c.blurb]]) { const e = document.createElement(t); e.textContent = v; b.append(e); }
        b.onclick = () => { if (i !== this.courseIndex && !this.busy) this.load(i); }; return b; }));
    }

    bindUI() {
      const on = (id, f) => { $(id).onclick = f; }; on('start', () => this.begin()); on('resume', () => this.togglePause()); on('restart', () => this.begin()); on('again', () => this.begin());
      const menu = () => this.attract(); on('quit', menu); on('back', menu); on('t-pause', () => this.togglePause());
      const q = $('quality'), inv = $('invert'), mu = $('mute'); q.value = this.quality; q.onchange = () => { this.quality = q.value; store.set('quality', q.value); this.applyQuality(); };
      inv.checked = this.invert = store.get('invert', false); inv.onchange = () => { this.invert = inv.checked; store.set('invert', inv.checked); }; mu.checked = store.get('mute', false); this.sound.set(mu.checked); mu.onchange = () => { this.sound.set(mu.checked); store.set('mute', mu.checked); };
      const GAME = ['ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight', 'Space', 'KeyW', 'KeyA', 'KeyS', 'KeyD', 'KeyX', 'ControlLeft', 'ShiftLeft', 'ShiftRight'];
      addEventListener('keydown', e => {
        if (this.mode === 'race' && GAME.includes(e.code)) e.preventDefault(); if (e.repeat) return; this.keys.add(e.code);
        if (e.code === 'Escape' || e.code === 'KeyP') this.togglePause(); if (e.code === 'KeyC' && this.mode === 'race') { this.view = (this.view + 1) % 3; this.snap = true; }
        if (e.code === 'KeyM') { mu.checked = !mu.checked; mu.onchange(); }
      });
      addEventListener('keyup', e => this.keys.delete(e.code)); addEventListener('blur', () => { this.keys.clear(); if (this.mode === 'race') this.togglePause(); });
      document.addEventListener('visibilitychange', () => { if (document.hidden && this.mode === 'race') this.togglePause(); });
      const coarse = () => document.body.classList.add('coarse'); if (matchMedia('(pointer: coarse)').matches) coarse(); addEventListener('touchstart', coarse, { once: true, passive: true });
      const st = $('stick'), kn = st.firstElementChild, T = this.touch; let id = null;
      const move = e => { if (e.pointerId !== id) return; const b = st.getBoundingClientRect(); let x = (e.clientX - b.left - b.width / 2) / 56, y = (e.clientY - b.top - b.height / 2) / 56; const l = Math.max(1, Math.hypot(x, y)); T.x = x / l; T.y = -y / l; kn.style.transform = `translate(${T.x * 46}px,${-T.y * 46}px)`; };
      st.onpointerdown = e => { id = e.pointerId; st.setPointerCapture(id); move(e); }; st.onpointermove = move; st.onpointerup = st.onpointercancel = () => { id = null; T.x = T.y = 0; kn.style.transform = ''; };
      for (const k of ['boost', 'brake']) { const b = $('t-' + k); b.onpointerdown = e => { b.setPointerCapture(e.pointerId); T[k] = true; }; b.onpointerup = b.onpointercancel = () => { T[k] = false; }; }
    }

    input() {
      const k = (...c) => c.some(x => this.keys.has(x)) ? 1 : 0, T = this.touch; let x = k('ArrowRight', 'KeyD') - k('ArrowLeft', 'KeyA') + T.x, y = k('ArrowUp', 'KeyW') - k('ArrowDown', 'KeyS') + T.y, boost = k('ShiftLeft', 'ShiftRight', 'Space') || T.boost, brake = k('ControlLeft', 'KeyX') || T.brake;
      let pad = null; try { pad = [...navigator.getGamepads()].find(p => p && p.connected); } catch (e) { /* gamepads can be blocked in frames */ }
      if (pad) { const dz = v => Math.abs(v) < .12 ? 0 : v; x += dz(pad.axes[0] || 0); y -= dz(pad.axes[1] || 0); boost ||= pad.buttons[0]?.pressed || pad.buttons[7]?.value > .3; brake ||= pad.buttons[1]?.pressed || pad.buttons[6]?.value > .3; }
      return { x: J.clamp(x, -1, 1), y: J.clamp(this.invert ? -y : y, -1, 1), boost: !!boost, brake: !!brake };
    }

    events() {
      const R = this.race, race = this.mode === 'race';
      for (const e of R.events) {
        if (e.type === 'crash') { this.parts.explode(e.x, e.y, e.z); this.shake = 1.6; } if (e.type === 'respawn') { this.snap = true; this.post.keep = 0; this.post.fade = 0; this.trails.reset(); }
        if (e.type === 'scrape') { this.parts.sparks(R.player); this.shake = Math.max(this.shake, .5); } if (!race) continue;
        this.sound.play(e.type); if (e.type === 'count') this.hud.toast(String(e.n), 700); if (e.type === 'go') this.hud.toast('Go', 800); if (e.type === 'miss') this.hud.toast('Gate missed', 1000); if (e.type === 'gate') this.post.flash = .05;
        if (e.type === 'lap') { this.hud.toast(e.lap === R.laps ? 'Final lap' : `Lap ${e.lap}`, 1400); this.hud.text('h-last', `Last lap ${J.fmt(e.time)}`); } if (e.type === 'finish') { this.hud.toast('Finish', 1800); this.done = 2.6; }
      }
      R.events.length = 0;
    }
    results() {
      const R = this.race, id = this.def.id, best = store.get('best', {}), lap = Math.min(...R.lapTimes), rec = !best[id] || lap < best[id]; if (rec) { best[id] = lap; store.set('best', best); }
      const S = R.standings(), place = S.findIndex(s => s.you) + 1; $('r-title').textContent = place === 1 ? 'You won' : `You finished ${['', '1st', '2nd', '3rd', '4th', '5th', '6th'][place]}`; $('r-sub').textContent = `${this.def.name}. Best lap ${J.fmt(lap)}${rec ? ', a new record' : ''}`;
      $('r-body').replaceChildren(...S.map((s, i) => { const tr = document.createElement('tr'); if (s.you) tr.className = 'you'; for (const v of [i + 1, s.name, J.fmt(s.time)]) { const td = document.createElement('td'); td.textContent = v; tr.append(td); } return tr; })); this.mode = 'results'; screen('results'); $('again').focus();
    }

    camera(dt) {
      const c = this.cam, R = this.race, p = R.player;
      if (this.mode === 'attract' || this.mode === 'results') { // slow orbit around a jet in flight
        const j = this.mode === 'attract' ? R.rivals[2] : p, a = this.time * .11 + 2.3, d = 21; this.v.set(j.x + Math.cos(a) * d, j.y + 4.5 + Math.sin(this.time * .17) * 3.2, j.z + Math.sin(a) * d); c.position.copy(this.v); c.up.set(0, 1, 0); c.lookAt(j.x + j.fx * 4, j.y + 2, j.z + j.fz * 4);
        if (innerWidth > 700) c.rotateY(.20); c.fov = 58; this.cq.copy(c.quaternion);
      } else if (!(p.crashed > 0)) {
        this.eu.set(p.pitch * .92 - (this.view === 0 ? .045 : 0), p.yaw, -p.roll * (this.view === 2 ? .95 : .42)); this.tq.setFromEuler(this.eu); if (this.snap) this.cq.copy(this.tq); else this.cq.slerp(this.tq, 1 - Math.exp(-(this.view === 2 ? 22 : 6.5) * dt)); c.quaternion.copy(this.cq);
        const rush = J.clamp((p.speed - 230) / 115, 0, 1), O = [[0, 4.6, 17.5 + rush * 3], [0, 6.5, 28 + rush * 4], [0, 1.35, -3.2]][this.view]; this.v.set(...O).applyQuaternion(this.cq); c.position.set(p.x, p.y, p.z).add(this.v);
        const f = 62 + rush * 17 + (this.view === 2 ? 8 : 0); c.fov = this.snap ? f : J.damp(c.fov, f, 3, dt); this.snap = false; this.post.rush = J.damp(this.post.rush, p.boosting ? 1 : 0, 4, dt);
      }
      const q = calm ? 0 : this.shake * .012 + this.post.rush * .0011; if (q > 0) { const t = this.time; c.rotateX(q * Math.sin(t * 47)); c.rotateY(q * Math.sin(t * 39 + 1)); c.rotateZ(q * .6 * Math.sin(t * 31 + 2)); }
      if (this.mode === 'attract') this.post.rush = 0; const g = Math.max(this.world.heightAt(c.position.x, c.position.z), 0) + 2.6; if (c.position.y < g) c.position.y = g; const lens = c.fov; if (c.aspect < 1.25) c.fov = Math.min(92, 2 * Math.atan(Math.tan(lens * Math.PI / 360) * 1.25 / c.aspect) * 180 / Math.PI); // keep the sides visible in portrait
      c.updateProjectionMatrix(); c.fov = lens; c.updateMatrixWorld(); U.uCam.value.copy(c.position); U.uVP.value.multiplyMatrices(c.projectionMatrix, c.matrixWorldInverse);
    }

    simulate(dt) {
      const R = this.race, n = Math.max(1, Math.ceil(dt * 90)), inp = this.mode === 'race' ? this.input() : { x: 0, y: 0 }, was = R.player.boosting; for (let i = 0; i < n; i++) R.step(inp, dt / n);
      if (R.player.boosting && !was && this.mode === 'race') this.sound.play('boost'); this.time += dt; U.uTime.value = this.time; R.jets.forEach((j, i) => { this.models[i].pose(j, dt); this.flames[i].follow(this.models[i]); }); this.trails.update(R.jets, this.models);
      for (const j of R.jets) if (!(j.crashed > 0) && this.world.heightAt(j.x, j.z) < 0) this.parts.spray(j, dt); this.events(); this.parts.update(dt); this.shake = J.damp(this.shake, 0, 3.2, dt); this.post.fade = Math.min(1, this.post.fade + dt * 3.5); this.post.flash = Math.max(0, this.post.flash - dt * .3);
      if (this.done > 0 && this.mode === 'race') { this.done -= dt; if (this.done <= 0) this.results(); }
    }
    frame(dt) {
      if (this.dirty) this.resize(); const paused = this.mode === 'pause'; if (!paused) this.simulate(dt); this.camera(paused ? 0 : dt); this.gates.update(this.race);
      this.gates.film.visible &&= this.mode !== 'attract'; const hide = this.mode !== 'attract' && this.view === 2; this.models[0].mesh.visible &&= !hide; this.flames[0].mesh.visible &&= !hide;
      this.surf.update(this.cam); this.streaks.update(this.race.player); this.streaks.mesh.visible = this.mode === 'race'; if (this.mode === 'race') { this.hud.update(this.race, this.cam, this.gates.next); this.sound.update(this.race.player, true); } else if (this.mode !== 'pause') this.sound.update(this.race.player, false);
      this.r.info.reset(); this.post.render(this.scene, this.fx, this.cam, dt);
    }
    loop() { let last = performance.now(); const tick = now => { if (this.dead) return; requestAnimationFrame(tick); const ms = now - last; last = now; if (this.busy || document.hidden) return; if (ms < 1500) this.adapt(ms); this.frame(Math.min(.05, Math.max(.001, ms / 1000))); }; requestAnimationFrame(tick); }
  }

  function fail(msg) { screen('load'); $('load-text').textContent = msg; document.querySelector('.bar').style.display = 'none'; }
  try { const g = J.game = new Game(); g.load(g.courseIndex).then(() => { if (!window.FJORD_MANUAL) g.loop(); }).catch(e => { console.error(e); fail(e.message); }); }
  catch (e) { console.error(e); fail(e.message); }
})();
