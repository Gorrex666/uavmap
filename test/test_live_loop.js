// In flight each message is one redraw of the page: the flight panel, the drone icon, the graph and the card are
// written together, right before the browser's next picture (node --test test/test_live_loop.js).
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');
const src = fs.readFileSync(path.join(__dirname, '..', 'static', 'app.js'), 'utf8');
const loop = src.slice(src.indexOf('const liveParts'), src.indexOf('refreshSaved();', src.indexOf('const liveParts')));

// The page with a clock of its own. hidden: a window that is not seen gets no screen frames.
function page({ hidden = false } = {}) {
  let now = 1000, ids = 0;
  const due = [], frames = [];   // frames: what was written for each picture
  const add = (fn, at, every) => { due.push({ fn, at, every, id: ++ids }); return ids; };
  const drop = id => { const i = due.findIndex(t => t.id === id); if (i >= 0) due.splice(i, 1); };
  const wrote = what => { if (frames.at(-1)?.t !== now) frames.push({ t: now, what: [] }); frames.at(-1).what.push(what); };
  const p = vm.createContext({
    performance: { now: () => now }, setTimeout: (fn, ms) => add(fn, now + Math.max(0, ms)), clearTimeout: drop,
    setInterval: (fn, ms) => add(fn, now + ms, ms), cancelAnimationFrame: drop,
    requestAnimationFrame: fn => (hidden ? ++ids : add(fn, (Math.floor(now * 60 / 1000) + 1) * 1000 / 60 + 1e-6)),
    EventSource: function () { p.feed = this; }, TelemetryPanel: { stamp: u => u }, tpanel: { update: () => wrote('panel') },
    followUavHome() {}, live() {}, liveUav: () => wrote('uav'), liveMap: () => wrote('map'), liveNext: () => wrote('next'),
  });
  vm.runInContext('let uav = null, located = null;' + loop + ';this.parts = liveParts;', p);
  p.run = until => {
    for (;;) {
      const t = due.filter(q => q.at <= until).sort((a, b) => a.at - b.at)[0];
      if (!t) break;
      now = Math.max(now, t.at);
      if (t.every) t.at += t.every; else drop(t.id);
      t.fn();
    }
    now = until;
  };
  p.message = (at, pos_time = at) => { p.run(at); p.feed.onmessage({ data: JSON.stringify({ pos_time, connected: true, source: 'udp' }) }); };
  return Object.assign(p, { frames, count: what => frames.reduce((n, f) => n + f.what.filter(w => w === what).length, 0) });
}

test('ten messages a second are ten redraws, not twenty or thirty', () => {
  for (const jitter of [0, 6, 14]) {
    const p = page();
    for (let i = 0; i < 100; i++) p.message(1000 + i * 100 + (i * 7919 % (2 * jitter + 1)) - (i ? jitter : 0));
    p.run(11000);
    assert.ok(p.frames.length >= 99 && p.frames.length <= 102, `${p.frames.length} redraws, ${jitter} ms early or late`);
    for (const what of ['panel', 'uav', 'map', 'next']) assert.ok(p.count(what) >= 95, `${what} ${p.count(what)}`);
  }
});

test('a feed a little faster than the limit does not draw twice a message', () => {
  const p = page();
  for (let i = 0; i < 100; i++) p.message(1000 + i * 97);
  assert.ok(p.frames.length <= 101, `${p.frames.length}`);
  assert.ok(p.count('map') >= 94, `${p.count('map')}`);
});

test('each part keeps its own limit (config.ini)', () => {
  const p = page();   // 50 positions a second
  p.parts.map.ms = 200; p.parts.uav.ms = 1000 / 30;
  for (let i = 0; i < 500; i++) p.message(1000 + i * 20);
  assert.ok(Math.abs(p.count('map') - 50) <= 3, `map ${p.count('map')}`);
  assert.ok(p.count('uav') >= 260 && p.count('uav') <= 310, `uav ${p.count('uav')}`);
  assert.ok(p.count('panel') >= 480, `panel ${p.count('panel')}`);
});

test('only the panel for a message without a new position; the last position is shown when messages stop', () => {
  const p = page();
  p.message(1000); p.run(1300);
  p.message(1310, 1000); p.run(1400);
  assert.deepEqual(p.frames.at(-1).what, ['panel']);
  p.parts.map.ms = 500;
  p.message(1450); p.run(1480); p.message(1490); p.run(1520);
  const n = p.count('map');
  p.run(3000);
  assert.ok(p.count('map') > n);
});

test('a silent feed is looked at again every second (STALE), and a window that is not seen goes on', () => {
  const p = page();
  p.message(1000); p.run(1100); p.frames.length = 0; p.run(9100);
  assert.ok(p.count('panel') >= 7 && p.count('uav') >= 7 && p.count('panel') <= 10, `${p.count('panel')}`);
  const h = page({ hidden: true });
  for (let i = 0; i < 50; i++) h.message(1000 + i * 100);
  assert.ok(h.count('map') >= 15, `${h.count('map')}`);
});
