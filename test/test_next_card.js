// The next-waypoint card: A on (automatic) goes on to the next waypoint once one is reached, A off
// (manual) stays on the chosen one. The real browser code, with a UAV flown along a straight route.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');
const src = fs.readFileSync(path.join(__dirname, '..', 'static', 'app.js'), 'utf8');
function part(start, end) {
  const a = src.indexOf(start), b = src.indexOf(end, a + 1);
  assert.ok(a >= 0 && b > a, start + ' through ' + end);
  return src.slice(a, b);
}
const M1 = 1 / 111320;   // one metre in degrees (on the equator)
const at = (x, y = 0) => ({ lat: y * M1, lon: x * M1 });
// waypoints every 300 m along a line; home at the first
function mission(n = 5, flags = {}) {
  const wps = Array.from({ length: n }, (_, i) => ({ ...at(300 * i), alt: 50, asl: 50 }));
  const pts = [];
  for (let d = 0; d <= 300 * (n - 1); d += 10) pts.push({ ...at(d), d, leg: Math.min(n - 2, Math.floor(d / 300)) });
  return { wps, pts, homePt: at(-500), ...flags };
}
function card(M) {
  const els = {}, noop = () => {};
  const $ = id => els[id] ??= { style: {}, classList: { toggle: noop }, innerHTML: '', dist: {}, querySelector() { return this.dist; } };
  const p = vm.createContext({
    $, M, EDIT: null, uav: null, problem: () => null, localStorage: { getItem: () => null, setItem: noop }, uavTurn: 0,
    map: { distance: ([a, b], [c, d]) => Math.hypot(a - c, b - d) / M1 },
    wpNumber: i => (p.M.wps[i]?.wp_index ?? i) + 1, live: () => p.fly(), setTarget: t => { p.setT(t); },
  });
  vm.runInContext(part('let nextIdx = 0', "$('scopeon').checked") + part("$('nextwp').onpointerdown", '// ---- target placed by hand')
    + `;Object.assign(globalThis, { showNext, shiftPin, pinWp, unpin, setT: t => { target = t; },
       state: () => ({ autoNext, pinIdx, nextIdx, scopeIdx }) });`, p);
  p.x = 0; p.y = 0; p.forward = true;
  p.fly = (x = p.x, y = p.y) => {   // the UAV is here: route matching within 60 m of the line, as live() gives it
    Object.assign(p, { x, y }); p.uav = at(x, y);
    const total = p.M.pts.at(-1).d, d = Math.max(0, Math.min(total, x));
    const best = Math.abs(y) < 60 && x > -30 && x < total + 30 ? { d, forward: p.forward, p: p.M.pts.find(q => q.d >= d) } : null;
    p.showNext(p.uav, best, false);
  };
  p.to = (x, y = 0) => { const n = Math.ceil(Math.abs(x - p.x) / 5) || 1, x0 = p.x; for (let k = 1; k <= n; k++) p.fly(x0 + (x - x0) * k / n, y); };
  p.shows = () => /→ ([^<]*)</.exec($('nextwp').innerHTML)[1];
  p.far = () => $('nextwp').dist.textContent;   // written by itself: it changes at every position, the card does not
  p.note = () => /<small>([^<]*)</.exec($('nextwp').innerHTML)[1];
  p.zoomed = () => /class="scope"/.test($('nextwp').innerHTML);
  p.orange = () => /class="nauto on"/.test($('nextwp').innerHTML);
  p.press = c => $('nextwp').onpointerdown({ button: 0, preventDefault: noop,
    target: { closest: s => (s === 'button' ? { classList: { contains: k => k === c } } : null) } });
  p.fly(10);
  return p;
}

test('automatic: A is there and orange, the card goes from waypoint to waypoint', () => {
  const p = card(mission());
  assert.equal(p.shows(), 'WP2'); assert.ok(p.orange()); assert.equal(p.far(), '280 m');
  const card1 = p.$('nextwp').innerHTML;
  p.to(100); assert.equal(p.far(), '190 m'); assert.equal(p.$('nextwp').innerHTML, card1);
  p.to(280); assert.equal(p.shows(), 'WP2'); assert.ok(p.zoomed());
  p.to(315); assert.equal(p.shows(), 'WP2');               // it stays a moment after the waypoint (25 m)
  p.to(340); assert.equal(p.shows(), 'WP3'); assert.ok(p.orange());
});

test('manual: the card and the zoomed view stay on the chosen waypoint, whatever the UAV does', () => {
  const p = card(mission());
  p.press('nnext');                                         // from WP2
  assert.equal(p.shows(), 'WP3'); assert.ok(!p.orange()); assert.equal(p.note(), 'manual');
  p.to(590); assert.equal(p.shows(), 'WP3'); assert.ok(p.zoomed());
  p.to(630); assert.equal(p.shows(), 'WP3'); assert.ok(p.zoomed());   // reached and left: still on it
  p.to(900); assert.equal(p.shows(), 'WP3'); assert.ok(!p.zoomed()); assert.ok(/class="nauto"/.test(p.$('nextwp').innerHTML));
  p.to(1200); p.to(600); assert.equal(p.shows(), 'WP3'); assert.ok(p.zoomed());   // back over it
});

test('A pressed again: on to the next waypoint', () => {
  const p = card(mission());
  p.press('nnext'); p.to(700); assert.equal(p.shows(), 'WP3');
  p.press('nauto'); assert.ok(p.orange()); assert.equal(p.shows(), 'WP4');   // WP3 was reached long ago
  p.to(950); assert.equal(p.shows(), 'WP5');
  p.press('nauto'); assert.ok(!p.orange());                 // manual on the one shown
  p.to(1200); p.to(1225); assert.equal(p.shows(), 'WP5');
});

test('A on with a waypoint ahead: first that one, then the next', () => {
  const p = card(mission());
  p.press('nnext'); p.press('nnext'); assert.equal(p.shows(), 'WP4');
  p.press('nauto'); assert.ok(p.orange()); assert.equal(p.shows(), 'WP4'); assert.equal(p.note(), 'until it is reached');
  p.to(890); assert.equal(p.shows(), 'WP4');
  p.to(940); assert.equal(p.shows(), 'WP5'); assert.equal(p.state().pinIdx, null);
});

test('A on: a waypoint passed at a distance does not hold the card for ever', () => {
  const p = card(mission());
  p.press('nnext'); p.press('nauto'); assert.equal(p.shows(), 'WP3');
  p.to(550, 40); assert.equal(p.shows(), 'WP3');            // 40 m beside the line: never within 15 m
  p.to(700, 40); assert.equal(p.shows(), 'WP4');
});

test('A on, off the route: the order of the route', () => {
  const p = card(mission());
  p.press('nnext'); p.press('nauto');                       // WP3, flown to from the side
  for (const y of [400, 200, 100, 70]) p.fly(600, y);
  assert.equal(p.shows(), 'WP3');
  p.M.wps[2] = { ...p.M.wps[2], ...at(600, 200) };          // the waypoint itself is off the matched line
  p.fly(600, 205); p.fly(600, 240);
  assert.equal(p.shows(), 'WP4');
});

test('after the last waypoint comes Home, and manual stays there too', () => {
  const p = card(mission(3));
  p.to(600); p.to(640);
  assert.equal(p.shows(), 'Home');
  p.press('nauto'); assert.ok(!p.orange()); assert.equal(p.shows(), 'Home'); assert.equal(p.note(), 'manual');
  p.to(300); assert.equal(p.shows(), 'Home');
  p.press('nprev'); assert.equal(p.shows(), 'WP3');
});

test('A on after the mission was flown to its end in manual: Home; a waypoint flown to after that: the next one', () => {
  const p = card(mission());
  p.press('nnext'); p.to(1200); p.fly(1200, 200);
  assert.equal(p.shows(), 'WP3');
  p.press('nauto'); assert.equal(p.shows(), 'Home');
  p.press('nprev'); p.press('nprev'); p.press('nprev'); p.press('nprev'); assert.equal(p.shows(), 'WP2');
  p.press('nauto'); assert.equal(p.shows(), 'WP2');
  for (const y of [200, 60, 10, 0, 10, 60, 200]) p.fly(300, y);
  assert.equal(p.shows(), 'WP3');
});

test('the chosen waypoint keeps the card when others are added or deleted', () => {
  const p = card(mission());
  const edit = (op, wps) => {   // as editOp() does it, then the new check
    p.shiftPin(op, wps.length); p.EDIT = { wps }; p.fly();
    const during = p.shows();
    const m = mission(wps.length); m.wps = wps; m._sameFile = true; m._sameWps = wps.length === p.M.wps.length;
    p.EDIT = null; p.M = m; p.fly();
    assert.equal(p.shows(), during);
    return during;
  };
  p.press('nnext');                                         // WP3
  const own = p.M.wps[2];
  let w = [...p.M.wps]; w.splice(1, 0, { ...at(150), alt: 50 });
  assert.equal(edit({ op: 'insert', index: 1, where: 'before' }, w), 'WP4');
  assert.equal(p.M.wps[p.state().pinIdx], own);
  w = [...p.M.wps, { ...at(1500), alt: 50 }];
  assert.equal(edit({ op: 'add' }, w), 'WP4');
  w = p.M.wps.slice(1);
  assert.equal(edit({ op: 'delete', index: 0 }, w), 'WP3');
  assert.equal(p.M.wps[p.state().pinIdx], own);
  w = p.M.wps.filter(x => x !== own);
  assert.equal(edit({ op: 'delete', index: 2 }, w), 'WP3'); // deleted: the one in its place
  assert.ok(!p.state().autoNext);
});

test('the same on a route with a JUMP: waypoints come again, the number in the file counts', () => {
  const lap = (file, order) => { const m = mission(order.length); m.wps = order.map(i => ({ ...file[i], wp_index: i })); m.edit_wps = file; return m; };
  const file = [0, 1, 2].map(i => ({ ...at(300 * i), alt: 50 }));
  const p = card(lap(file, [0, 1, 2, 0, 1, 2]));
  p.press('nnext'); assert.equal(p.shows(), 'WP3');
  const more = [{ ...at(-50), alt: 50 }, ...file];
  p.shiftPin({ op: 'insert', index: 0, where: 'before' }, 4); p.EDIT = { wps: more }; p.fly();
  assert.equal(p.shows(), 'WP3');                           // the old route until the new check is in
  p.EDIT = null; p.M = Object.assign(lap(more, [0, 1, 2, 3, 0, 1, 2, 3]), { _sameFile: true }); p.fly();
  assert.equal(p.shows(), 'WP4'); assert.equal(p.M.wps[p.state().pinIdx].lon, file[2].lon);
});

test('a waypoint dropped on the UAV is held only until it is reached and left (automatic)', () => {
  const p = card(mission());
  p.to(150);
  p.M.wps[1] = { ...at(152), alt: 50 }; p.pinWp(1, true); p.fly();
  assert.equal(p.shows(), 'WP2'); assert.ok(p.orange());    // not taken as passed at once
  p.to(160); assert.equal(p.shows(), 'WP2');
  p.to(400); assert.equal(p.shows(), 'WP3');
});

test('a target placed by hand is shown as before; the chosen waypoint comes back after it', () => {
  const p = card(mission());
  p.press('nnext');
  p.setT(at(100, 100)); p.fly();
  assert.equal(p.shows(), 'Target'); assert.ok(!/nauto|nprev/.test(p.$('nextwp').innerHTML)); assert.ok(/ntgtdel/.test(p.$('nextwp').innerHTML));
  p.press('ntgtdel'); p.fly();
  assert.equal(p.shows(), 'WP3'); assert.ok(!p.orange());
});

test('a new mission in manual starts on WP1 and stays there', () => {
  const p = card(mission());
  p.press('nauto'); p.unpin(); p.M = mission(4); p.fly(20);
  assert.equal(p.shows(), 'WP1'); p.to(400); assert.equal(p.shows(), 'WP1'); assert.ok(!p.orange());
});
