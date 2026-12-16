// The height label at the mouse: never the height of another place. The real browser code with a
// slow server and a moving mouse.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');
const src = fs.readFileSync(path.join(__dirname, '..', 'static', 'app.js'), 'utf8');
const a = src.indexOf('// hover over the map: height of the building'), b = src.indexOf('// Middle click: roof height (city data) and');
assert.ok(a > 0 && b > a);

// x < 100: city data, height = x; 100-200: Open Buildings from Earth Engine; over 200: nothing
function page({ cityMs = 5, eeMs = 900 } = {}) {
  let now = 0, n = 0;
  const timers = new Map(), on = {}, asked = [], els = {}, shown = [];
  const $ = id => els[id] ??= { style: {}, offsetWidth: 10, hidden: true, checked: false, addEventListener() {} };
  const setTimeout = (f, ms) => { timers.set(++n, { at: now + ms, f }); return n; };
  const p = vm.createContext({
    $, setTimeout, clearTimeout: id => timers.delete(id), performance: { now: () => now }, innerWidth: 2000,
    map: { on: (e, f) => { on[e] = f; }, getZoom: () => 20, hasLayer: () => true }, areaList: [], hasCity: true, cityLayer: {},
    cityCells: null, cityCell: 1, buildingOrder: ['city', 'openbuildings'], buildingLayers: { openbuildings: {} },
    buildingText: r => r.h === null ? 'no building' : `roof ${r.asl}`,
    request: url => new Promise(done => {
      const x = +/lon=([\d.]+)/.exec(url)[1], city = url.includes('city_at');
      asked.push({ x, city, at: now, url });
      setTimeout(() => done(city ? { h: 1, asl: x, ground: 0 } : { asl: x, ground: null, src: 'ee' }), city ? cityMs : eeMs);
    }),
  });
  vm.runInContext(src.slice(a, b) + ';globalThis.stop = () => {};', p);
  p.roofSources = ll => ({ city: ll.lng < 100, ob: ll.lng >= 100 && ll.lng < 200 });
  const run = async ms => {
    const end = now + ms;
    for (;;) {
      await new Promise(r => setImmediate(r));
      const next = [...timers].filter(([, t]) => t.at <= end).sort((x, y) => x[1].at - y[1].at)[0];
      if (!next) break;
      timers.delete(next[0]); now = Math.max(now, next[1].at); next[1].f();
    }
    now = end;
  };
  const move = (x, buttons = 0) => on.mousemove({ latlng: { lat: 0, lng: x }, originalEvent: { clientX: x, clientY: 0, buttons } });
  const text = () => $('maptip').style.display === 'none' ? null : $('maptip').textContent;
  return { $, p, run, move, text, asked };
}

test('the height follows a mouse that never stops, and ends with the place where it stopped', async () => {
  const t = page();
  for (let x = 10; x <= 60; x++) {
    t.move(x); await t.run(16);
    if (x > 14) assert.ok(x - +t.text().split(' ')[1] <= 4, `${t.text()} at ${x}`);   // at most about 50 ms old
  }
  await t.run(100);
  assert.equal(t.text(), 'roof 60');
  assert.ok(t.asked.length < 25, t.asked.length + ' questions');      // not one per mouse event
  assert.match(t.asked[0].url, /near=0\.149/);                        // one pixel at zoom 20
});

test('a slow computer: no old height at a new place', async () => {
  const t = page({ cityMs: 600 });
  t.move(10); await t.run(700); assert.equal(t.text(), 'roof 10');
  t.move(50); await t.run(300); assert.equal(t.text(), '…');
  await t.run(1500); assert.equal(t.text(), 'roof 50');
});

test('Earth Engine: asked when the mouse rests, and its answer is never shown elsewhere', async () => {
  const t = page();
  for (let x = 110; x < 120; x++) { t.move(x); await t.run(50); }
  assert.equal(t.asked.length, 0); assert.equal(t.text(), 'Open Buildings: …');
  await t.run(400); assert.equal(t.asked.length, 1);
  t.move(20); await t.run(60);                                        // to the city before it answers
  assert.equal(t.text(), 'roof 20');
  await t.run(2000); assert.equal(t.text(), 'roof 20');
  t.move(130); await t.run(1500); assert.match(t.text(), /^roof 130\.0 m ASL \(Open Buildings/);
  t.move(130.000001); assert.match(t.text(), /^roof 130/);            // the same spot: kept
  t.move(140); assert.equal(t.text(), 'Open Buildings: …');
});

test('outside the data and while dragging there is no height', async () => {
  const t = page();
  t.move(30); await t.run(50); assert.equal(t.text(), 'roof 30');
  t.move(40, 1); assert.equal(t.text(), null);
  await t.run(200); assert.equal(t.text(), 'roof 40');                // paused while dragging
  t.move(300); assert.equal(t.text(), null);
  await t.run(500); assert.equal(t.text(), null);
});
