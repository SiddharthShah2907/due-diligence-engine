// node --test jet-racer/tests/
const test = require('node:test'), assert = require('node:assert');
require('../js/course.js'); const J = require('../js/flight.js');
const flat = { height: () => -50, normal: () => [0, 1, 0] };
const idle = { x: 0, y: 0, boost: false, brake: false };
const air = () => Object.assign(J.makeJet('t'), { y: 300, speed: 230 });

for (const def of J.COURSES) test(`${def.id}: smooth, flyable, does not cross itself`, () => {
  const c = new J.Course(def), n = c.n;
  assert.ok(c.length > 15000 && c.length < 40000, 'length ' + c.length);
  let k = 0; for (const v of c.curv) k = Math.max(k, Math.abs(v));
  assert.ok(1 / k > 200, `tightest radius ${(1 / k).toFixed(0)} m`);
  let gap = 1e9;
  for (let i = 0; i < n; i += 4) for (let j = 0; j < n; j += 4) {
    const a = Math.abs(i - j), sep = Math.min(a, n - a) * c.length / n; if (sep < 2200) continue;
    gap = Math.min(gap, Math.hypot(c.pos[i * 3] - c.pos[j * 3], c.pos[i * 3 + 2] - c.pos[j * 3 + 2]));
  }
  assert.ok(gap > 700, `legs only ${gap.toFixed(0)} m apart`);
});
test('steering right turns right and pulling up climbs', () => {
  const j = air(); for (let i = 0; i < 60; i++) J.stepPlayer(j, { ...idle, x: 1, y: 1 }, flat, 1 / 60);
  assert.ok(j.fx > 0.2 && j.y > 320 && j.roll > 0.5);
});
test('boost is faster and drains; flying low recharges faster', () => {
  const a = air(), b = air(); a.energy = b.energy = 1;
  for (let i = 0; i < 120; i++) { J.stepPlayer(a, { ...idle, boost: true }, flat, 1 / 60); J.stepPlayer(b, idle, flat, 1 / 60); }
  assert.ok(a.speed > b.speed + 60 && a.energy < 0.6);
  const lo = air(), hi = air(); lo.y = 25; lo.energy = hi.energy = 0;
  for (let i = 0; i < 60; i++) { J.stepPlayer(lo, idle, flat, 1 / 60); J.stepPlayer(hi, idle, flat, 1 / 60); }
  assert.ok(lo.energy > hi.energy * 3);
});
test('shallow contact scrapes, a dive crashes', () => {
  const a = air(); a.y = 4; a.pitch = -0.15; let r; for (let i = 0; i < 30 && !r; i++) r = J.stepPlayer(a, idle, flat, 1 / 60);
  assert.equal(r, 'scrape');
  const b = air(); b.y = 40; b.pitch = -0.9; r = null; for (let i = 0; i < 60 && !r; i++) r = J.stepPlayer(b, { ...idle, y: -1 }, flat, 1 / 60);
  assert.equal(r, 'crash');
});
for (const def of J.COURSES) test(`${def.id}: autopilot flies a full race through the gates`, () => {
  const r = new J.Race(new J.Course(def), flat); r.autopilot = true; let gates = 0, miss = 0;
  for (let i = 0; i < 60 * 600 && !r.player.finish; i++) { r.step(idle, 1 / 60); for (const e of r.events) { if (e.type === 'gate') gates++; if (e.type === 'miss') miss++; } r.events.length = 0; }
  assert.ok(r.player.finish > 60, 'did not finish'); assert.equal(miss, 0); assert.equal(gates, r.gateCount * r.laps);
  assert.equal(r.lapTimes.length, r.laps); assert.equal(r.standings().length, 6);
});
test('cruising without boost does not win; good boost use does', () => {
  const fly = boost => { const r = new J.Race(new J.Course(J.COURSES[0]), flat); r.autopilot = true; const pilot = r.pilot.bind(r);
    r.pilot = p => { const i = pilot(p); i.boost = boost && Math.abs(i.x) < 0.45 && (p.boosting || p.energy > 0.5); if (boost && !p.finish) p.energy = Math.min(1, p.energy + 0.05 / 60); return i; };
    while (!r.player.finish) r.step(idle, 1 / 60); return r.standings().findIndex(s => s.you) + 1; };
  const lazy = fly(false), quick = fly(true); assert.ok(lazy >= 4, 'cruise placed ' + lazy); assert.ok(quick <= 2, 'boost placed ' + quick);
});
test('missing a gate drains boost; a crash respawns on course', () => {
  const r = new J.Race(new J.Course(J.COURSES[0]), flat); while (r.state === 'countdown') r.step(idle, 1 / 60);
  r.autopilot = true; while (r.player.s < r.gateStep - 60) r.step(idle, 1 / 60);
  r.player.y += 250; r.player.energy = 1; r.events.length = 0;
  for (let i = 0; i < 60; i++) r.step(idle, 1 / 60);
  assert.ok(r.events.some(e => e.type === 'miss') && r.player.energy < 0.2);
  r.player.crashed = 0.1; for (let i = 0; i < 20; i++) r.step(idle, 1 / 60);
  assert.ok(r.events.some(e => e.type === 'respawn') && r.player.speed > 150);
});
