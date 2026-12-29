// Telemetry panel, shared by the map page (floating, draggable) and the popup (/panel).
// Horizon axis inversion: set in config.ini in the app folder (invert_pitch, invert_roll).
// Panel style: config.ini [horizon] panel_style = pfd (flight display with tapes, default) or classic (round horizon).
const TP_VS_FULL = 10;  // vertical speed bar is full at this many m/s up or down
// What INAV's flight mode text means while disarmed (INAV telemetry/crsf.c): short note, tooltip.
// CRSF does not carry the reason arming is blocked: the OSD or the CLI command `status` show it.
const FM_NOTES = {
  '!ERR': ['can\'t arm', 'INAV refuses to arm right now (an arming blocker is set). Common ones: arm switch on at power-up, '
    + 'throttle not low, not level (for example while turning it for compass calibration), still calibrating, '
    + 'a navigation mode switched on or the first waypoint too far, no radio link. The OSD or the INAV CLI command '
    + '"status" (Arming disabled flags) shows the reason.'],
  WAIT: ['waiting for GPS', 'INAV waits for a GPS fix and a home fix before it allows arming (extra arming safety).'],
  OK: ['ready to arm', 'Disarmed, nothing blocks arming.'],
};

// A bug in the page goes to the app's session log (logs/uavmap.log): each one once, 20 at most
(() => {
  if (!window.addEventListener) return;
  const sent = new Set();
  const report = text => {
    text = String(text).slice(0, 1500);
    if (sent.size >= 20 || sent.has(text)) return;
    sent.add(text);
    fetch('/api/page_error', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ text }) }).catch(() => {});
  };
  window.addEventListener('error', e => { if (e.message) report(`${e.error?.stack || e.message} (${e.filename}:${e.lineno})`); });
  window.addEventListener('unhandledrejection', e => report(e.reason?.stack || e.reason));
})();

window.TelemetryPanel = (() => {
  const STALE_S = 10;   // same as the map page
  const WIDTH = 300, SCALE_MIN = 0.6, SCALE_MAX = 2.5;   // px wide at scale 1 (panel.css .tp)
  // How much bigger (0.1 = 10 %) when it is pulled by dx of its width and dy of its height. The shape stays, so
  // one number: either way alone does it all; both the same way, the larger one; against each other, what is left.
  const pulled = (dx, dy) => (dx * dy > 0 ? Math.sign(dx) * Math.max(Math.abs(dx), Math.abs(dy)) : dx + dy);
  const inv = { pitch: true, roll: false };   // until the saved settings arrive
  const HTML = `
<div class="t head"><span class="fm">—</span><span class="st"></span>
 <button class="vid" title="FPV video (config.ini [video])" style="display:none"><svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><rect x="2" y="6" width="14" height="12" rx="2"/><path d="M16 10l6-3v10l-6-3z"/></svg></button><button class="vpop" title="The FPV video in its own window, always on top (Chrome or Edge)" style="display:none"><svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><rect x="2" y="7" width="13" height="10" rx="2"/><path d="M15 11l4-2v6l-4-2z"/></svg><b>↗</b></button><button class="pop" title="Open in its own window">↗</button><button class="fold" title="Fold / unfold">–</button></div>
<div class="msg"></div>
<div class="body">
 <div class="t two link data">
  <div><div class="l">Uplink</div><div class="lq"><span class="ulq">—</span><span class="u udu"></span><span class="snr usn"></span></div><div class="bar"><i class="ubar"></i></div><div class="small ux"></div></div>
  <div><div class="l">Downlink</div><div class="lq"><span class="dlq">—</span><span class="u ddu"></span><span class="snr dsn"></span></div><div class="bar"><i class="dbar"></i></div><div class="small dx"></div></div>
 </div>
 <div class="t pfd data"><canvas class="vidc" width="720" height="576"></canvas><canvas class="pfdc" width="580" height="516"></canvas><div class="vmsg"></div></div>
 <div class="strip data"><span>GS km/h</span><span>ALT m ASL</span><span class="vsv"><b class="vsp">—</b>m/s</span></div>
 <div class="t data">
  <div class="hdgrow"><span class="l">Heading</span> <span class="n28 hdg">—</span></div>
  <div class="two">
   <div><span class="l">Bearing</span> <span class="brg">—</span></div><div><span class="l">Range</span> <span class="rng">—</span></div>
   <div style="grid-column:1/3;font-family:monospace" class="pos">—</div>
   <div><span class="l">Sats</span> <span class="sats">—</span></div>
  </div>
 </div>
 <div class="t hz data"><div class="vs" title="Vertical speed: green up, red down. Marks at half and full scale (${TP_VS_FULL / 2} and ${TP_VS_FULL} m/s) each way">${[0, 25, 75, 100].map(t => `<b style="top:calc(${t}% - ${t / 100}px)"></b>`).join("")}<b class="z" style="top:50%"></b><i class="vsi"></i></div><canvas width="540" height="540"></canvas></div>
 <div class="t fl data">
  <div><div class="l">Speed</div><div class="n28 spd">—</div><div class="u">km/h</div></div>
  <div><div class="l">Altitude</div><div class="n28 alt">—</div><div class="u">m ASL</div></div>
  <div><div class="l">Vert. speed</div><div class="n28 vsn">—</div><div class="u">m/s</div></div>
 </div>
 <div class="t batt data"><div class="cell">—</div><div class="rest"></div></div>
</div>
<div class="rsz e" data-axis="x" title="Drag to resize"></div><div class="rsz s" data-axis="y" title="Drag to resize"></div><div class="rsz c" data-axis="xy" title="Drag to resize"></div>`;

  const FORMATS = [];   // by decimals: making a format takes far longer than using it
  const num = (v, d = 0) => v === null || v === undefined ? '—'
    : (FORMATS[d] ||= new Intl.NumberFormat(undefined, { minimumFractionDigits: d, maximumFractionDigits: d })).format(v);
  const deg = v => v === null || v === undefined ? '—' : String(Math.round(v) % 360).padStart(3, '0') + '°';
  const has = v => v !== null && v !== undefined;
  // A message from /stream: the app says how old the position and the link numbers are, and from then on
  // their age is counted here with a clock that cannot jump (the computer's own may be corrected in flight)
  function stamp(u) {
    const now = performance.now() / 1000;
    for (const k of ['pos', 'link']) u[k + '_at'] = has(u[k + '_age']) ? now - u[k + '_age'] : null;
    return u;
  }
  const age = (u, k) => has(u[k + '_at']) ? performance.now() / 1000 - u[k + '_at'] : Infinity;   // s; Infinity = never came

  function distBearing(lat1, lon1, lat2, lon2) {
    const R = 6371000, r = Math.PI / 180;
    const dlat = (lat2 - lat1) * r, dlon = (lon2 - lon1) * r;
    const a = Math.sin(dlat / 2) ** 2 + Math.cos(lat1 * r) * Math.cos(lat2 * r) * Math.sin(dlon / 2) ** 2;
    const y = Math.sin(dlon) * Math.cos(lat2 * r);
    const x = Math.cos(lat1 * r) * Math.sin(lat2 * r) - Math.sin(lat1 * r) * Math.cos(lat2 * r) * Math.cos(dlon);
    return [2 * R * Math.asin(Math.sqrt(a)), (Math.atan2(y, x) / r + 360) % 360];
  }

  function horizon(c, pitch, roll) {
    const g = c.getContext('2d'), W = c.width, cx = W / 2, cy = W / 2, R = W * (0.5 - 4 / 540), k = W / 300;   // the rim's 4 dots are of 540 (fitDots() gives fewer)
    const ppd = R / 45;   // pixels per degree of pitch
    const known = has(pitch) && has(roll);
    const p = known ? (inv.pitch ? -pitch : pitch) : 0, ro = known ? (inv.roll ? -roll : roll) : 0;
    g.clearRect(0, 0, W, W);
    g.save();
    g.beginPath(); g.arc(cx, cy, R, 0, 2 * Math.PI); g.clip();
    g.translate(cx, cy); g.rotate(-ro * Math.PI / 180); g.translate(0, p * ppd);
    g.fillStyle = known ? '#3d8fd6' : '#555'; g.fillRect(-2 * W, -2 * W, 4 * W, 2 * W);
    g.fillStyle = known ? '#9c6b2c' : '#444'; g.fillRect(-2 * W, 0, 4 * W, 2 * W);
    g.strokeStyle = '#fff'; g.fillStyle = '#fff'; g.lineWidth = 2 * k;
    g.beginPath(); g.moveTo(-2 * W, 0); g.lineTo(2 * W, 0); g.stroke();
    g.font = `${12 * k}px sans-serif`; g.lineWidth = 1.5 * k; g.textBaseline = 'middle';
    for (let d = -30; d <= 30; d += 5) {
      if (!d) continue;
      const y = -d * ppd, w = d % 10 ? R * 0.15 : R * 0.35;
      g.beginPath(); g.moveTo(-w, y); g.lineTo(w, y); g.stroke();
      if (d % 10 === 0) { g.textAlign = 'right'; g.fillText(Math.abs(d), -w - 4 * k, y); g.textAlign = 'left'; g.fillText(Math.abs(d), w + 4 * k, y); }
    }
    g.restore();
    g.save(); g.translate(cx, cy); g.strokeStyle = '#fff'; g.lineWidth = 2 * k;
    [-60, -45, -30, -20, -10, 0, 10, 20, 30, 45, 60].forEach(a => {
      const t = (a - 90) * Math.PI / 180, l = (a % 30 ? 8 : 14) * k;
      g.beginPath(); g.moveTo(Math.cos(t) * R, Math.sin(t) * R); g.lineTo(Math.cos(t) * (R - l), Math.sin(t) * (R - l)); g.stroke();
    });
    g.fillStyle = '#fff'; g.beginPath(); g.moveTo(0, -R + 2 * k); g.lineTo(-8 * k, -R + 16 * k); g.lineTo(8 * k, -R + 16 * k); g.fill();
    g.rotate(-ro * Math.PI / 180);
    g.strokeStyle = '#ffa000'; g.beginPath(); g.moveTo(0, -R + 20 * k); g.lineTo(-8 * k, -R + 34 * k); g.lineTo(8 * k, -R + 34 * k); g.closePath(); g.stroke();
    g.restore();
    g.save(); g.translate(cx, cy); g.scale(k, k); g.strokeStyle = '#000'; g.fillStyle = '#ffa000'; g.lineWidth = 1;
    const r = R / k;
    g.beginPath(); g.moveTo(-r * 0.55, -3); g.lineTo(-r * 0.18, -3); g.lineTo(0, 14); g.lineTo(r * 0.18, -3); g.lineTo(r * 0.55, -3);
    g.lineTo(r * 0.55, 3); g.lineTo(r * 0.2, 3); g.lineTo(0, 22); g.lineTo(-r * 0.2, 3); g.lineTo(-r * 0.55, 3); g.closePath(); g.fill(); g.stroke();
    g.restore();
    g.beginPath(); g.arc(cx, cy, R, 0, 2 * Math.PI); g.strokeStyle = '#111'; g.lineWidth = 4 * k; g.stroke();
    if (!known) { g.fillStyle = '#fff'; g.font = `${15 * k}px sans-serif`; g.textAlign = 'center'; g.fillText('no attitude data', cx, cy + R / 2); }
  }

  // Flight display (panel_style = pfd): horizon, speed tape (km/h), altitude tape (m ASL), vertical speed bar.
  // Drawn in a 292 x 260 box, scaled to the canvas.
  function pfd(c, pitch, roll, kmh, alt, vs, tgt) {
    // speed tape 0-46 | attitude 46-234, centred on CX = 140 | altitude tape 234-280 | VS bar 280-292
    const g = c.getContext('2d'), W = 292, H = 260, CX = 140, CY = 130, K = c.width / W;
    const known = has(pitch) && has(roll);
    const p = known ? (inv.pitch ? -pitch : pitch) : 0, ro = known ? (inv.roll ? -roll : roll) : 0;
    g.setTransform(K, 0, 0, K, 0, 0);
    g.clearRect(0, 0, W, H);
    g.save();
    g.translate(CX, CY); g.rotate(-ro * Math.PI / 180); g.translate(0, p * 3);
    g.fillStyle = known ? '#2f6fd0' : '#555'; g.fillRect(-400, -600, 800, 600);
    g.fillStyle = known ? '#7b4a22' : '#444'; g.fillRect(-400, 0, 800, 600);
    g.strokeStyle = '#fff'; g.fillStyle = '#fff'; g.lineWidth = 1.5;
    g.beginPath(); g.moveTo(-400, 0); g.lineTo(400, 0); g.stroke();
    g.lineWidth = 1.2; g.font = '9px monospace'; g.textAlign = 'right';
    for (let d = -30; d <= 30; d += 5) {
      if (!d) continue;
      const y = -d * 3, w = d % 10 ? 15 : 30;
      g.beginPath(); g.moveTo(-w, y); g.lineTo(w, y); g.stroke();
      if (d % 10 === 0) g.fillText(Math.abs(d), -w - 4, y + 3);
    }
    g.restore();
    // roll scale (fixed) and roll pointer (turns with the horizon)
    g.strokeStyle = '#fff'; g.fillStyle = '#fff'; g.lineWidth = 1.2;
    g.beginPath(); g.arc(CX, CY, 90, -Math.PI * 5 / 6, -Math.PI / 6); g.stroke();
    for (const a of [-60, -45, -30, -20, -10, 10, 20, 30, 45, 60]) {
      const r = a * Math.PI / 180, l = Math.abs(a) % 30 ? 4 : 7;
      g.beginPath(); g.moveTo(CX + 90 * Math.sin(r), CY - 90 * Math.cos(r));
      g.lineTo(CX + (90 + l) * Math.sin(r), CY - (90 + l) * Math.cos(r)); g.stroke();
    }
    g.beginPath(); g.moveTo(CX, 39); g.lineTo(CX - 5, 31); g.lineTo(CX + 5, 31); g.fill();
    g.save(); g.translate(CX, CY); g.rotate(-ro * Math.PI / 180);
    g.beginPath(); g.moveTo(0, -88); g.lineTo(-5, -80); g.lineTo(5, -80); g.fill(); g.restore();
    // aircraft symbol
    g.fillStyle = '#ffd400'; g.strokeStyle = '#000'; g.lineWidth = 0.8;
    for (const x of [CX - 52, CX + 18]) { g.fillRect(x, 128, 34, 5); g.strokeRect(x, 128, 34, 5); }
    g.beginPath(); g.moveTo(CX, 128); g.lineTo(CX - 20, 142); g.lineTo(CX - 14, 142); g.lineTo(CX, 133);
    g.lineTo(CX + 14, 142); g.lineTo(CX + 20, 142); g.closePath(); g.fill(); g.stroke();
    if (!known) { g.fillStyle = '#fff'; g.font = '12px sans-serif'; g.textAlign = 'center'; g.fillText('no attitude data', CX, CY + 50); }
    tape(g, true, kmh, 3, 10, 5);
    tape(g, false, alt, 1.5, 20, 10, tgt);
    // vertical speed bar, full at TP_VS_FULL m/s
    g.fillStyle = 'rgba(0,0,0,.6)'; g.fillRect(280, 0, 12, H);
    g.strokeStyle = '#999'; g.lineWidth = 1;
    for (const y of [10, 70, 190, 250]) { g.beginPath(); g.moveTo(280, y); g.lineTo(292, y); g.stroke(); }
    if (has(vs)) {
      const h = Math.max(-1, Math.min(1, vs / TP_VS_FULL)) * 120;
      g.fillStyle = vs >= 0 ? '#4caf50' : '#e53935';
      g.fillRect(282, h >= 0 ? CY - h : CY, 8, Math.abs(h));
    }
    g.strokeStyle = '#ddd'; g.lineWidth = 2; g.beginPath(); g.moveTo(280, CY); g.lineTo(292, CY); g.stroke();
  }

  // Over the FPV video (video on): the picture stays clean. Speed and altitude boxes where the tapes'
  // boxes are and the vertical speed bar on the right; no horizon, scales or shading. The line under it
  // (GS km/h, ALT m ASL, vertical speed) stays, so the panel keeps its size.
  const OUTLINE = 1;   // thin (the user's choice): black edge round the video's numbers, in display units (292 across)
  function overlay(c, kmh, alt, vs) {
    const g = c.getContext('2d'), W = 292, H = 260, CY = 130, K = c.width / W;
    g.setTransform(K, 0, 0, K, 0, 0);
    g.clearRect(0, 0, W, H);
    for (const left of [true, false]) {   // speed and altitude where the tapes' boxes are: no box, a black outline
      const v = left ? kmh : alt, ok = has(v) && isFinite(v);
      const txt = ok ? String(Math.round(v)) : '—', x = left ? 4 : 276;
      g.font = `bold ${txt.length > 3 ? 15 : 18}px monospace`; g.textAlign = left ? 'left' : 'right';
      g.lineJoin = 'round'; g.strokeStyle = '#000'; g.lineWidth = OUTLINE * 2;
      g.strokeText(txt, x, 136);
      g.fillStyle = '#fff'; g.fillText(txt, x, 136);
    }
    // vertical speed bar, as on the flight display but with nothing behind it and no marks
    if (has(vs)) {   // only the middle line: no scale marks over the video (the user's choice)
      const h = Math.max(-1, Math.min(1, vs / TP_VS_FULL)) * 120;
      g.fillStyle = vs >= 0 ? '#4caf50' : '#e53935';
      g.fillRect(283, h >= 0 ? CY - h : CY, 8, Math.abs(h));
    }
    g.strokeStyle = '#fff'; g.lineWidth = 2; g.beginPath(); g.moveTo(280, CY); g.lineTo(292, CY); g.stroke();
  }

  // moving tape: left = speed (ticks on its right edge), else altitude; v may be unknown.
  // tgt (altitude tape only): altitude of the target waypoint, drawn as a magenta copy of the
  // altitude box over the scale and under the box itself; off the tape it stops at the edge.
  function tape(g, left, v, ppu, lab, tick, tgt) {
    const x = left ? 0 : 234, w = 46, H = 260, CY = 130, ok = has(v) && isFinite(v);
    g.save();
    g.beginPath(); g.rect(x, 0, w, H); g.clip();
    g.fillStyle = 'rgba(0,0,0,.45)'; g.fillRect(x, 0, w, H);
    if (ok) {
      g.strokeStyle = '#fff'; g.fillStyle = '#fff'; g.lineWidth = 1.2; g.font = '11px monospace';
      g.textAlign = left ? 'right' : 'left';
      const span = CY / ppu;
      for (let t = Math.floor((v - span) / tick) * tick; t <= v + span; t += tick) {
        if (left && t < 0) continue;
        const y = CY - (t - v) * ppu, big = t % lab === 0, l = big ? 8 : 4, ex = left ? x + w : x;
        g.beginPath(); g.moveTo(ex, y); g.lineTo(left ? ex - l : ex + l, y); g.stroke();
        if (big) g.fillText(t, left ? x + w - 11 : x + 11, y + 4);
      }
    }
    g.restore();
    if (!left && ok && has(tgt) && isFinite(tgt)) {
      const y = Math.max(0, Math.min(H, CY - (tgt - v) * ppu));
      g.save(); g.beginPath(); g.rect(x, 0, w, H); g.clip();
      g.beginPath(); g.moveTo(x, y); g.lineTo(x + 7, y - 12); g.lineTo(x + 45, y - 12); g.lineTo(x + 45, y + 12); g.lineTo(x + 7, y + 12); g.closePath();
      g.fillStyle = 'rgba(255,79,216,.18)'; g.fill(); g.strokeStyle = '#ff4fd8'; g.lineWidth = 2; g.stroke();
      g.restore();
    }
    g.fillStyle = '#000'; g.strokeStyle = '#fff'; g.lineWidth = 1.2; g.beginPath();
    if (left) { g.moveTo(1, 118); g.lineTo(40, 118); g.lineTo(47, 130); g.lineTo(40, 142); g.lineTo(1, 142); }
    else { g.moveTo(233, 130); g.lineTo(240, 118); g.lineTo(279, 118); g.lineTo(279, 142); g.lineTo(240, 142); }   // mirror of the speed box
    g.closePath(); g.fill(); g.stroke();
    const txt = ok ? String(Math.round(v)) : '—';
    g.fillStyle = '#fff'; g.font = `bold ${txt.length > 3 ? 13 : 16}px monospace`; g.textAlign = left ? 'right' : 'left';
    g.fillText(txt, left ? 36 : 244, 136);
  }

  // battery left for Molicel P42A cells: resting volts per cell -> % (datasheet 0.84 A curve, 23 C)
  const P42A_REST = [[2.50, 0], [2.84, 2], [3.05, 5], [3.27, 10], [3.39, 15], [3.44, 20], [3.55, 30], [3.62, 40],
    [3.71, 50], [3.80, 60], [3.89, 70], [4.01, 80], [4.07, 90], [4.09, 95], [4.20, 100]];
  function cellPercent(v) {
    const t = P42A_REST;
    if (v <= t[0][0]) return 0;
    for (let i = 1; i < t.length; i++) {
      if (v <= t[i][0]) return t[i - 1][1] + (t[i][1] - t[i - 1][1]) * (v - t[i - 1][0]) / (t[i][0] - t[i - 1][0]);
    }
    return 100;
  }

  function create(outer, opts = {}) {
    // the panel lives in an inner box: scaling it (zoom) leaves the outer box's position alone
    const root = document.createElement('div');
    root.className = 'tp' + (opts.draggable ? ' drag' : '');
    root.innerHTML = HTML;
    outer.replaceChildren(root);
    const parts = new Map();   // the boxes of the panel: always the same ones
    const q = c => parts.get(c) || parts.set(c, root.querySelector('.' + c)).get(c);
    // only what changed is written: every text written makes the browser lay the panel out again
    const put = (c, text) => { const e = q(c); if (e._text !== text) { e._text = text; e.textContent = text; } };
    const tip = (e, text) => { if (e._tip !== text) { e._tip = text; e.title = text; } };
    const canvas = root.querySelector('.hz canvas'), pfdCanvas = q('pfdc');
    let style = 'pfd';   // default until config.ini says otherwise
    root.classList.add('pfdmode');
    let maxCells = 1;
    const pack = { series: 6, parallel: 2, mohm: 16 };   // config.ini [battery]
    q('pop').style.display = opts.onPopout ? '' : 'none';
    // size: the panel scales (zoom), so everything keeps its place and its proportions, whichever way it is
    // pulled; only its top bar (mode, camera, ↗, –) keeps its normal size (the user's choice, after 0.600).
    // opts.room() (optional): the height (px) there is for it.
    let scale = 1, ready = false;
    const head = q('head');
    function setScale(s) {
      scale = Math.max(SCALE_MIN, Math.min(SCALE_MAX, s || 1));
      root.style.zoom = scale;
      head.style.zoom = 1 / scale;   // zoom multiplies: the bar at 1 again, as wide as the panel
      if (ready) fitDots();
      return scale;
    }
    // its height (screen px) at scale s, and the scale for a height: the top bar's height stays, the rest scales.
    // The outer box is not scaled, so its own measures are screen pixels in every browser.
    const barH = () => head.getBoundingClientRect().height;
    const rest1 = () => Math.max(1, (outer.scrollHeight || 1) - barH()) / scale;
    const heightAt = s => barH() + rest1() * s;
    const scaleFor = h => (h - barH()) / rest1();
    for (const grip of root.querySelectorAll('.rsz')) {
      if (!opts.resizable) { grip.style.display = 'none'; continue; }
      grip.addEventListener('pointerdown', e => {
        if (e.button) return;
        e.preventDefault(); e.stopPropagation();
        const axis = grip.dataset.axis, x0 = e.clientX, y0 = e.clientY, s0 = scale, r0 = rest1() * s0;
        const most = opts.room ? Math.max(s0, scaleFor(opts.room())) : SCALE_MAX;   // stops growing where it would be cut
        const move = ev => {
          setScale(Math.min(most, s0 * (1 + pulled(axis.includes('x') ? (ev.clientX - x0) / (WIDTH * s0) : 0,
                                                    axis.includes('y') ? (ev.clientY - y0) / r0 : 0))));
          if (opts.onScaling) opts.onScaling(scale);
        };
        const up = () => {
          grip.removeEventListener('pointermove', move); grip.removeEventListener('lostpointercapture', up);
          if (opts.onScale) opts.onScale(scale);
        };
        grip.setPointerCapture(e.pointerId);   // also outside the window; ends by itself when the button goes up
        grip.addEventListener('pointermove', move); grip.addEventListener('lostpointercapture', up);
      });
    }
    q('fold').style.display = opts.foldable ? '' : 'none';
    if (opts.onPopout) q('pop').onclick = opts.onPopout;
    if (opts.foldable) q('fold').onclick = () => setFolded(!root.classList.contains('collapsed'));
    function setFolded(f) {
      root.classList.toggle('collapsed', f);
      q('fold').textContent = f ? '+' : '–';
      if (opts.onFold) opts.onFold(f);
      video.sync();
      again();
    }
    const again = () => { if (last !== undefined) update(last); };   // what came while it could not be seen
    document.addEventListener('visibilitychange', () => { if (!document.hidden) again(); });

    function link(u, up) {
      const lq = up ? u.lq_up : u.lq_down;
      const fresh = has(lq) && age(u, 'link') < 5;
      const rssi = up ? u.rssi_up_dbm : u.rssi_down_dbm, snr = up ? u.snr_up : u.snr_down;
      const pfdStyle = style === 'pfd';
      // pfd style: signal (dBm) big, LQ and SNR small; classic: LQ big, RSSI and SNR small
      put(up ? 'ulq' : 'dlq', !fresh ? '—' : pfdStyle ? (has(rssi) ? rssi : '—') : `LQ ${lq}%`);
      put(up ? 'udu' : 'ddu', fresh && pfdStyle ? 'dBm' : '');
      put(up ? 'usn' : 'dsn', fresh && pfdStyle ? `SNR ${has(snr) ? snr : '—'}` : '');
      const bar = q(up ? 'ubar' : 'dbar');
      bar.style.width = fresh ? `${lq}%` : '0';
      bar.style.background = lq >= 70 ? '#3b7dd8' : lq >= 40 ? '#ff9800' : '#e53935';
      const tx = up && u.tx_mw ? ` · TX ${u.tx_mw} mW` : '';
      // pfd style: SNR on the dBm line; LQ and TX power (watts) below
      put(up ? 'ux' : 'dx', !fresh ? '' : pfdStyle
        ? `LQ ${lq}%` + (up && u.tx_mw ? `  TX ${+(u.tx_mw / 1000).toFixed(3)} W` : '')
        : `RSSI ${rssi} dBm\nSNR ${has(snr) ? snr : '—'}` + tx);
    }

    // The displays have exactly the dots they take on the screen: with more (580 across before 0.602) every update drew
    // four times as many, and the browser made each picture smaller again.
    const dots = new Map();   // canvas -> its width on the screen (dots), measured when its size changes, not at every update
    function fitDots() {
      for (const c of [canvas, pfdCanvas]) {
        const w = Math.min(880, Math.round(c.clientWidth * scale * (window.devicePixelRatio || 1)));
        if (!w || w === dots.get(c)) continue;   // 0: not shown
        dots.set(c, w);
        const h = Math.round(w * c.height0 / c.width0);
        if (c.width !== w || c.height !== h) { c.width = w; c.height = h; again(); }   // empty now
      }
    }
    for (const c of [canvas, pfdCanvas]) { c.width0 = c.width; c.height0 = c.height; }
    if ('ResizeObserver' in window) {
      const ro = new ResizeObserver(fitDots);
      ro.observe(canvas); ro.observe(pfdCanvas);
      window.addEventListener('resize', fitDots);   // the browser's own zoom, another screen
    }

    let last, target = null;
    function setTarget(a) {   // altitude (m ASL) of the waypoint the marker shows, or null
      if (a === target) return;
      target = a;
      if (last) update(last);
    }
    function update(u) {
      last = u;
      if (u && u.stream_hz) for (const c of [canvas, pfdCanvas]) tip(c,   // the app updates when flight data arrives
        `Updated ${u.stream_hz} times a second: each time the radio sends attitude/heading or GPS (position, altitude, speed). Limit: config.ini hud_max_rate`);
      const src = { replay: 'recording', usb: 'radio (USB)', udp: 'radio (WiFi)', demo: 'simulator' }[u && u.source] || 'radio';
      let msg = '';
      if (!u) msg = 'App not reachable';
      else if (!u.connected) msg = `No telemetry from ${src}`;
      else if (u.pos_time && age(u, 'pos') > STALE_S && u.source !== 'replay') msg = `STALE: no new position for ${Math.round(age(u, 'pos'))} s`;
      const replaying = !msg && u && u.source === 'replay';
      put('msg', replaying ? 'REPLAY · not live' : msg);
      q('msg').style.display = msg || replaying ? 'block' : 'none';
      q('msg').style.background = replaying ? '#4a2a00' : '';
      q('msg').style.color = replaying ? '#ffcc80' : '';
      root.classList.toggle('stale', !!msg);
      if (opts.onStatus) opts.onStatus(msg);
      if (!u) return;
      if (has(u.volt_v)) maxCells = Math.max(maxCells, Math.ceil(u.volt_v / 4.35));
      const fm = String(u.flight_mode || '').trim().replace(/\*$/, '');
      const why = FM_NOTES[fm];   // INAV's texts while disarmed (telemetry/crsf.c)
      put('fm', (u.flight_mode || '—') + (why && !u.armed ? ` · ${why[0]}` : ''));
      tip(q('fm'), why && !u.armed ? why[1] : '');
      put('st', has(u.armed) ? (u.armed ? 'ARMED' : 'disarmed') : '');
      const armed = 'st ' + (u.armed ? 'armed' : 'disarmed');
      if (q('st').className !== armed) q('st').className = armed;
      if (root.classList.contains('collapsed') || document.hidden) return;   // the rest cannot be seen: drawn when it can (unfolded, page in view)
      link(u, true); link(u, false);

      put('hdg', deg(u.heading_deg));
      if (has(u.home_lat) && has(u.lat)) {
        const [d, b] = distBearing(u.home_lat, u.home_lon, u.lat, u.lon);
        put('rng', `${num(d)} m`); put('brg', d < 2 ? '—' : deg(b));
      } else { put('rng', '—'); put('brg', '—'); }
      const home = has(u.home_lat) ? `Home ${num(u.home_lat, 6)}, ${num(u.home_lon, 6)}` : 'No home yet: taken when the UAV arms';
      for (const c of ['rng', 'brg']) tip(q(c).parentNode, home + (u.home_note ? ` (${u.home_note})` : '') + '. Bearing: from home to the UAV.');
      put('pos', has(u.lat) ? `${num(u.lat, 6)}, ${num(u.lon, 6)}` : '—');
      put('sats', has(u.sats) ? `${u.sats}` + (u.fix >= 3 ? '' : ' · no fix') : '—');

      const vs = u.vario_ms, bar = q('vsi');
      if (style === 'pfd' || video.showing()) {
        if (video.showing()) overlay(pfdCanvas, has(u.speed_ms) ? u.speed_ms * 3.6 : null, u.alt_asl_m, vs);
        else pfd(pfdCanvas, u.pitch_deg, u.roll_deg, has(u.speed_ms) ? u.speed_ms * 3.6 : null, u.alt_asl_m, vs, target);
        put('vsp', has(vs) ? (vs > 0 ? '+' : '') + num(vs, 1) : '—');
        q('vsp').style.color = has(vs) && vs > 0.3 ? '#4caf50' : has(vs) && vs < -0.3 ? '#e53935' : '';
      } else horizon(canvas, u.pitch_deg, u.roll_deg);
      if (has(vs)) {
        const f = Math.min(1, Math.abs(vs) / TP_VS_FULL) * 50;
        bar.style.background = vs >= 0 ? '#43a047' : '#e53935';
        bar.style.top = vs >= 0 ? `${50 - f}%` : '50%'; bar.style.height = `${f}%`;
        put('vsn', (vs > 0 ? '+' : '') + num(vs, 1));
        q('vsn').style.color = vs > 0.3 ? '#43a047' : vs < -0.3 ? '#e53935' : '';
      } else { bar.style.height = '0'; put('vsn', '—'); q('vsn').style.color = ''; }
      put('spd', has(u.speed_ms) ? num(u.speed_ms * 3.6) : '—');
      put('alt', num(u.alt_asl_m));

      battery(u.volt_v, u.amp_a, u.mah);
    }
    // battery: big = volts per cell (cell count from the highest voltage seen)
    let shownBattery = null;
    function battery(v, amp, mah) {
      const cells = pack.series || maxCells, key = [v, amp, mah, cells, pack.series, pack.parallel, pack.mohm].join();
      if (key === shownBattery) return;
      shownBattery = key;
      const b = q('batt');
      if (!has(v) || v < 1) {
        q('cell').textContent = '—'; q('rest').textContent = ''; q('cell').title = ''; b.style.background = '';
        return;
      }
      const pc = v / cells;
      // big: volts per cell; below: amps (bigger) - mAh used. Units small.
      const unit = t => Object.assign(document.createElement('span'), { className: 'unit', textContent: t });
      q('cell').replaceChildren(`${num(pc, 2)}`, unit(' V'));
      const rest = [];
      if (has(amp)) rest.push(Object.assign(document.createElement('span'), { className: 'amp', textContent: num(amp, 1) }), unit(' A'));
      if (has(mah)) rest.push(rest.length ? '  -  ' : '', `${num(mah)} mAh`);
      q('rest').replaceChildren(...rest);
      q('cell').title = `Pack ${num(v, 1)} V`;
      // under load the voltage drops: add back current per cell x cell resistance
      const ampCell = has(amp) ? Math.max(0, amp) / pack.parallel : 0;
      const atRest = pc + ampCell * pack.mohm / 1000;
      const pct = cellPercent(atRest);
      b.title = `About ${Math.round(pct)} % left: ${num(atRest, 2)} V per cell at rest`
        + (ampCell ? ` (${num(pc, 2)} V at ${num(ampCell, 1)} A per cell)` : '')
        + ` · ${pack.series ? `${cells}S${pack.parallel}P (config.ini [battery])` : `${cells} cells guessed from the voltage`}`;
      b.style.background = pct >= 66 ? '#1b7a1b' : pct >= 33 ? '#e65100' : '#b71c1c';
    }
    function setInvert(s) {   // s: the [horizon] and [battery] values from config.ini, via /api/telemetry
      if (!s) return;
      if (Number.isFinite(s.cells_series)) pack.series = s.cells_series;
      if (Number.isFinite(s.cells_parallel) && s.cells_parallel >= 1) pack.parallel = s.cells_parallel;
      if (Number.isFinite(s.cell_mohm)) pack.mohm = s.cell_mohm;
      inv.pitch = !!s.invert_pitch; inv.roll = !!s.invert_roll;
      const st = s.panel_style === 'classic' ? 'classic' : 'pfd';
      if (st !== style) { style = st; root.classList.toggle('pfdmode', st === 'pfd'); video.refit(); again(); }
    }
    const video = Video(root, q, again);
    ready = true;
    return { update, setFolded, setInvert, setScale, setTarget, heightAt, scaleFor, head };
  }
  // The video receiver's signal: kp_live's status (video_feed.radio_status()), once a second in the video stream, also
  // without a lock. The bar of the video window (only there, the user's choice): over the top of the picture, no
  // background, ending before the camera button. Kepyur's own app: full at 40 dB, weak under 15 (its 2-bar line).
  // No dB number on the bar.
  const SIG_FULL_DB = 40, SIG_WEAK_DB = 15;
  const SIG_TONES = { good: '#4caf50', weak: '#ffc107', lost: '#f44336' };
  const SIG_CH = '\u25ac';   // ▬, the middle thickness (the user's choice)
  // {level 0-1, tone}: lost = no lock (an empty bar), weak = under SIG_WEAK_DB or a picture kp_live calls poor
  function signalLevel(st) {
    if (!st.locked) return { level: 0, tone: 'lost' };
    const dbs = (st.snr || []).filter(x => typeof x === 'number' && isFinite(x));
    if (!dbs.length) return { level: 0, tone: 'weak' };
    const best = Math.max(...dbs);   // the better antenna
    return { level: Math.max(0, Math.min(1, best / SIG_FULL_DB)), tone: best < SIG_WEAK_DB || st.poor ? 'weak' : 'good' };
  }
  // the bar in n characters: [▬▬▬▬   ] (empty = blank, the user's choice)
  function signalText(level, n) {
    const k = Math.max(0, n - 2), f = Math.round(k * level);
    return '[' + SIG_CH.repeat(f) + ' '.repeat(k - f) + ']';
  }
  // The stats box of the video window ([video] stats): [label, value, muted]. As in Kepyur's app: FPS and LAT
  // only with a lock; CPU = how busy the demodulator is; DROP = data thrown away since the start, USB / decoder.
  function statsLines(st) {
    const ok = v => typeof v === 'number' && isFinite(v), on = !!st.locked;
    return [['FPS', on && ok(st.fps) ? st.fps.toFixed(1) : '—', !on],
      ['LAT', on && ok(st.lat) && st.lat > 0 ? Math.round(st.lat) + ' ms' : '—', !on],
      ['CPU', ok(st.cpu) ? Math.round(st.cpu * 100) + ' %' : '—', false],
      ['DROP', (st.drop || []).length ? st.drop.map(v => (ok(v) ? v : '—')).join(' / ') : '—', false]];
  }
  // No lock: kp_live sends no picture, so the picture shows made-up static, as Kepyur's app does: one grey noise
  // tile, moved to one of 8 places 20 times a second (its StaticView: 240 x 180, the same grain every time).
  const NOISE = { w: 240, h: 180, at: [] };
  function noiseTile(doc) {
    let seed = 1;
    const rnd = n => ((seed = (Math.imul(seed, 1103515245) + 12345) >>> 0) >>> 8) % n;
    const c = doc.createElement('canvas');
    c.width = NOISE.w; c.height = NOISE.h;
    const g = c.getContext('2d'), img = g.createImageData(NOISE.w, NOISE.h);
    for (let i = 0; i < NOISE.w * NOISE.h; i++) {
      const v = 20 + rnd(180);
      img.data[i * 4] = img.data[i * 4 + 1] = img.data[i * 4 + 2] = v; img.data[i * 4 + 3] = 255;
    }
    g.putImageData(img, 0, 0);
    if (!NOISE.at.length) for (let i = 0; i < 8; i++) NOISE.at.push([rnd(NOISE.w), rnd(NOISE.h)]);
    return c;
  }
  const STATIC_AFTER_MS = 300;   // no picture for this long and no lock: static

  // One picture at a time (the user's choice): while a video window is open (any page, any window), the flight
  // panels show no video, as when it is off; when it closes they show it again. Each video window says it is
  // there every second (BroadcastChannel to the other pages, the same mark for this page) and when it goes.
  const VideoWindows = (() => {
    const ch = 'BroadcastChannel' in window ? new BroadcastChannel('uavmap-video') : null;
    const panels = new Set(), wins = new Set();   // sync() of this page's flight panels, close() of its video windows
    const boxes = new Set();    // the stats box of this page's video windows: on or off at once (video_settings.js)
    let seen = -1e9;            // when a video window last said it is there (this page's clock)
    const open = () => performance.now() - seen < 3500;
    const tell = () => panels.forEach(f => f());
    function mark(on) { const was = open(); seen = on ? performance.now() : -1e9; if (was !== open()) tell(); }
    if (ch) ch.onmessage = e => {
      if (e.data && 'videoWindow' in e.data) mark(!!e.data.videoWindow);
      if (e.data && e.data.closeVideo) wins.forEach(f => f());
      if (e.data && 'stats' in e.data) boxes.forEach(f => f(!!e.data.stats));
    };
    // a video window: here(true) every second while open, here(false) when it closes
    const here = on => { mark(on); if (ch) ch.postMessage({ videoWindow: on }); };
    // a video button pressed while one is open, here or in another page: every video window closes
    const closeAll = () => { wins.forEach(f => f()); if (ch) ch.postMessage({ closeVideo: true }); mark(false); };
    return { open, here, closeAll, watch: f => panels.add(f), closer: f => wins.add(f), stats: f => boxes.add(f), unstats: f => boxes.delete(f) };
  })();
  let videoWin = null;   // the video window this page opened (the button opens it, or closes it when open)

  // FPV video (video_feed.py): the video button starts and stops the receiver (kp_live) in the app, by hand.
  // While it runs, every panel shows the video under its flight display; a folded panel shows none, and no panel
  // shows it while a video window is open. The video window (videoWindow(), alone = true) uses it too, with only
  // the button, the picture and the message. Timers and screen frames are those of the window the panel is in
  // (the video window may be another one, always on top).
  function Video(root, q, redraw, alone = false) {
    const btn = q('vid'), cv = q('vidc'), msg = q('vmsg'), pop = q('vpop');
    const doc = root.ownerDocument, win = doc.defaultView || window;
    if (pop) pop.onclick = toggleVideo;
    if (!alone) VideoWindows.watch(() => sync());
    let avail = false, running = false, soundOnly = false, error = null, ctrl = null, fitted = false, retry = null, img = null, d32 = null, ready = null, drawn = true;
    let sig = null, lastPic = -1e9, noise = null, noiseTimer = null, noiseN = 0, stats = false;   // the signal: see signalLevel()
    // nothing is fetched or drawn while the page is hidden (another tab, minimised) or the panel folded
    // (Quality = Sound only: no pictures come, the flight display stays)
    const showing = () => avail && running && !soundOnly && !doc.hidden && !root.classList.contains('collapsed') && (alone || !VideoWindows.open());
    // nothing shows through the picture: told so, the browser puts it on the screen for a fifth less (0.602)
    const ink = () => cv.getContext('2d', { alpha: false });
    let said = null;
    function say(t) { t = t || ''; if (t === said) return; said = t; msg.textContent = t; msg.style.display = t ? 'block' : 'none'; }
    function draw() {
      drawn = true;
      const f = ready;
      if (!f || !ctrl) return;
      if (cv.width !== f.w || cv.height !== f.h) { cv.width = f.w; cv.height = f.h; img = null; }
      const g = ink();
      if (!img) { img = g.createImageData(f.w, f.h); d32 = new Uint32Array(img.data.buffer); }
      const d = d32, n = f.w * f.h, p = f.pix;
      if (f.bpp === 1) for (let i = 0; i < n; i++) d[i] = 0xFF000000 | (p[i] * 0x010101);   // grey
      else { const p4 = new Uint32Array(p.buffer, p.byteOffset, n); for (let i = 0; i < n; i++) d[i] = p4[i] | 0xFF000000; }
      g.putImageData(img, 0, 0);
      fit();
      say('');
    }
    async function run(c) {
      say('Starting the video receiver…');
      const r = await fetch('/video/stream', { signal: c.signal, cache: 'no-store' });
      const rd = r.body.getReader();
      const head = new Uint8Array(16);
      let hn = 0, need = 0, have = 0, cur = null, spare = null, w = 0, h = 0, bpp = 0, kind = null, sbuf = null;
      for (;;) {
        const { value, done } = await rd.read();
        if (done) return;
        let i = 0;
        while (i < value.length) {
          if (hn < 16) {
            const k = Math.min(16 - hn, value.length - i);
            head.set(value.subarray(i, i + k), hn); hn += k; i += k;
            if (hn < 16) break;
            const dv = new DataView(head.buffer), magic = String.fromCharCode(...head.subarray(0, 4));
            have = 0;
            if (magic === 'UMS1') {   // the receiver's signal: JSON, its length in place of the picture number
              kind = 's'; need = dv.getUint32(12, true); sbuf = new Uint8Array(need);
            } else if (magic === 'UMV1') {
              kind = 'v'; w = dv.getUint16(4, true); h = dv.getUint16(6, true); bpp = dv.getUint8(8);
              need = w * h * bpp;
              if (!cur || cur.length !== need) { cur = new Uint8Array(need); spare = new Uint8Array(need); }
            } else throw new Error('not a video stream');
          }
          const k = Math.min(need - have, value.length - i);
          (kind === 's' ? sbuf : cur).set(value.subarray(i, i + k), have); have += k; i += k;
          if (have === need && kind === 's') {
            hn = 0;
            let st = null;
            try { st = JSON.parse(new TextDecoder().decode(sbuf)); } catch (e) { /* cut: the next one comes in a second */ }
            if (st) signal(st);
          } else if (have === need) {   // a whole picture: drawn at the next screen frame, older ones skipped
            lastPic = performance.now();
            ready = { w, h, bpp, pix: cur };
            [cur, spare] = [spare, cur];
            hn = 0;
            if (drawn) { drawn = false; win.requestAnimationFrame(draw); }
          }
        }
      }
    }
    // classic style: the video takes the height of the horizon and the line under it, so the panel keeps its
    // size (the flight display style keeps it by itself). Measured with the video off for a moment, not painted.
    function unfit() { const p = root.querySelector('.pfd'); if (p) p.style.height = ''; root.classList.remove('vidfix'); fitted = false; }
    function fit() {
      if (fitted || root.classList.contains('pfdmode') || !root.classList.contains('vidmode')) return;
      unfit();
      root.classList.remove('vidmode');
      const h = root.querySelector('.hz').offsetHeight + root.querySelector('.fl').offsetHeight;
      root.classList.add('vidmode');
      if (!h) return;   // not shown yet: at the next picture
      root.querySelector('.pfd').style.height = Math.max(60, h - root.querySelector('.strip').offsetHeight) + 'px';
      root.classList.add('vidfix'); fitted = true;
    }
    function start() {
      if (ctrl) return;
      const c = ctrl = new AbortController();
      root.classList.add('vidmode');
      fit();
      run(c).catch(e => { if (e.name !== 'AbortError') console.warn('video:', e); }).finally(() => {
        if (ctrl !== c) return;   // turned off
        ctrl = null;
        c.abort();   // closes the connection (the browser keeps only a few open to the app)
        win.clearTimeout(retry);
        retry = win.setTimeout(check, 1000);   // stopped, or the page was away: look again
      });
      redraw();
    }
    function stop() {
      if (!ctrl && !root.classList.contains('vidmode')) return;
      win.clearTimeout(retry);
      if (ctrl) { const c = ctrl; ctrl = null; c.abort(); }
      ready = null;
      sig = null;
      noiseStop();
      root.classList.remove('vidmode');
      unfit();
      paintSignal();
      redraw();
    }
    // ---- the signal (signalLevel()): static without a lock, and in the video window the bar and the stats box
    function signal(st) {
      sig = st;
      if (!st.locked) noiseStart();
      paintSignal();
    }
    const noiseWanted = () => !!(ctrl && sig && !sig.locked && performance.now() - lastPic > STATIC_AFTER_MS);
    function noiseStart() {
      if (noiseTimer || !noiseWanted()) return;
      noiseTimer = win.setInterval(noiseFrame, 50);
      noiseFrame();
    }
    function noiseStop() { if (noiseTimer) win.clearInterval(noiseTimer); noiseTimer = null; }
    function noiseFrame() {
      if (!noiseWanted()) return noiseStop();   // pictures again (they draw themselves), or off
      const g = ink();
      if (!noise || noise.g !== g) noise = { g, pat: g.createPattern(noiseTile(doc), 'repeat') };
      const s = Math.max(cv.height / NOISE.h, 1), [x, y] = NOISE.at[noiseN = (noiseN + 1) & 7];
      noise.pat.setTransform(new win.DOMMatrix().translate(x * s, y * s).scale(s));
      g.imageSmoothingEnabled = false;   // the grain stays hard
      g.fillStyle = noise.pat;
      g.fillRect(0, 0, cv.width, cv.height);
      say('');
      fit();
    }
    // The bar: over the top of the picture, no background; the title strip of an installed app is only for dragging
    const wco = alone && win.navigator ? win.navigator.windowControlsOverlay : null;
    const bar = alone ? q('vsig') : null, box = alone ? q('vst') : null;   // (the title strip: panel.css .vw.wco)
    const widths = new Map();   // font -> width of one ▬
    function charWidth(el) {
      const font = win.getComputedStyle(el).font;
      if (!widths.has(font)) {
        const p = doc.createElement('span');
        p.style.cssText = 'position:absolute;visibility:hidden;white-space:pre';
        p.textContent = SIG_CH.repeat(20);
        el.appendChild(p);
        widths.set(font, p.getBoundingClientRect().width / 20 || 0);
        p.remove();
      }
      return widths.get(font);
    }
    function paintSignal() {
      if (!alone) return;
      const on = !!(sig && ctrl && root.classList.contains('vidmode'));
      root.classList.toggle('wco', !!(wco && wco.visible));
      root.classList.toggle('sig', on);
      bar.textContent = '';
      if (on) {
        const { level, tone } = signalLevel(sig), cw = charWidth(bar);
        const n = cw ? Math.max(3, Math.floor(bar.clientWidth / cw)) : 3;
        bar.textContent = signalText(level, n);
        bar.style.color = SIG_TONES[tone];
      }
      // the stats box ([video] stats): only in the video window, on the picture's top left
      box.hidden = !(on && stats);
      if (!box.hidden) {
        box.replaceChildren(...statsLines(sig).map(([l, v, muted]) => {
          const d = doc.createElement('div');
          d.textContent = l.padEnd(5) + v;
          if (muted) d.className = 'mut';
          return d;
        }));
      }
    }
    if (alone) {
      win.addEventListener('resize', paintSignal);
      if (wco) wco.addEventListener('geometrychange', paintSignal);
      paintSignal();   // the title strip at once: the window is dragged by it
    }
    function sync() {
      btn.style.display = avail ? '' : 'none';
      if (pop) {
        pop.style.display = avail ? '' : 'none';
        pop.classList.toggle('on', VideoWindows.open());
        pop.title = VideoWindows.open() ? 'Close the video window (the video comes back here)'
          : 'The FPV video in its own window, always on top (Chrome or Edge); the video leaves this panel';
      }
      root.classList.toggle('vidavail', avail);
      root.classList.toggle('vidsound', avail && running && soundOnly);
      btn.classList.toggle('on', avail && running);
      // it failed: why is in the app's terminal and its log; here only under the mouse on the button (the user's choice)
      btn.title = running ? 'Stop the video receiver' : 'Start the video receiver (FPV video, config.ini [video])' + (error ? `\nLast time: ${error}` : '');
      if (showing()) start(); else stop();
      if (!ctrl) say('');
    }
    let closed = false;
    function showStats(st) { if (st !== stats) { stats = st; paintSignal(); } }
    if (alone) VideoWindows.stats(showStats);   // switched in the settings popup: at once, no restart, no wait
    function got(s) {
      if (closed) return;
      avail = !!s.available; running = !!s.running; soundOnly = !!s.sound_only; error = s.error;
      showStats(!!(s.settings && s.settings.stats));
      sync();
    }
    btn.onclick = () => {
      btn.disabled = true;
      fetch('/api/video', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ on: !running }) })
        .then(r => r.json()).then(got).catch(() => {}).finally(() => { btn.disabled = false; });
    };
    doc.addEventListener('visibilitychange', () => sync());
    // every 2 s: another panel (or the map page) may have started or stopped it
    const check = () => fetch('/api/video').then(r => r.json()).then(got).catch(() => {});
    check();
    const timer = win.setInterval(check, 2000);
    // close(): its window is closing: no more pictures or questions (the receiver goes on: only its button stops it)
    const close = () => { closed = true; avail = false; win.clearInterval(timer); win.clearTimeout(retry); stop(); noiseStop(); VideoWindows.unstats(showStats); };
    return { showing: () => showing() && !!ctrl, sync, refit: () => { unfit(); fit(); }, close };
  }
  // The video window: always on top of the other windows where the browser can do it (Chrome, Edge: Document
  // Picture-in-Picture; the user's choice), else an ordinary window (/video). Pressed again: closed.
  function toggleVideo() {
    if (VideoWindows.open() || (videoWin && !videoWin.closed)) {
      if (videoWin && !videoWin.closed) videoWin.close();
      videoWin = null;
      VideoWindows.closeAll();
      return;
    }
    openVideo();
  }
  // Always on top (the user's choice), also when uavmap is installed as an app: Document Picture-in-Picture
  async function openVideo() {
    if (window.documentPictureInPicture) {
      try {
        const pip = await documentPictureInPicture.requestWindow({ width: 640, height: 512 });   // needs the click: first
        const d = pip.document, css = d.createElement('link');
        css.rel = 'stylesheet'; css.href = new URL('/panel.css', location.href).href;
        d.head.append(css); d.title = 'UAV video'; d.body.style.cssText = 'margin:0;background:#000';
        videoWindow(d.body, maximize);
        videoWin = pip;
        return;
      } catch (e) { console.warn('video window on top:', e); }
    }
    videoWin = window.open('/video', 'uavvideo', 'width=736,height=600');
  }

  // The maximize button of the window on top. The browser keeps such a window under about 80 % of the screen, draws
  // its frame itself and refuses full screen in it, so the video goes on in an ordinary window (/video) as big as the
  // screen, with the system's own maximize button beside its X; that one is not on top. false: it did not open.
  function maximize(pip) {
    const s = pip.screen, at = { left: s.availLeft || 0, top: s.availTop || 0, width: s.availWidth, height: s.availHeight };
    const big = pip.open(new URL('/video', location.href).href, 'uavvideo', Object.entries(at).map(([k, v]) => `${k}=${v}`).join(','));
    if (!big) return false;
    videoWin = big;
    return true;
  }

  // The FPV video alone, in its own window (/video, video.html): the picture as big as the window, the same
  // camera button (starts and stops the receiver for every panel), nothing over the picture.
  // grow = maximize(): only the window on top has that button, an ordinary one has it on its frame.
  function videoWindow(outer, grow = null) {
    const root = outer.ownerDocument.createElement('div');
    root.className = 'vw pfdmode';   // pfdmode: the picture is not fitted to a classic horizon
    root.innerHTML = `<div class="vtitle">UAV video</div><div class="vsig"></div>
<canvas class="vidc" width="720" height="576"></canvas><div class="off"></div><div class="vmsg"></div><div class="vst" hidden></div>
<button class="vid" title="FPV video (config.ini [video])" style="display:none">${HTML.match(/<svg[^]*?<\/svg>/)[0]}</button>
<button class="vmax" title="Maximize: an ordinary window as big as the screen (it does not stay on top)"${grow ? '' : ' hidden'}><svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><rect x="4" y="4" width="16" height="16"/></svg></button>`;
    outer.replaceChildren(root);
    const q = c => root.querySelector('.' + c);
    const v = Video(root, q, () => {}, true), win = outer.ownerDocument.defaultView;
    // minimised (hidden), it shows nothing: then the panels have the video
    let moved = false;   // the video went on in the big window: the flight panels do not get it in between
    const say = () => { if (!moved) VideoWindows.here(!win.document.hidden); };
    say();
    const beat = win.setInterval(say, 1000);
    win.document.addEventListener('visibilitychange', say);
    VideoWindows.closer(() => win.close());
    if (grow) q('vmax').onclick = () => { if (grow(win)) { moved = true; win.close(); } };
    win.addEventListener('pagehide', () => { win.clearInterval(beat); v.close(); if (!moved) VideoWindows.here(false); });
    return v;
  }

  return { create, videoWindow, stamp, age, pulled, WIDTH, signalLevel, signalText, statsLines };
})();
