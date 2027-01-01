// The stream's reader beside the page (static/video_worker.js): the page gets the newest picture when it asks, never a queue.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const tick = () => new Promise(r => setImmediate(r));
function packet(magic, w, h, bpp, n, body) {
  const b = Buffer.alloc(16); b.write(magic, 0, 'latin1'); b.writeUInt16LE(w, 4); b.writeUInt16LE(h, 6); b.writeUInt8(bpp, 8); b.writeUInt32LE(n, 12);
  return Buffer.concat([b, Buffer.from(body)]);
}
const grey = v => packet('UMV1', 4, 2, 1, 1, Array(8).fill(v));
function start() {
  const got = [], waiting = [], here = [];
  const read = () => here.length ? Promise.resolve(here.shift()) : new Promise(r => waiting.push(r));
  const come = x => waiting.length ? waiting.shift()(x) : here.push(x);
  const ctx = vm.createContext({ TextDecoder, postMessage: m => got.push(m), fetch: async () => ({ body: { getReader: () => ({ read }) } }) });
  vm.runInContext(fs.readFileSync(path.join(__dirname, '..', 'static', 'video_worker.js'), 'utf8'), ctx);
  return { got, ctx, say: b => come({ value: new Uint8Array(b), done: false }), end: () => come({ done: true }) };
}
const first = m => new Uint8Array(m.buf).slice(0, 4).join();

test('a slow page gets the newest picture, the ones before are left out', async () => {
  const w = start();
  for (const v of [10, 20, 30, 40]) { w.say(grey(v)); await tick(); }
  assert.equal(w.got.length, 1);                 // the first at once, then nothing until it is drawn
  assert.equal(first(w.got[0]), '10,10,10,255');
  w.ctx.onmessage({ data: w.got[0].buf });
  assert.equal(w.got.length, 2);
  assert.equal(first(w.got[1]), '40,40,40,255');
  w.ctx.onmessage({ data: w.got[1].buf });
  assert.equal(w.got.length, 2);                 // not the same one twice
  w.say(grey(50)); await tick();
  assert.equal(first(w.got[2]), '50,50,50,255'); // the page waited: at once
});

test('pictures in any pieces, colour, and the signal between them', async () => {
  const w = start(), sig = Buffer.from('{"locked":true}');
  const all = Buffer.concat([packet('UMV1', 2, 1, 4, 1, [1, 2, 3, 0, 4, 5, 6, 0]), packet('UMS1', 0, 0, 0, sig.length, sig), grey(9)]);
  for (let i = 0; i < all.length; i += 7) w.say(all.subarray(i, i + 7));
  w.end();
  for (let i = 0; i < 40; i++) await tick();
  assert.equal(new Uint8Array(w.got[0].buf).join(), '1,2,3,255,4,5,6,255');
  assert.equal(w.got[1].signal.locked, true);
  assert.equal(w.got[2].end, '');
});

test('something else than video is said, not drawn', async () => {
  const w = start();
  w.say(Buffer.from('<html>this is not a video'));
  for (let i = 0; i < 5; i++) await tick();
  assert.match(w.got[0].end, /not a video stream/);
});
