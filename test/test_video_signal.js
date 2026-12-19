// The receiver's signal in the video window (static/panel.js signalLevel(), signalText(), statsLines()): the bar
// as Kepyur's app reads the numbers (full at 40 dB, weak under 15), empty without a lock (node --test).
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const ctx = vm.createContext({ window: {}, document: {}, performance: { now: () => 0 } });
vm.runInContext(fs.readFileSync(path.join(__dirname, '..', 'static', 'panel.js'), 'utf8'), ctx);
const { signalLevel, signalText, statsLines } = ctx.window.TelemetryPanel;
const plain = x => JSON.parse(JSON.stringify(x));   // (made in the page's realm)
const st = more => ({ locked: true, poor: false, snr: [30], fps: 46.9, lat: 17.4, cpu: 0.43, drop: [0, 211], ...more });

test('the bar follows the better antenna, full at 40 dB', () => {
  assert.deepEqual(plain(signalLevel(st({ snr: [14, 30] }))), { level: 0.75, tone: 'good' });
  assert.equal(signalLevel(st({ snr: [55] })).level, 1);
  assert.equal(signalLevel(st({ snr: [null, 20] })).level, 0.5);   // a dead antenna does not count
});

test('weak under 15 dB or when kp_live calls the picture poor; lost without a lock', () => {
  assert.equal(signalLevel(st({ snr: [12] })).tone, 'weak');
  assert.equal(signalLevel(st({ poor: true })).tone, 'weak');
  assert.deepEqual(plain(signalLevel(st({ locked: false }))), { level: 0, tone: 'lost' });
  assert.equal(signalLevel(st({ snr: [] })).tone, 'weak');
});

test('the bar fills the characters it has; the rest is blank', () => {
  assert.equal(signalText(0.5, 12), '[▬▬▬▬▬     ]');
  assert.equal(signalText(0, 6), '[    ]');
  assert.equal(signalText(1, 6), '[▬▬▬▬]');
  assert.equal(signalText(1, 3).length, 3);
});

test('the stats box: FPS and LAT only with a lock', () => {
  assert.deepEqual(plain(statsLines(st())),
    [['FPS', '46.9', false], ['LAT', '17 ms', false], ['CPU', '43 %', false], ['DROP', '0 / 211', false]]);
  const lost = statsLines(st({ locked: false }));
  assert.deepEqual(plain(lost.slice(0, 2)), [['FPS', '—', true], ['LAT', '—', true]]);
  assert.equal(lost[2][1], '43 %');
});
