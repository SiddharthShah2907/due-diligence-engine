// Flight model, rivals and race rules. Pure logic (no rendering, no DOM), stepped at a fixed rate.
'use strict';
(function (root) {
  const J = root.J = root.J || {};
  const clamp = (v, a, b) => Math.min(b, Math.max(a, v));
  const damp = (a, b, k, dt) => b + (a - b) * Math.exp(-k * dt);

  const F = J.FLIGHT = {
    cruise: 230, boost: 345, brake: 145, ceiling: 1500, gateRadius: 85, gateSpacing: 900, laps: 2,
    rollIn: 82, lead: 416, rivals: 5
  };

  const RIVALS = [
    { name: 'Varga', pace: 254, ox: -26, oy: 6 }, { name: 'Okafor', pace: 248, ox: 24, oy: -5 }, { name: 'Lindqvist', pace: 243, ox: -10, oy: -10 },
    { name: 'Sato', pace: 236, ox: 34, oy: 12 }, { name: 'Moreau', pace: 229, ox: -36, oy: -2 }
  ];

  function makeJet(name) {
    return { name, x: 0, y: 0, z: 0, yaw: 0, pitch: 0, roll: 0, speed: F.rollIn, energy: 0.6, boosting: false, braking: false,
      s: 0, alt: 100, low: false, scrape: 0, stall: 0, crashed: 0, finish: 0, fx: 0, fy: 0, fz: -1 };
  }
  function face(j) { const c = Math.cos(j.pitch); j.fx = -Math.sin(j.yaw) * c; j.fy = Math.sin(j.pitch); j.fz = -Math.cos(j.yaw) * c; }

  // One player step. env: {height(x,z), normal(x,z) -> [x,y,z]}. Returns 'crash', 'scrape' or null.
  function stepPlayer(j, inp, env, dt) {
    const x = clamp(inp.x, -1, 1), y = clamp(inp.y, -1, 1);
    if (j.stall > 0) j.stall -= dt;
    if (!inp.boost || j.energy <= 0) j.boosting = false;
    else if (j.energy > 0.08) j.boosting = true;
    j.braking = !!inp.brake && !j.boosting;
    if (j.boosting) j.energy = Math.max(0, j.energy - 0.24 * dt);

    let target = j.boosting ? F.boost : j.braking ? F.brake : F.cruise;
    if (j.stall > 0) target *= 0.72;
    target -= Math.sin(j.pitch) * 34;
    j.speed = damp(j.speed, target, j.boosting ? 1.7 : j.braking ? 1.5 : 0.8, dt);

    j.roll = damp(j.roll, x * 1.28, 4.2, dt);
    const agility = (j.braking ? 1.38 : 1) * (j.boosting ? 0.84 : 1);
    j.yaw -= (Math.sin(j.roll) * 0.86 + x * 0.16) * agility * dt;
    j.pitch += y * 1.05 * agility * dt;
    if (Math.abs(y) < 0.05) j.pitch = damp(j.pitch, 0, 0.7, dt);
    if (j.y > F.ceiling) j.pitch = damp(j.pitch, -0.25, 2.5, dt);
    j.pitch = clamp(j.pitch, -1.05, 1.05);
    face(j);
    j.x += j.fx * j.speed * dt; j.y += j.fy * j.speed * dt; j.z += j.fz * j.speed * dt;

    const land = env.height(j.x, j.z), ground = Math.max(land, 0);
    j.alt = j.y - ground; j.low = j.alt < 48;
    j.energy = Math.min(1, j.energy + (j.boosting ? 0 : j.low ? 0.17 : 0.035) * dt);
    j.scrape = Math.max(0, j.scrape - dt);
    if (j.alt < 3) {
      const n = land > 0 ? env.normal(j.x, j.z) : [0, 1, 0];
      const into = -(j.fx * n[0] + j.fy * n[1] + j.fz * n[2]);
      if (into > 0.42) { j.crashed = 1.6; j.boosting = false; return 'crash'; }
      j.y = ground + 3.2; j.speed *= Math.exp(-1.6 * dt); j.scrape = 0.25;
      // Deflect the flight path along the surface with a small kick away from it.
      let vx = j.fx + n[0] * (into + 0.06), vy = j.fy + n[1] * (into + 0.06), vz = j.fz + n[2] * (into + 0.06);
      const l = Math.hypot(vx, vy, vz); vx /= l; vy /= l; vz /= l;
      j.pitch = clamp(Math.asin(clamp(vy, -1, 1)), -1.05, 1.05);
      if (Math.hypot(vx, vz) > 0.1) j.yaw = Math.atan2(-vx, -vz);
      face(j);
      return 'scrape';
    }
    return null;
  }

  const S = {};
  function poseOnCourse(course, j, s, ox, oy) {
    course.sample(s, S);
    const h = Math.hypot(S.tx, S.tz) || 1;
    j.s = s; j.x = S.x - S.tz / h * ox; j.y = S.y + oy; j.z = S.z + S.tx / h * ox;
    j.yaw = Math.atan2(-S.tx, -S.tz); j.pitch = Math.asin(clamp(S.ty, -1, 1));
    face(j);
    return S.curv;
  }

  class Race {
    constructor(course, env, laps = F.laps) {
      this.course = course; this.env = env; this.laps = laps; this.total = course.length * laps;
      this.gateCount = Math.round(course.length / F.gateSpacing); this.gateStep = course.length / this.gateCount;
      this.player = makeJet('You'); this.rivals = RIVALS.map(r => Object.assign(makeJet(r.name), r, { phase: r.ox }));
      this.jets = [this.player, ...this.rivals];
      this.events = []; this.t = -3.6; this.nextGate = 1; this.lapStart = 0; this.lapTimes = []; this.state = 'countdown';
      this.offset = [7, -4]; this.off = 0; this.wrong = 0; this.autopilot = false;
      this.place();
    }
    emit(type, data) { this.events.push(Object.assign({ type }, data)); }
    place() { // rolling start in formation
      const back = this.t * F.rollIn;
      poseOnCourse(this.course, this.player, back, this.offset[0], this.offset[1]);
      this.player.speed = F.rollIn;
      this.rivals.forEach((r, i) => {
        r.speed = F.rollIn; const k = poseOnCourse(this.course, r, back + 34 + i * 26, r.ox, r.oy);
        r.roll = clamp(k * 500, -1, 1);
      });
    }
    gateS(i) { return i * this.gateStep; }
    get lap() { return clamp(Math.floor(this.player.s / this.course.length) + 1, 1, this.laps); }
    get place_() { return 1 + this.rivals.filter(r => r.finish ? (!this.player.finish || r.finish < this.player.finish) : r.s > this.player.s && !this.player.finish).length; }

    respawn() {
      const p = this.player, g = Math.max(0, this.gateS(this.nextGate - 1)) + 20;
      poseOnCourse(this.course, p, Math.max(g, 0), 0, 0);
      p.roll = 0; p.speed = 190; p.crashed = 0; p.energy = Math.max(p.energy, 0.35); this.off = 0; this.wrong = 0;
      this.emit('respawn');
    }

    step(inp, dt) {
      const before = this.t; this.t += dt;
      if (this.state === 'countdown') {
        this.place();
        const a = Math.ceil(-before), b = Math.ceil(-this.t);
        if (a !== b && b > 0 && b <= 3) this.emit('count', { n: b });
        if (this.t >= 0) { this.t = 0; this.state = 'racing'; this.emit('go'); }
        return;
      }
      this.stepRivals(dt);
      const p = this.player;
      if (p.crashed > 0) { p.crashed -= dt; if (p.crashed <= 0) this.respawn(); return; }
      if (this.autopilot || p.finish) inp = this.pilot(p);
      const hit = stepPlayer(p, inp, this.env, dt);
      if (hit === 'crash') { this.emit('crash', { x: p.x, y: p.y, z: p.z }); return; }
      if (hit === 'scrape') this.emit('scrape');
      this.bump(dt);

      const was = p.s, near = this.course.project(p.x, p.y, p.z, p.s);
      p.s = near.s;
      if (p.finish) return;
      this.course.sample(p.s, S);
      const along = p.fx * S.tx + p.fy * S.ty + p.fz * S.tz;
      this.wrong = along < -0.25 ? this.wrong + dt : 0;
      this.off = near.dist > 950 ? this.off + dt : 0;
      if (this.off > 3 || this.wrong > 6) { this.respawn(); return; }
      this.checkGates(was, near);
    }

    checkGates(was, near) {
      const p = this.player;
      while (p.s >= this.gateS(this.nextGate)) {
        const g = this.gateS(this.nextGate); this.course.sample(g, S);
        // Distance from the gate centre where the flight path crossed the gate plane.
        const back = (p.x - S.x) * S.tx + (p.y - S.y) * S.ty + (p.z - S.z) * S.tz;
        const k = p.fx * S.tx + p.fy * S.ty + p.fz * S.tz, t = Math.abs(k) > 0.2 ? back / k : 0;
        const d = Math.hypot(p.x - p.fx * t - S.x, p.y - p.fy * t - S.y, p.z - p.fz * t - S.z);
        const index = this.nextGate++;
        if (d <= F.gateRadius) { p.energy = Math.min(1, p.energy + 0.14); this.emit('gate', { index }); }
        else { p.energy = 0; p.stall = 1.6; this.emit('miss', { index }); }
        if (index % this.gateCount === 0) {
          const lt = this.t - this.lapStart; this.lapStart = this.t; this.lapTimes.push(lt);
          if (index >= this.laps * this.gateCount) { p.finish = this.t; this.state = 'finished'; this.emit('finish', { place: this.place_ }); return; }
          this.emit('lap', { time: lt, lap: this.lapTimes.length + 1 });
        }
      }
    }

    pilot(p) { // steers any jet along the racing line; used after the finish and for the title screen
      this.course.sample(p.s + p.speed * 1.5, S);
      const dx = S.x - p.x, dy = S.y - p.y, dz = S.z - p.z, h = Math.hypot(dx, dz);
      let e = Math.atan2(-dx, -dz) - p.yaw; e = Math.atan2(Math.sin(e), Math.cos(e));
      return { x: clamp(-e * 2.6, -1, 1), y: clamp((Math.atan2(dy, h) - p.pitch) * 3, -1, 1), boost: false, brake: Math.abs(e) > 0.75 };
    }

    stepRivals(dt) {
      const p = this.player;
      for (const r of this.rivals) {
        this.course.sample(r.s + 160, S);
        const bend = Math.abs(S.curv), lead = r.s - p.s;
        const rubber = this.state === 'racing' ? clamp(-lead / 9000, -0.10, 0.10) : 0;
        r.boosting = bend < 0.0006 && Math.sin(this.t * 0.35 + r.phase) > 0.25;
        const target = r.pace * (1 + rubber) * (r.boosting ? 1.13 : 1) * (1 - clamp(bend * 70, 0, 0.13));
        r.speed = damp(r.speed, target, 0.7, dt);
        const s = r.s + r.speed * dt;
        const ox = r.ox * (0.75 + 0.45 * Math.sin(this.t * 0.23 + r.phase)), oy = r.oy + 7 * Math.sin(this.t * 0.31 + r.phase * 2);
        const k = poseOnCourse(this.course, r, s, ox, oy);
        r.roll = damp(r.roll, clamp(k * 620, -1.3, 1.3), 2.5, dt);
        const g = Math.max(0, this.env.height(r.x, r.z)); r.alt = r.y - g; r.low = r.alt < 40;
        if (r.alt < 14) { r.y = g + 14; r.alt = 14; }
        if (!r.finish && r.s >= this.total) r.finish = this.t;
      }
    }

    bump(dt) { // gentle separation so jets do not fly through each other
      const p = this.player;
      for (const r of this.rivals) {
        const dx = p.x - r.x, dy = p.y - r.y, dz = p.z - r.z, d = Math.hypot(dx, dy, dz);
        if (d < 13 && d > 0.01) { const k = (13 - d) * 5 * dt / d; p.x += dx * k; p.y += dy * k; p.z += dz * k; }
      }
    }

    standings() { // rivals still flying are placed by projected finish time
      return this.jets.map(j => ({ name: j.name, you: j === this.player, time: j.finish || this.t + (this.total - j.s) / Math.max(j.pace || 200, 1) }))
        .sort((a, b) => a.time - b.time);
    }
  }

  Object.assign(J, { Race, makeJet, stepPlayer, poseOnCourse, clamp, damp, faceJet: face });
  if (typeof module !== 'undefined') module.exports = J;
})(typeof window !== 'undefined' ? window : globalThis);
