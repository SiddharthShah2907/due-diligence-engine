// Course definitions and arc-length course sampling. No rendering here, so Node tests can load it.
'use strict';
(function (root) {
  const J = root.J = root.J || {};

  // Points are [x, z, altitude]. Low altitude = sea-level fjord, high altitude = mountain pass:
  // the terrain bake carves a flyable valley under whatever line is drawn here.
  J.COURSES = [
    {
      id: 'skerry', name: 'Skerry Loop', blurb: 'Golden hour. Wide fjords, one long pass.',
      seed: 11.0, peak: 1250, snow: 700, sunAz: 232, sunEl: 13, haze: 5.0,
      cloud: [1050, 1800, 0.50, 1.0], key: 1.0,
      grade: { lift: [-0.004, 0.0, 0.008], gain: [1.05, 1.0, 0.94], shadows: [0.93, 1.0, 1.08], sat: 1.12, contrast: 1.07 },
      points: [[-3900, 2500, 70], [-3500, 900, 60], [-3900, -900, 80], [-3000, -2500, 160], [-1500, -3600, 330], [100, -3100, 430],
        [900, -1900, 260], [2200, -2300, 100], [3500, -3300, 70], [4200, -1900, 70], [3600, -300, 140], [2300, 500, 260], [2700, 1900, 200],
        [3700, 3100, 80], [2300, 4000, 60], [900, 3000, 90], [200, 1500, 220], [-1000, 900, 260], [-1700, 2100, 150], [-2500, 3500, 80]]
    },
    {
      id: 'glacier', name: 'Glacier Teeth', blurb: 'Clear noon. High passes, hard climbs.',
      seed: 47.0, peak: 1480, snow: 330, sunAz: 140, sunEl: 40, haze: 2.4,
      cloud: [1250, 1950, 0.46, 0.9], key: 0.82,
      grade: { lift: [-0.004, 0.0, 0.006], gain: [0.99, 1.0, 1.03], shadows: [0.94, 1.0, 1.08], sat: 1.12, contrast: 1.10 },
      points: [[-3700, -2800, 80], [-2200, -3700, 210], [-500, -3300, 470], [700, -4100, 380], [2300, -3700, 130], [3800, -2700, 80],
        [3200, -1200, 260], [1500, -1300, 560], [100, -500, 620], [1100, 700, 420], [2900, 500, 170], [4100, 1700, 70], [3300, 3300, 90],
        [1600, 3900, 280], [300, 2700, 520], [-1200, 3300, 360], [-2800, 3900, 110], [-4100, 2700, 70], [-3100, 1300, 240], [-2300, -200, 380], [-3600, -1200, 180]]
    },
    {
      id: 'ember', name: 'Ember Sound', blurb: 'Last light. Low, narrow and fast.',
      seed: 83.0, peak: 1120, snow: 900, sunAz: 200, sunEl: 5.5, haze: 6.5,
      cloud: [980, 1650, 0.49, 1.0], key: 1.05,
      grade: { lift: [0.002, -0.002, 0.010], gain: [1.07, 0.98, 0.97], shadows: [0.94, 0.97, 1.10], sat: 1.14, contrast: 1.06 },
      points: [[3900, 2100, 60], [2500, 2900, 60], [1400, 4100, 80], [-300, 3700, 70], [-900, 2300, 60], [-2300, 1700, 100], [-3700, 2700, 70],
        [-4300, 1100, 60], [-3300, -200, 120], [-3900, -1700, 80], [-3100, -3300, 60], [-1500, -3000, 130], [-700, -1500, 240], [700, -1000, 180],
        [1300, -2500, 80], [2700, -3700, 60], [4000, -2700, 60], [3200, -1300, 90], [2700, 100, 150], [4000, 800, 80]]
    }
  ];

  const wrap = (v, n) => ((v % n) + n) % n;

  function catmull(p, t) { // uniform closed Catmull-Rom over [x,y,z] points
    const n = p.length, i = Math.floor(t), f = t - i;
    const a = p[wrap(i - 1, n)], b = p[wrap(i, n)], c = p[wrap(i + 1, n)], d = p[wrap(i + 2, n)], o = [0, 0, 0];
    for (let k = 0; k < 3; k++) {
      o[k] = 0.5 * (2 * b[k] + (c[k] - a[k]) * f + (2 * a[k] - 5 * b[k] + 4 * c[k] - d[k]) * f * f + (3 * b[k] - a[k] - 3 * c[k] + d[k]) * f * f * f);
    }
    return o;
  }

  class Course {
    constructor(def, count = 1024) {
      this.def = def; this.n = count;
      const ctrl = def.points.map(p => [p[0], p[2], p[1]]);
      const fine = [], M = 6000; let len = 0; const cum = [0];
      for (let i = 0; i <= M; i++) {
        fine.push(catmull(ctrl, i / M * ctrl.length));
        if (i) { const a = fine[i - 1], b = fine[i]; len += Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2]); cum.push(len); }
      }
      this.pos = new Float32Array(count * 3);
      for (let i = 0, j = 0; i < count; i++) {
        const s = i / count * len;
        while (cum[j + 1] < s) j++;
        const f = (s - cum[j]) / (cum[j + 1] - cum[j] || 1);
        for (let k = 0; k < 3; k++) this.pos[i * 3 + k] = fine[j][k] + (fine[j + 1][k] - fine[j][k]) * f;
      }
      this.finish();
    }

    finish() { // tangents, curvature and length from positions
      const n = this.n, P = this.pos; let len = 0;
      this.tan = new Float32Array(n * 3); this.curv = new Float32Array(n);
      for (let i = 0; i < n; i++) {
        const a = wrap(i - 1, n) * 3, b = wrap(i + 1, n) * 3, c = i * 3;
        const x = P[b] - P[a], y = P[b + 1] - P[a + 1], z = P[b + 2] - P[a + 2], l = Math.hypot(x, y, z);
        this.tan.set([x / l, y / l, z / l], c);
        len += Math.hypot(P[b] - P[c], P[b + 1] - P[c + 1], P[b + 2] - P[c + 2]);
      }
      this.length = len; const ds = len / n;
      for (let i = 0; i < n; i++) { // signed horizontal curvature, positive = right turn
        const a = wrap(i - 4, n) * 3, b = wrap(i + 4, n) * 3, T = this.tan;
        this.curv[i] = (T[a] * T[b + 2] - T[a + 2] * T[b]) / (8 * ds);
      }
    }

    // Raise the line wherever it is closer than `clear` metres to the ground, then smooth it.
    liftAbove(heightAt, clear) {
      const n = this.n, P = this.pos, need = new Float32Array(n);
      for (let i = 0; i < n; i++) {
        let g = 0; const c = i * 3, tx = this.tan[c], tz = this.tan[c + 2];
        for (const o of [-35, 0, 35]) g = Math.max(g, heightAt(P[c] - tz * o, P[c + 2] + tx * o));
        need[i] = Math.max(P[c + 1], g + clear);
      }
      const W = 24; let y = new Float32Array(n);
      for (let i = 0; i < n; i++) { let m = 0; for (let k = -W; k <= W; k++) m = Math.max(m, need[wrap(i + k, n)] - Math.abs(k) * 5); y[i] = m; }
      for (let pass = 0; pass < 3; pass++) {
        const q = new Float32Array(n);
        for (let i = 0; i < n; i++) { let s = 0; for (let k = -8; k <= 8; k++) s += y[wrap(i + k, n)]; q[i] = s / 17; }
        y = q;
      }
      for (let i = 0; i < n; i++) P[i * 3 + 1] = Math.max(y[i], 45);
      this.finish();
    }

    sample(s, out) {
      const n = this.n, u = wrap(s, this.length) / this.length * n, i = Math.floor(u) % n, j = (i + 1) % n, f = u - Math.floor(u);
      const P = this.pos, T = this.tan, L = (A, k) => A[i * 3 + k] + (A[j * 3 + k] - A[i * 3 + k]) * f;
      out.x = L(P, 0); out.y = L(P, 1); out.z = L(P, 2);
      out.tx = L(T, 0); out.ty = L(T, 1); out.tz = L(T, 2);
      out.curv = this.curv[i] + (this.curv[j] - this.curv[i]) * f;
      return out;
    }

    // Track total progress from a previous value: search only nearby so crossing legs cannot steal it.
    project(x, y, z, prev) {
      const n = this.n, ds = this.length / n, P = this.pos, base = Math.floor(prev / ds);
      let best = 1e18, bi = base;
      for (let k = -30; k <= 40; k++) {
        const c = wrap(base + k, n) * 3, d = (P[c] - x) ** 2 + (P[c + 1] - y) ** 2 + (P[c + 2] - z) ** 2;
        if (d < best) { best = d; bi = base + k; }
      }
      const c = wrap(bi, n) * 3, T = this.tan;
      const along = (x - P[c]) * T[c] + (y - P[c + 1]) * T[c + 1] + (z - P[c + 2]) * T[c + 2];
      return { s: bi * ds + Math.max(-ds, Math.min(ds, along)), dist: Math.sqrt(best) };
    }
  }
  J.Course = Course;
  if (typeof module !== 'undefined') module.exports = J;
})(typeof window !== 'undefined' ? window : globalThis);
