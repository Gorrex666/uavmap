// The computer's clock is corrected while the page is open: the map goes on following the UAV, and an old
// position is still called STALE (node --test test/test_clock.js).
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');
const read = name => fs.readFileSync(path.join(__dirname, '..', 'static', name), 'utf8');
const src = read('app.js');
function part(start, end) {
  const a = src.indexOf(start), b = src.indexOf(end, a + 1);
  assert.ok(a >= 0 && b > a, start + ' through ' + end);
  return src.slice(a, b);
}
function page() {
  const clock = { wall: 1.8e12, up: 5000 }, timers = [], ran = []; let ids = 0;
  const p = vm.createContext({ performance: { now: () => clock.up }, Date: { now: () => clock.wall }, window: {}, document: {},
    setTimeout: (fn, ms) => { timers.push({ fn, at: clock.up + ms, id: ++ids }); return ids; }, clearTimeout: id => { const i = timers.findIndex(t => t.id === id); if (i >= 0) timers.splice(i, 1); },
    requestAnimationFrame: fn => p.setTimeout(fn, 16), cancelAnimationFrame: id => p.clearTimeout(id), tpanel: { update: () => ran.push('panel') }, uav: null, located: null,
    liveUav: () => ran.push('uav'), liveMap: () => ran.push('map'), liveNext: () => ran.push('next') });
  vm.runInContext(read('panel.js') + ';const TelemetryPanel = window.TelemetryPanel;' + "const STALE_S = 10;"
    + part('const SRC_NAME', '// bearing of the route at a sample') + part('const liveParts', 'const feed = new EventSource')
    + 'Object.assign(globalThis, { problem, ask() { liveAsk(); liveSoon(); }, stamp: TelemetryPanel.stamp });', p);
  p.pass = (ms, wall = ms) => {
    clock.up += ms; clock.wall += wall;
    for (const t of [...timers]) if (t.at <= clock.up && timers.includes(t)) { timers.splice(timers.indexOf(t), 1); t.fn(); }
  };
  return Object.assign(p, { ran });
}
const message = (pos_age, more) => ({ source: 'udp', connected: true, lat: -34.6, lon: -58.4, alt_asl_m: 50, fix: 3, pos_age, link_age: 0, ...more });

test('the map goes on after the clock is set back an hour', () => {
  const p = page();
  p.ask(); p.pass(20);
  assert.deepEqual(p.ran.splice(0).sort(), ['map', 'next', 'panel', 'uav']);
  p.pass(200, -3600000);
  p.ask(); p.pass(150);
  assert.deepEqual(p.ran.splice(0).sort(), ['map', 'next', 'panel', 'uav']);
});

test('an old position is STALE, whatever the clock does', () => {
  for (const jump of [0, -3600000, 3600000]) {
    const p = page(), u = p.stamp(message(0.1));
    p.pass(3000, 3000 + jump);
    assert.equal(p.problem(u), null, `fresh, clock ${jump}`);
    p.pass(9000);
    assert.equal(p.problem(u), 'STALE: no new position for 12 s', `old, clock ${jump}`);
  }
  const p = page();   // a page opened when the position was already old
  assert.match(p.problem(p.stamp(message(40))), /^STALE: no new position for 40 s/);
  assert.equal(p.problem(p.stamp(message(40, { source: 'replay' }))), null);
});
