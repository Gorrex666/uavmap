// The receiver's pictures (/video/stream), read and unpacked beside the page (static/panel.js: Video()): a page that is busy
// or a slow computer then never has a queue of old ones. The page gets the newest picture when it asks for one.
'use strict';
let newest = null, wanted = true, spare = null;   // the page waits for the first one

function give() {
  if (!wanted || !newest) return;
  const { w, h, bpp, pix } = newest, n = w * h;
  newest = null; wanted = false;
  const buf = spare && spare.byteLength === n * 4 ? spare : new ArrayBuffer(n * 4), d = new Uint32Array(buf);
  spare = null;
  if (bpp === 1) for (let i = 0; i < n; i++) d[i] = 0xFF000000 | (pix[i] * 0x010101);   // grey
  else { const p4 = new Uint32Array(pix.buffer, 0, n); for (let i = 0; i < n; i++) d[i] = p4[i] | 0xFF000000; }
  postMessage({ w, h, buf }, [buf]);
}

onmessage = e => { spare = e.data; wanted = true; give(); };   // the one before is drawn, its room comes back

async function read() {
  const r = await fetch('/video/stream', { cache: 'no-store' });
  const rd = r.body.getReader();
  const head = new Uint8Array(16), dv = new DataView(head.buffer);
  let hn = 0, need = 0, have = 0, cur = null, next = null, w = 0, h = 0, bpp = 0, kind = null, sbuf = null;
  for (;;) {
    const { value, done } = await rd.read();
    if (done) return;
    let i = 0;
    while (i < value.length) {
      if (hn < 16) {
        const k = Math.min(16 - hn, value.length - i);
        head.set(value.subarray(i, i + k), hn); hn += k; i += k;
        if (hn < 16) break;
        const magic = String.fromCharCode(...head.subarray(0, 4));
        have = 0;
        if (magic === 'UMS1') {   // the receiver's signal: JSON, its length in place of the picture number
          kind = 's'; need = dv.getUint32(12, true); sbuf = new Uint8Array(need);
        } else if (magic === 'UMV1') {
          kind = 'v'; w = dv.getUint16(4, true); h = dv.getUint16(6, true); bpp = dv.getUint8(8);
          need = w * h * bpp;
          if (!cur || cur.length !== need) { cur = new Uint8Array(need); next = new Uint8Array(need); }
        } else throw new Error('not a video stream');
      }
      const k = Math.min(need - have, value.length - i);
      (kind === 's' ? sbuf : cur).set(value.subarray(i, i + k), have); have += k; i += k;
      if (have < need) continue;
      hn = 0;
      if (kind === 's') {
        try { postMessage({ signal: JSON.parse(new TextDecoder().decode(sbuf)) }); } catch (e) { /* cut: the next one comes in a second */ }
      } else {   // a whole picture: one the page did not ask for yet is replaced
        newest = { w, h, bpp, pix: cur };
        [cur, next] = [next, cur];
        give();
      }
    }
  }
}
read().then(() => postMessage({ end: '' }), e => postMessage({ end: String(e) }));
