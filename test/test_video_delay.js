// The page that measures the video's whole delay (static/delay.js): made-up flashes and the pictures of them, as late as said.
const assert = require('node:assert/strict');
const test = require('node:test');
const { find, sure } = require('../static/delay.js');

let seed = 1;
const random = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
function film(late, gap, { noise = 0, part = 1, slow = 0 } = {}) {
  const flips = [];
  for (let t = 1000, on = 0; t < 14000; t += 350 + random() * 550) flips.push([t, on ^= 1]);
  const seen = [];
  let b = 0;
  for (let t = 1000; t < 14000; t += gap) {
    const then = flips.filter(f => f[0] <= t - late).pop(), want = then ? then[1] : 0;
    b = slow ? b + (want - b) * slow : want;   // a camera that gets used to the light slowly
    seen.push([t, 60 + part * 100 * b + noise * (random() - .5)]);
  }
  return [flips, seen];
}

test('the delay is found at any size and picture rate', () => {
  for (const late of [30, 120, 305, 900]) for (const gap of [20, 33.4, 40]) {
    const r = find(...film(late, gap, { noise: 20 }));
    assert.ok(r.fit > .9 && sure(r), `${late} ${gap} ${JSON.stringify(r)}`);
    // pictures come `gap` apart: one shows a flash up to that much later, half of it on average
    assert.ok(Math.abs(r.ms - late) <= gap / 2 + 6, `${late} ms, a picture each ${gap}: ${r.ms}`);
  }
});

test('a small part of the picture, and a noisy one, are enough', () => {
  const r = find(...film(210, 40, { part: .15, noise: 15 }));
  assert.ok(sure(r) && Math.abs(r.ms - 210) <= 30, JSON.stringify(r));
});

test('a camera that does not see the flashes gives no delay', () => {
  const [flips] = film(200, 40), [, other] = film(200, 40, { noise: 30 });
  assert.ok(!sure(find(flips, other)));
  assert.equal(find(flips, other.map(p => [p[0], 80])).fit, 0);
  assert.equal(find([], []), null);
});

test('a hand before the camera gives no delay, not a wrong one', () => {
  let wrong = 0, none = 0;
  for (let k = 0; k < 60; k++) {
    const [flips, seen] = film(120, 40, { part: .3, noise: 10 });
    let hand = 0, next = 0;
    for (const p of seen) { if (p[0] > next) { hand = random() * 120; next = p[0] + 200 + random() * 900; } p[1] += hand; }
    const r = find(flips, seen);
    if (!sure(r)) none++; else if (Math.abs(r.ms - 120) > 30) wrong++;
  }
  assert.equal(wrong, 0);
  assert.ok(none > 30, `${none} of 60 said nothing`);
});
