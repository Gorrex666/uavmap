'use strict';
const $ = id => document.getElementById(id);
// ---- tracing (config.ini [debug] trace): what this page does goes to the app every 2 s
// (logs/trace_<date>.jsonl). If these reports stop, the app writes down that the page froze.
const TRACE = { on: true, buf: [], page: Math.random().toString(36).slice(2, 10), editsPending: 0, t0: Date.now() };
function trace(k, data) {
  if (!TRACE.on) return;
  TRACE.buf.push({ ms: Date.now() - TRACE.t0, k, ...data });
  if (TRACE.buf.length > 600) TRACE.buf.splice(0, 100);
}
window.addEventListener('error', e => trace('js_error', { msg: String(e.message), at: `${e.filename}:${e.lineno}:${e.colno}`,
  stack: e.error && e.error.stack ? String(e.error.stack).slice(0, 1500) : null }));
window.addEventListener('unhandledrejection', e => trace('js_rejection', { msg: String(e.reason && (e.reason.stack || e.reason.message) || e.reason).slice(0, 1500) }));
try { new PerformanceObserver(l => l.getEntries().forEach(x => { if (x.duration > 200) trace('long_task', { took_ms: Math.round(x.duration) }); })).observe({ entryTypes: ['longtask'] }); }
catch (e) { /* not supported */ }
function traceState() {
  let banner = '';
  try { banner = $('banner').textContent.slice(0, 120); } catch (e) { /* not built yet */ }
  return { mission: typeof M !== 'undefined' && !!M, wps: typeof M !== 'undefined' && M ? M.wps.length : 0,
    edited: typeof EDIT !== 'undefined' && !!EDIT, analyzing: typeof busy !== 'undefined' && busy,
    dragging: typeof wpDragging !== 'undefined' && wpDragging, edits_pending: TRACE.editsPending,
    popup: !!document.querySelector('.wppop'), banner, uptime_s: Math.round((Date.now() - TRACE.t0) / 1000) };
}
function traceSend(bye) {
  const body = JSON.stringify({ page: TRACE.page, bye: !!bye, events: TRACE.on ? TRACE.buf.splice(0) : [], state: traceState() });
  if (bye) { try { navigator.sendBeacon('/api/trace', new Blob([body], { type: 'application/json' })); } catch (e) { /* closing */ } return; }
  fetch('/api/trace', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body })
    .then(r => r.json()).then(r => { if (r && r.trace === false) { TRACE.on = false; TRACE.buf.length = 0; } else if (r) TRACE.on = true; })
    .catch(() => { /* app stopped */ });
}
setInterval(() => {
  if (unstick('watchdog')) render();
  traceSend(false);
}, 2000);
window.addEventListener('pagehide', () => traceSend(true));
trace('page_load', { agent: navigator.userAgent.slice(0, 120) });
const ROUTE_COL = ['#f5f5f5', '#ffa726', '#ff5252'], ROUTE_W = 2;   // route on the map: OK white, too close, would hit (+ 1 px dark edge each side); on the graph: TH().line
// home: helipad (dark disc, white ring with dark edge, white H), same family as the UAV icon
const HOME_SVG = `<svg width="28" height="28" viewBox="-14 -14 28 28" style="display:block">`
  + `<circle r="11" fill="#111" stroke="#000" stroke-width="5"/><circle r="11" fill="#111" stroke="#fff" stroke-width="2.5"/>`
  + `<text y="4.5" text-anchor="middle" fill="#fff" style="font:bold 12px sans-serif">H</text></svg>`;
// a fix can pause a few seconds with a healthy link (seen in a real mwp log)
const STALE_S = 10;
let M = null, uav = null, onRoute = null;
let EDIT = null;          // waypoint editor: {wps} while the edited route is checked again
// NEW = the open mission was started on the map (double-click, or the right-click menu). Until its
// first route check, which needs two waypoints, M is null and EDIT.wps is drawn by drawDraft().
// key, ground: the ground height at its home (the check's own takes over: M.home); placed: WP1 is on its way
let NEW = null;
let mapEmpty = true;      // nothing open and nothing being opened: a double click starts a mission
let unsaved = false;      // the open mission was changed and not saved since
let documentId = 0, selectionId = 0, flushPopup = null;
const editErrors = new Map();
let wpPopupRefresh = null;   // the open waypoint popup's clearance update (set by wpPopup)
let missionName = null;   // file name for Save
let viewSent = '', viewTimer = null, viewDraft = false, targetSet = false;   // shareView()
let wpDragging = false, renderAfterDrag = false, lastDragEvent = -1e9;
let dragWaiters = [], dragLine = null;   // dragLine: the dragged waypoint's legs, thin
function dragEnded() { return wpDragging ? new Promise(r => dragWaiters.push(r)) : Promise.resolve(); }
function dragFinished() {
  wpDragging = false;
  if (dragLine) { dragLine.remove(); dragLine = null; }
  dragWaiters.splice(0).forEach(f => f());
}
// A drag whose end never came (the marker would stay on the mouse) is ended 10 s after its last move, but never while
// a button or a finger is still down: a waypoint held still is not stuck. A release the page did not see (outside
// the window) shows in the next move without a button, or when the window loses the focus.
const held = new Set();
addEventListener('pointerdown', e => held.add(e.pointerId), true);
for (const k of ['pointerup', 'pointercancel']) addEventListener(k, e => held.delete(e.pointerId), true);
addEventListener('pointermove', e => { if (!e.buttons) held.delete(e.pointerId); }, true);
addEventListener('blur', () => held.clear());
function unstick(from) {
  if (!wpDragging || held.size || performance.now() - lastDragEvent <= 10000) return false;
  trace('drag_stuck', { since_s: Math.round((performance.now() - lastDragEvent) / 1000), from });
  dragFinished();
  return true;
}
let recheckDelayMs = 3000;   // config.ini [waypoints] recheck_delay_s
let onGraph = null;   // where the UAV is drawn on the graph: {d, asl, forward, inCorridor}
const GRAPH_NEAR_M = 30;   // shown on the graph within this distance of the route
let hover = null, hoverMark = null;
let LOS = null, losMsg = '', sel = null, peaks = [], ticket = 0;
let presetInfo = {}, losOn = true, losEst = null, losEstTimer = null, losEstTicket = 0;   // line of sight settings and estimate (0.5)
const PEAK_COL = '#ab47bc';   // peaks: one colour (not used by anything else), ranked by number
function peakSvg(n, size = 22) {   // numbered triangle, centred on its point
  return `<svg width="${size}" height="${size}" viewBox="-12 -12 24 24" style="display:block">`
    + `<path d="M0 -11 L10.5 8 L-10.5 8 Z" fill="${PEAK_COL}" stroke="#000" stroke-width="1.8" stroke-linejoin="round"/>`
    + `<text x="0" y="5.5" text-anchor="middle" fill="#fff" style="font:bold ${n > 99 ? 7 : 10}px sans-serif">${n}</text></svg>`;
}
// ---- themes: dark (default) and light, switched with the button at the bottom right ----
let LIGHT = false;
try { LIGHT = localStorage.getItem('uavmap-theme') === 'light'; } catch (e) { /* no storage */ }
const THEMES = {
  dark: { gridText: '#9e9e9e', gridLine: 'rgba(236,239,241,.28)', numOutline: '#161616', legend: '#bdbdbd', sel: '#b0bec5',
    cross: '#cfd8dc', line: ROUTE_COL, tick: '#9e9e9e', ok: '#66bb6a', caution: '#ffa726', bad: '#ef5350', uavHere: '#4fc3f7', peak: '#ce93d8',
    floor: '#9e9e9e', chart: '#161616' },
  light: { gridText: '#555', gridLine: 'rgba(0,0,0,.14)', numOutline: '#ffffff', legend: '#222', sel: '#455a64',
    cross: '#263238', line: ['#212121', '#e65100', '#c62828'], tick: '#808080', ok: '#2e7d32', caution: '#e65100', bad: '#c62828', uavHere: '#0277bd', peak: '#8e24aa',
    floor: '#808080', chart: '#fff' },
};
const TH = () => THEMES[LIGHT ? 'light' : 'dark'];
const LINK_TXT = ['OK', 'WEAK', 'LOST'];   // the link has no colour of its own: orange and red are the buildings'
// link shown as estimated % of packets received, from the dB margin, assuming Rayleigh
// fading (cautious): 20 dB ~ 99 %, 10 dB ~ 90 % (OK/weak), 0 dB ~ 37 % (weak/lost)
function linkPct(m) { return Math.round(100 * Math.exp(-Math.pow(10, -m / 10))); }
const PALETTE = ['000000', '0000FF', '00FFFF', 'FFFF00', 'FF0000'], ASL_MAX = 150;
const HOME_AGL = 2, IGNORE_M = 10, WEAK_DB = 10;
const RADIOS = [   // f MHz, TX dBm, TX/RX antenna dBi, RX sensitivity dBm
  { name: '2.4G control', f: 2440, tx: 20, gt: 2, gr: 2, sens: -108 },
  { name: '915M control', f: 915, tx: 24, gt: 2, gr: 2, sens: -112 },
  { name: '5.8G video', f: 5800, tx: 23, gt: 2, gr: 3, sens: -90 }];

// Leaflet moves every map square and every mark with a 3D transform, which makes each of them a layer of its own: with a
// mission open some 40, put together again for every picture while the map is dragged. The marks that stay where they
// are share one (0.602; `ownLayer`: a mark that moves by itself, 10 times a second), and in Firefox the squares of a
// map too. Not in Chrome: it would paint them all again at every zoom (measured: zooming slower, dragging the same).
const GRID_ADD = L.GridLayer.prototype._addTile, MARKER_SET = L.Marker.prototype._setPos;
if (L.Browser.gecko) L.GridLayer.include({
  _addTile(coords, container) {
    GRID_ADD.call(this, coords, container);
    const tile = this._tiles[this._tileCoordsToKey(coords)].el, at = L.DomUtil.getPosition(tile);
    tile.style.transform = ''; tile.style.left = at.x + 'px'; tile.style.top = at.y + 'px';
  },
});
L.Marker.include({
  _setPos(at) {
    MARKER_SET.call(this, at);
    if (this._icon && !this.options.ownLayer) this._icon.style.transform = `translate(${at.x}px,${at.y}px)`;
  },
});
const MAP_MAX_ZOOM = 22;   // closest zoom; city buildings are drawn sharp at every zoom
const ZOOM_STEP = 0.5;      // map zoom: half levels (16, 16.5, 17 …) for the wheel, + / − and the zoom bar
const ZOOM_BAR_MIN = 10;   // left end of the zoom bar (you can still zoom further out with the wheel or −)
const map = L.map('map', { zoomControl: false, preferCanvas: true, minZoom: 3, maxZoom: MAP_MAX_ZOOM,
  zoomSnap: ZOOM_STEP, zoomDelta: ZOOM_STEP, wheelPxPerZoomLevel: 200, doubleClickZoom: false }).setView([-34.603722, -58.381592], 13);   // starting view: the Obelisco, zoom 13
// background: black (default, buildings easiest to read) or OpenStreetMap streets
// Fixed drawing order of the map images, bottom to top, whatever order they are switched on:
// streets, Open Buildings roofs, city buildings (city data is more exact, so it stays on top).
const Z_STREETS = 0, Z_OPEN_BUILDINGS = 1, Z_OUTLINES = 2, Z_CITY = 3;
const streets = L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png',
  { maxZoom: MAP_MAX_ZOOM, maxNativeZoom: 19, zIndex: Z_STREETS, attribution: '&copy; OpenStreetMap contributors' });   // enlarged past 19, always at the bottom
const black = L.layerGroup();
let dark = true;
try { dark = localStorage.getItem('uavmap-bg') !== 'streets'; } catch (e) { /* storage unavailable */ }
(dark ? black : streets).addTo(map);
const routeLayer = L.layerGroup().addTo(map);
const cursor = L.circleMarker([0, 0], { radius: 12, color: '#fff', weight: 3, fill: false });
const layerControl = L.control.layers({ 'Black background': black, 'Streets (OpenStreetMap)': streets },
  { 'Route': routeLayer }, { autoZIndex: false }).addTo(map);   // keep the fixed Z_ order above
// zoom bar (bottom left of the map): grey line with a round knob and the current level
const ZoomBar = L.Control.extend({
  options: { position: 'bottomleft' },
  onAdd() {
    const box = L.DomUtil.create('div', 'zoombar');
    box.innerHTML = `<span class="zl">zoom</span><input type="range" min="${ZOOM_BAR_MIN}" max="${MAP_MAX_ZOOM}" step="${ZOOM_STEP}"><span class="zv"></span>`;
    L.DomEvent.disableClickPropagation(box); L.DomEvent.disableScrollPropagation(box);
    const bar = box.querySelector('input'), val = box.querySelector('.zv');
    const show = () => { const z = map.getZoom(); bar.value = z; val.textContent = z % 1 ? z.toFixed(1) : z; };
    bar.oninput = () => map.setZoom(+bar.value);
    map.on('zoomend', show); show();
    return box;
  },
});
new ZoomBar().addTo(map);
map.on('baselayerchange', e => {
  dark = e.layer === black;
  try { localStorage.setItem('uavmap-bg', dark ? 'black' : 'streets'); } catch (err) { /* ignore */ }
  setDark();
});
// live UAV: ring with a red dot at the exact GPS position, and a speed line that starts
// on the ring and points along the GPS course (longer = faster)
const UAV_RING_R = 11;          // ring radius in px (ring is 22 px across)
const UAV_DOT_R = 1.33;         // red centre dot radius in px (the exact GPS position)
const UAV_LINE_MIN = 6;         // stub shown when stopped or slow (last known direction)
const UAV_LINE_PER_MS = 1.5;    // extra px of line per m/s of ground speed
const UAV_LINE_MAX = 80;        // longest line (reached at about 50 m/s)
const UAV_ICON_PX = 2 * (UAV_RING_R + UAV_LINE_MAX + 6);   // icon box, centred on the position
function speedLine(ms) {
  return Math.min(UAV_LINE_MAX, UAV_LINE_MIN + UAV_LINE_PER_MS * Math.max(0, ms || 0));
}
const UAV_SVG = (() => {
  const c = UAV_ICON_PX / 2, r = UAV_RING_R;
  return `<svg width="${UAV_ICON_PX}" height="${UAV_ICON_PX}" viewBox="${-c} ${-c} ${UAV_ICON_PX} ${UAV_ICON_PX}">
 <g stroke-linecap="round" fill="none">
  <line class="sl" x1="0" y1="${-r}" x2="0" y2="${-r - UAV_LINE_MIN}" stroke="#000" stroke-width="5"/>
  <line class="sl" x1="0" y1="${-r}" x2="0" y2="${-r - UAV_LINE_MIN}" stroke="#fff" stroke-width="2.5"/>
  <circle r="${r}" stroke="#000" stroke-width="5"/><circle r="${r}" stroke="#fff" stroke-width="2.5"/>
 </g><circle r="${UAV_DOT_R}" fill="#e53935" stroke="#000" stroke-width="0.4"/></svg>`;
})();
const marker = L.marker([0, 0], { ownLayer: true, interactive: false, keyboard: false, zIndexOffset: 1000,
  icon: L.divIcon({ className: 'uavicon', iconSize: [UAV_ICON_PX, UAV_ICON_PX], iconAnchor: [UAV_ICON_PX / 2, UAV_ICON_PX / 2],
    html: UAV_SVG }) });
let uavCourse = 0, uavTurn = 0;   // uavTurn: shown angle, kept continuous so 359° -> 1° turns 2°, not back round
function noteCourse(u) {   // course is unreliable when standing still: keep the last one
  if (u && u.course_deg !== null && u.course_deg !== undefined && (u.speed_ms === null || u.speed_ms >= 1)) uavCourse = u.course_deg;
}
function placeUav(u, bad) {
  // aircraft labels show the bearing from the drone (static/adsb.js)
  if (window.ADSB) ADSB.setOrigin(u && u.lat !== null && u.lat !== undefined ? [u.lat, u.lon] : null);
  if (!u || u.lat === null) return marker.remove();
  marker.setLatLng([u.lat, u.lon]).addTo(map);
  noteCourse(u);
  const el = marker.getElement();
  if (!el) return;
  uavTurn += ((uavCourse - uavTurn) % 360 + 540) % 360 - 180;
  const icon = el.firstChild, turn = Math.round(2 * uavTurn) / 2, y2 = -Math.round(2 * (UAV_RING_R + speedLine(u.speed_ms))) / 2;
  if (icon._turn !== turn) {   // half degrees, half pixels: what cannot be seen is not drawn again
    // turned bit by bit (index.html .uavicon) only when positions come slowly: 60 pictures a second of the whole
    // window for as long as it turns. With a position every 0.1 or 0.2 s it turns as it moves, step by step.
    const now = performance.now(), smooth = now - (icon._turned || 0) > 350;
    icon._turned = now;
    if (icon._smooth !== smooth) { icon._smooth = smooth; icon.style.transition = smooth ? '' : 'none'; }
    icon._turn = turn;
    icon.style.transform = `rotate(${turn}deg)`;
  }
  if (icon._y2 !== y2) { icon._y2 = y2; el.querySelectorAll('.sl').forEach(l => l.setAttribute('y2', y2)); }
  el.classList.toggle('stale', !!bad);
}

function say(id, text, color) {   // an empty text hides the box (the route result box stays hidden until there is one)
  const box = $(id), key = `${text}|${color}`;
  if (box._said === key) return;   // in flight, many times a second the same: a text written again is laid out again
  box._said = key;
  box.textContent = text; box.style.background = color || '#37474f'; box.style.display = text ? '' : 'none';
}
// Home m ASL field = height of the ground station (line of sight and radio only);
// empty = the ground at home. Relative waypoint altitudes always use the ground at home.
function homeAlt() { const v = parseFloat($('home').value); return isFinite(v) ? v : (M ? M.home : NEW?.ground) ?? null; }
function homeGround() { return (M ? M.home : NEW?.ground) ?? homeAlt(); }

function show(m, fit = true) {
  M = m; onRoute = null; onGraph = null; EDIT = null;
  missionMenu(m);
  if (armMark) armMark.remove();   // the analysis for the new home is in: its H marker replaces it
  M.homePt = m.home_pt || { lat: m.wps[0].lat, lon: m.wps[0].lon, src: 'WP1' };   // older saves
  $('fake').style.display = m.fake ? 'block' : 'none';
  // a home set on a roof keeps its roof height (for line of sight); otherwise the field is cleared
  const keepAlt = homeOverride && homeOverride.alt != null && M.homePt
    && Math.abs(homeOverride.lat - M.homePt.lat) < 1e-7 && Math.abs(homeOverride.lon - M.homePt.lon) < 1e-7;
  const elevation = m.home_alt ?? (keepAlt ? homeOverride.alt : null);
  $('home').value = elevation == null ? '' : String(elevation);
  $('home').placeholder = m.home === null ? '?' : Math.round(m.home);
  if (fit) map.fitBounds([...m.wps.map(w => [w.lat, w.lon]), [M.homePt.lat, M.homePt.lon]], { padding: [30, 30] });
  homeInfo();
  render();
}
// the H mark (in routeLayer with the route; a home set on the map with no mission open: loneHome)
let loneHome = null;
function homeMark(h) {
  return L.marker([h.lat, h.lon], { keyboard: false, zIndexOffset: 800,
    icon: L.divIcon({ className: 'homeicon', iconSize: [28, 28], iconAnchor: [14, 14], html: HOME_SVG }) })
    .bindTooltip('Home', { direction: 'top', offset: [0, -12] });
}
function showLoneHome() {
  if (loneHome) loneHome.remove();
  loneHome = !M && !EDIT && homeOverride ? homeMark(homeOverride).addTo(map) : null;
}
function homeInfo() {
  showLoneHome();
  if (!M) {
    $('homeinfo').textContent = NEW ? `Home: ${homeOverride ? homeOverride.src : 'WP1'}`
      : homeOverride ? `Home: ${homeOverride.src} (used when a mission is checked)` : 'Home: from mission file, else WP1';
    return;
  }
  const h = M.homePt, d = map.distance([h.lat, h.lon], [M.wps[0].lat, M.wps[0].lon]);
  $('homeinfo').textContent = `Home: ${h.src}` + (h.src === 'WP1' ? '' : `, ${Math.round(d)} m from WP1`);
}

// obstacle top (m ASL) for one sample, from the chosen building source
function obsFor(p, src) {
  if (p.ob === undefined) return p.obs ?? null;            // mission saved by an older version
  const c = p.city_h === null || p.ground === null ? null : p.ground + p.city_h;
  const ground = p.ground ?? -Infinity;
  if (src === 'ob' || !p.cov) return p.ob == null ? null : Math.max(p.ob, ground);
  if (src === 'city' && p.cov === 2) return c === null ? null : Math.max(ground, c);
  const v = [p.ob, ground, c].filter(x => x !== null && isFinite(x));   // edge of city data, or "highest"
  return v.length ? Math.max(...v) : null;
}
function source() { return $('src').value; }

// Graph profile: what the route line itself crosses (alerts keep using the 20 m corridor).
// City data: footprints cut exactly against the route; Open Buildings: a 1 m strip per sample.
function exactProfile() {
  const src = source(), pts = M.pts, exact = M.city_line !== undefined, last = pts.length - 1;
  if (M.barsOf === src) return;   // done before: nothing else changes them
  M.barsOf = src;
  const bars = M.bars = [];    // d_from, d_to, top ASL of each bar drawn on the graph, one after the other
  for (let i = 0; i <= last; i++) {
    const p = pts[i], a = i ? pts[i - 1].to : p.d, b = i < last ? (p.d + pts[i + 1].d) / 2 : p.d;
    p.from = a; p.to = b;      // the part of the route this sample stands for
    if (!exact) { p.lineTop = p.obs; if (p.obs !== null) bars.push(a, b, p.obs); continue; }
    const obLine = p.ob_line ?? p.ob, ground = p.ground;
    const useCity = src !== 'ob' && p.cov >= 1;
    const useOb = !useCity || p.cov === 1 || src === 'max';
    const base = useOb ? Math.max(obLine ?? -Infinity, ground ?? -Infinity) : ground;
    p.lineTop = base === null || base === undefined || !isFinite(base) ? null : base;
    if (p.lineTop !== null) bars.push(a, b, p.lineTop);
  }
  if (!exact || src === 'ob') return;
  // each crossed building at its exact position and width, on the ground of the sample under it
  if (!M.city_line.sorted) { M.city_line.sort((x, y) => x[0] - y[0]); M.city_line.sorted = true; }
  let i = 0;
  for (const [d0, d1, h] of M.city_line) {
    while (i < last && pts[i].to < d0) i++;
    for (let j = i; j <= last && pts[j].from <= d1; j++) {
      const p = pts[j];
      if (!(p.cov >= 1) || p.ground === null) continue;
      const from = Math.max(d0, p.from), to = Math.min(d1, p.to);
      if (to < from) continue;
      const top = p.ground + h;
      bars.push(from, to, top);
      if (p.lineTop === null || top > p.lineTop) p.lineTop = top;
    }
  }
}

function render() {
  unstick('render');
  const t0 = performance.now();
  try { renderNow(); } finally {
    const took = Math.round(performance.now() - t0);
    if (took > 100) trace('render_slow', { took_ms: took, wps: M ? M.wps.length : 0, pts: M && M.pts ? M.pts.length : 0 });
    if (M) shareView();
  }
}
// Each sample stands for the route from halfway to its neighbours: that place (lat, lon) after sample i.
function halfway(i) {
  const p = M.pts[i], q = M.pts[i + 1], wrap = v => (v + 180 - 360 * Math.floor((v + 180) / 360)) - 180;
  const to = q.lon - p.lon, lon = p.lon + (Math.abs(to) > 180 ? wrap(to) : to) / 2;
  return [(p.lat + q.lat) / 2, Math.abs(lon) > 180 ? wrap(lon) : lon];
}
// The part of the route of samples i to k as a line: its ends, every waypoint, and a point every
// ROUTE_EVERY samples (200 m), so a long leg lies on the map as all its samples do.
const ROUTE_EVERY = 100;
function routeLine(i, k) {
  const pts = M.pts, last = pts.length - 1, out = [];
  if (i > 0) out.push(halfway(i - 1));
  for (let j = i; j <= k; j++) {
    const p = pts[j], jump = j < last && Math.abs(pts[j + 1].lon - p.lon) > 180;   // the date line
    if (j === 0 || j === last || p.t === 0 || p.t === 1 || j % ROUTE_EVERY === 0 || jump || (j && Math.abs(p.lon - pts[j - 1].lon) > 180)) out.push([p.lat, p.lon]);
    if (jump && j < k) { const h = halfway(j); out.push(h); }
  }
  if (k < last) out.push(halfway(k));
  return out;
}
// ---- the radio link on the route line (0.588, the user's choice of four sketches) ----
// The same signs wherever the route is drawn (0.608, the user's choice of four sketches): map, graph, "Worst for
// radio". The kind of line is the radio, its colour is the buildings (orange too close, red would hit), purple is a
// radio obstacle and its shadow. Nothing else may use them.
// Whole line = full signal. Weak: dashes, the gaps between them grow from GAP_MIN to GAP_MAX as the signal gets
// weaker. Lost: very fine dots, close together (0.609, the user's choice of sketches: nothing like the dashes). The
// colour stays the one of the buildings (white, orange, red); orange and red go on as a thin line between the dashes,
// and their dots are thicker, so that warning is never broken. No line of sight yet: whole, as without radio.
// All lengths in pixels of the screen, at every zoom. One mark covers many samples when zoomed out: it shows the
// worst of them. Legs flown twice (there and back, a JUMP) are one line, with the worse signal of the two: the
// dashes of one would fill the gaps of the other.
const DASH = 14, GAP_MIN = 6, GAP_MAX = 12, DOT_EVERY = 4.5;
const DOT_R = [1.1, 1.8, 1.8];   // how thick the dots are: white, orange, red
const UNCHECKED = { color: '#fff', weight: 1, opacity: .9, interactive: false };   // a route not checked yet
const LOST = 2;
function weakness(p) {   // 0 full signal ... 1 nearly lost (also: not known, missing terrain), LOST
  if (!LOS) return 0;
  return p.lst === 2 ? LOST : p.link === null ? 1 : Math.min(1, Math.max(0, 1 - p.link / WEAK_DB));
}
function signalLegs(merge = true) {   // per leg of the route: its line on the map, how weak and which colour every sample is
  // of: the samples its line is drawn through. The graph shows every leg by itself, also one flown twice (merge false)
  const legs = [], seen = new Map(), pts = M.pts;
  for (let i = 0, k; i < pts.length; i = k) {
    for (k = i + 1; k < pts.length && pts[k].leg === pts[i].leg;) k++;
    const n = k - i, weak = new Float32Array(n), st = new Uint8Array(n);
    for (let j = 0; j < n; j++) { weak[j] = weakness(pts[i + j]); st[j] = pts[i + j].st; }
    const ends = [M.wps[pts[i].leg], M.wps[pts[i].leg + 1]].map(w => `${w.lat},${w.lon}`);
    const same = seen.get(ends.join()), back = seen.get([...ends].reverse().join()), old = same || back;
    if (old && merge) {
      for (let j = 0; j < n; j++) {
        const at = n < 2 ? 0 : Math.round((same ? j : n - 1 - j) * (old.weak.length - 1) / (n - 1));
        old.weak[at] = Math.max(old.weak[at], weak[j]); old.st[at] = Math.max(old.st[at], st[j]);
      }
      continue;
    }
    const from = i ? i - 1 : 0, line = [], at = [], of = [];   // from the waypoint (the last sample of the leg before)
    for (let j = from; j < k; j++) if (j === from || j === k - 1 || (j - from) % ROUTE_EVERY === 0) { line.push([pts[j].lat, pts[j].lon]); at.push(j - i); of.push(j); }
    const leg = { line, at, of, weak, st };
    seen.set(ends.join(), leg); legs.push(leg);
  }
  return legs;
}
// The marks of one leg. len: where each point of its line is, in pixels along it. -> [{s, e: the part of the line it
// stands for, s0, s1: the dash in the middle of it (or the row of dots), st, dot: how many dots, 0 = a dash}]
function signalMarks({ at, weak, st }, len) {
  const n = weak.length, end = len[len.length - 1], to = new Float64Array(n), out = [];   // to: where sample j ends
  for (let j = 0, v = 1; j < n; j++) {   // halfway to the next one
    const x = Math.min(j + .5, n - 1);
    while (v < at.length - 1 && at[v] < x) v++;
    to[j] = j === n - 1 || at.length < 2 ? end : len[v - 1] + (len[v] - len[v - 1]) * (x - at[v - 1]) / (at[v] - at[v - 1]);
  }
  for (let j = 0, s = 0, left = 0; j < n;) {   // left: colour of a piece too short to see (under 3 pixels), part of the next mark
    if (weak[j] === 0) {
      let k = j;
      while (k + 1 < n && weak[k + 1] === 0 && st[k + 1] === st[j]) k++;
      if (to[k] - s < 3 && k + 1 < n && weak[k + 1] > 0) { left = Math.max(left, st[j]); j = k + 1; continue; }
      if (to[k] > s) out.push({ s, e: to[k], s0: s, s1: to[k], st: st[j], dot: 0 });
      s = Math.max(s, to[k]); j = k + 1;
      continue;
    }
    let k = j, worst = weak[j], colour = Math.max(st[j], left), e = s + DOT_EVERY;
    const take = () => { worst = Math.max(worst, weak[k]); colour = Math.max(colour, st[k]); };
    while (k + 1 < n && to[k] < e) { k++; take(); }
    const lost = worst === LOST;
    if (lost) {   // all of a lost part is one row of dots
      if (weak[k] === LOST && st[k] === colour) { while (k + 1 < n && weak[k + 1] === LOST && st[k + 1] === colour) k++; e = Math.max(e, to[k]); }
    } else {
      e = s + DASH + GAP_MIN + (GAP_MAX - GAP_MIN) * worst;
      while (k + 1 < n && to[k] < e) {   // the rest of the gap; a lost part in it starts with its dots
        if (weak[k + 1] === LOST) { e = to[k]; break; }
        k++; take();
      }
    }
    e = Math.min(e, end);
    const gap = lost ? 0 : Math.max(0, e - s - DASH) / 2;   // half of it on each side: the first gap is where the signal gets weak
    out.push({ s, e, s0: s + gap, s1: e - gap, st: colour, dot: lost ? Math.max(1, Math.round((e - s) / DOT_EVERY)) : 0 });
    s = e; left = 0;
    while (j < n && to[j] <= s) j++;
    if (s >= end) break;
  }
  return out;
}
const WARN_W = 1.8;   // the thin line that goes on between the dashes of a warning
function signalDrawn(leg, ring) {   // ring: its line in pixels
  const len = [0];
  for (let k = 1; k < ring.length; k++) len.push(len[k - 1] + Math.hypot(ring[k].x - ring[k - 1].x, ring[k].y - ring[k - 1].y));
  return { ring, len, marks: signalMarks(leg, len) };
}
function drawSignal(g, drawn, colours, weight, inView = () => true) {
  g.save(); g.lineJoin = 'round'; g.lineCap = 'butt';
  for (const st of [0, 1, 2]) {   // warnings last: on top
    const thick = new Path2D(), thin = new Path2D(), dots = new Path2D();
    for (const { ring, len, marks } of drawn) {
      let v = 1;
      const go = s => { while (v < len.length - 1 && len[v] < s) v++; };
      const at = s => { const a = ring[v - 1], b = ring[v] || a, t = len[v] > len[v - 1] ? (s - len[v - 1]) / (len[v] - len[v - 1]) : 0; return [a.x + (b.x - a.x) * t, a.y + (b.y - a.y) * t]; };
      const line = (path, s0, s1) => { go(s0); const keep = v; path.moveTo(...at(s0)); while (v < len.length - 1 && len[v] < s1) { path.lineTo(ring[v].x, ring[v].y); v++; } path.lineTo(...at(s1)); v = keep; };
      for (const m of marks) {
        if (m.st !== st) continue;
        go(m.s);
        if (m.e - m.s < 50 && !inView(at(m.s))) continue;
        if (!m.dot) { if (st) line(thin, m.s, m.e); line(thick, m.s0, m.s1); continue; }
        const keep = v, step = (m.s1 - m.s0) / m.dot, r = DOT_R[st];
        for (let k = 0; k < m.dot; k++) {
          const s = m.s0 + (k + .5) * step;
          go(s);
          const [x, y] = at(s);
          if (inView([x, y])) { dots.moveTo(x + r, y); dots.arc(x, y, r, 0, 7); }
        }
        v = keep;
      }
    }
    g.strokeStyle = g.fillStyle = colours[st];
    g.lineWidth = WARN_W; g.stroke(thin); g.lineWidth = weight; g.stroke(thick); g.fill(dots);
  }
  g.restore();
}
const SignalLine = L.Polyline.extend({   // drawn by itself on the map's canvas
  options: { interactive: false, weight: ROUTE_W, opacity: 1 },
  initialize(legs) { this._legs = legs; L.setOptions(this, {}); this._setLatLngs(legs.map(l => l.line)); },
  _project() {
    L.Polyline.prototype._project.call(this);
    this._drawn = this._rings.map((ring, i) => signalDrawn(this._legs[i], ring));
  },
  _update() { if (this._map) this._updatePath(); },
  _updatePath() {
    const R = this._renderer;
    if (!R._drawing) return;
    const g = R._ctx, box = R._bounds.pad(0.1);
    g.save(); g.globalAlpha = this.options.opacity;
    drawSignal(g, this._drawn, ROUTE_COL, this.options.weight, at => box.contains(at));
    g.restore();
  },
});
// What a redraw needs of every sample: height above the obstacles, state. A long route has 50,000 of them, and
// most redraws (an edit was sent, the buildings of the radio obstacles came) change none.
function clearances(src, margin) {
  const wps = M.wps, key = `${src}|${margin}|${wps.map(w => w.asl)}`;
  if (M.clear?.key === key) return M.clear;
  const legs = {}, cov = [0, 0, 0];
  let min = Infinity, missing = 0, sus = 0;
  for (const p of M.pts) {
    const a = wps[p.leg].asl, obs = p.obs = obsFor(p, src), plan = p.plan = a + (wps[p.leg + 1].asl - a) * p.t;
    const clr = p.clr = obs === null ? null : plan - obs;
    p.st = clr === null ? 1 : clr < 0 ? 2 : clr < margin ? 1 : 0;
    cov[p.cov]++;
    if (p.cov && p.suspect > sus) sus = p.suspect;
    if (clr === null) { missing++; continue; }
    if (clr < min) min = clr;
    if (!legs[p.leg] || clr < legs[p.leg].clr) legs[p.leg] = p;
  }
  graphVer++;
  return M.clear = { key, legs, cov, min, missing, sus };
}
// The checked route on the map, made again only when a sample changed. It stays below everything added later.
function drawRoute(opacity) {
  const old = M.lines, lk = M.radio?.lk;
  if (!old || old.of !== M.clear || old.lk !== lk || !old.on.every(l => routeLayer.hasLayer(l))) {
    old?.on.forEach(l => routeLayer.removeLayer(l));
    M.lines = { of: M.clear, lk, opacity: 1, on: [
      L.polyline(routeLine(0, M.pts.length - 1), { color: '#000', weight: ROUTE_W + 2, interactive: false }).addTo(routeLayer),
      new SignalLine(signalLegs()).addTo(routeLayer)] };
  }
  if (M.lines.opacity !== opacity) M.lines.on.forEach(l => l.setStyle({ opacity }));
  M.lines.opacity = opacity;
}
function wpNumber(i) { return (M.wps[i]?.wp_index ?? i) + 1; }
function renderNow() {
  losButton();
  if (!M) return drawDraft();
  if (wpDragging) { renderAfterDrag = true; return; }   // a waypoint is being dragged: redraw when it is dropped
  const home = homeAlt(), ground = homeGround(), margin = parseFloat($('clr').value) || 0, mode = $('mode').value;
  routeLayer.eachLayer(l => { if (!M.lines?.on.includes(l)) routeLayer.removeLayer(l); });
  $('report').textContent = ''; $('sec-report').classList.add('has');
  if (home === null || ground === null) { routeLayer.clearLayers(); $('sec-home').open = true; return say('banner', 'No home altitude: type it in "Home m ASL"', '#b71c1c'); }
  const setAltitude = w => { w.asl = (mode === 'asl' || (mode === 'auto' && (w.p3 & 1))) ? w.alt : ground + w.alt; };
  M.wps.forEach(setAltitude);
  M.edit_wps?.forEach(setAltitude);
  const src = source(), { min, missing, legs, cov } = clearances(src, margin);
  let sus = M.clear.sus;
  // route: dark edge first (all of it), then the line on top: white OK, orange caution, red unsafe;
  // whole where the radio link is good, dashes and dots where it is not
  radioNow(home);
  drawRoute(EDIT ? 0.3 : 1);
  // waypoints: drag to move, click for the altitude popup (editor below)
  if (EDIT) L.polyline(EDIT.wps.map(w => [w.lat, w.lon]), UNCHECKED).addTo(routeLayer);   // edited, new check not in yet: old route faded, new one thin
  drawWps(EDIT ? EDIT.wps : M.edit_wps || M.wps);
  homeMark(M.homePt).addTo(routeLayer);
  const worst = Object.values(legs).filter(p => p.st > 0).sort((a, b) => a.clr - b.clr);
  const unsafe = worst.filter(p => p.st === 2).length;
  if (unsafe) say('banner', `UNSAFE: below obstacles on ${unsafe} leg(s)`, '#b71c1c');
  else if (!M.result_version && !M.fake) say('banner', 'OLDER CHECK · Recheck this mission with the current version before relying on it.', '#e65100');
  else if (missing) say('banner', `INCOMPLETE: no data at ${missing} point(s)`, '#e65100');
  else if (worst.length) say('banner', `CAUTION: under ${margin} m on ${worst.length} leg(s)`, '#e65100');
  else say('banner', `CLEAR: minimum ${Math.round(min)} m`, '#1b5e20');
  if (EDIT) say('banner', 'EDITED: checking the route…');
  const line = t => { const d = document.createElement('div'); d.textContent = t; $('report').appendChild(d); };
  line(`${M.wps.length} WPs, ${(M.total / 1000).toFixed(2)} km, ground at home ${Math.round(ground)} m ASL`
    + (Math.round(home) !== Math.round(ground) ? `, ground station ${Math.round(home)} m ASL` : '') + `, preset ${M.preset || '?'}`);
  if (M.pts[0].cov !== undefined) {
    const pct = k => Math.round(100 * cov[k] / M.pts.length);
    if (!M.city) line('City data not installed: Open Buildings only');
    else if (src !== 'ob') line(`Buildings: city data ${pct(2)}%, city edge (highest of both) ${pct(1)}%, Open Buildings ${pct(0)}% of route`);
    sus = src === 'ob' ? 0 : Math.max(sus, (LOS && LOS.suspect) || 0);
    if (sus) line(`Check: city data has a ${Math.round(sus)} m structure near the route (probably a data error, kept to be safe)`);
  }
  if (M.edit_wps) line('JUMP route shown in execution order. Repeated visits use the same waypoint number. Infinite loops show one repeated cycle.');
  const atHome = (M.edit_wps || M.wps).flatMap((w, i) => (w.at_home ? ['WP' + (i + 1)] : []));
  if (atHome.length) line(`${atHome.join(', ')}: fly-by-home, checked at home (INAV ignores the position in the file)`);
  if (M.rth) line('RTH: the flight home is not checked. INAV flies it at its own RTH altitude.');
  worst.forEach(p => line(`WP${wpNumber(p.leg)}→${wpNumber(p.leg + 1)}: ${Math.round(p.clr)} m at ${(p.d / 1000).toFixed(2)} km (obstacle ${Math.round(p.obs)}, plan ${Math.round(p.plan)})`));
  exactProfile();
  extras(home, line);
  osd();
  live();
  if (wpPopupRefresh) wpPopupRefresh();
}

function rayGeom(h0, tg) {
  const kx = 111320 * Math.cos(h0.lat * Math.PI / 180), ky = 110574;
  const dx = (tg.lon - h0.lon) * kx, dy = (tg.lat - h0.lat) * ky;
  return { D: Math.hypot(dx, dy) };
}
function J(v) { return v > -0.78 ? 6.9 + 20 * Math.log10(Math.sqrt((v - 0.1) * (v - 0.1) + 1) + v - 0.1) : 0; }
// A ray's obstacle profile, as unpackLos() keeps it: the height at every step of `step` metres,
// h[at .. at + n - 1] in decimetres above sea level (GAP: no terrain data), end = its length in m.
// The worst knife edge is looked for at every boundary between two steps (x = k * step, the higher
// of both). A ray of 10 km has 2,000 of them, and a redraw asks about 60 times per ray: so the
// highest place of every BLOCK of them, and of every GROUP of blocks, is kept too (top, topG, with
// the earth bulge), and those that cannot hold the worst edge are left out at once. Checks saved by
// the first versions have points {d, H} instead.
const GAP = -32768, BLOCK = 16, GROUP = 8, EMPTY_PROF = { d: new Float64Array(0), H: new Float64Array(0) };
const bulge = (x, D) => x * (D - x) / 1.7e7;   // 2 x 8,500 km: earth radius with refraction
function stepProf(h, at, n, step, end) {
  return { h, at, n, step, end, high: null, highAt: 0, gap: false, top: null, topG: null, incomplete: false };
}
// once per ray, when it is first needed
function prepare(P) {
  const { h, at, n, step, end } = P, m = Math.ceil(n / BLOCK), top = new Float64Array(m);
  let gap = P.gap;
  for (let q = 0, i = at, before = GAP; q < m; q++) {
    const stop = Math.min(i + BLOCK, at + n), x1 = q * BLOCK * step, x2 = x1 + BLOCK * step;
    let high = before, low = 0;   // a block's first place is the boundary with the step before it
    if (P.high) high = P.high[P.highAt + q];   // the app has looked already
    else {
      for (; i < stop; i++) {
        const v = h[i];
        if (v > high) high = v;
        if (v < low) low = v;
      }
      before = h[i - 1];
      if (low <= GAP) gap = true;
    }
    // + 1 mm: the page's ray may be up to 5 cm longer than the saved one
    top[q] = high / 10 + bulge(x2 < end / 2 ? x2 : x1 > end / 2 ? x1 : end / 2, end) + 0.001;
  }
  if (gap) {   // missing terrain must never read as 0 m; only next to both ends it does not matter
    for (let k = 0; k < n; k++)
      if (h[at + k] <= GAP && Math.min((k + 1) * step, end) > IGNORE_M && k * step < end - IGNORE_M) P.incomplete = true;
  }
  P.topG = new Float64Array(Math.ceil(m / GROUP)).fill(-1e9);
  for (let q = 0; q < m; q++) if (top[q] > P.topG[Math.floor(q / GROUP)]) P.topG[Math.floor(q / GROUP)] = top[q];
  P.top = top;
}
// Can no place between x1 and x2, at most `top` high, beat the worst edge so far (lim, see worstEdge)?
// Its highest place against the lowest place of the line, where it counts most.
function tooLow(top, x1, x2, dA, hA, dB, slope, lim) {
  const a1 = x1 - dA, a2 = x2 - dA, over = top - hA - (slope > 0 ? slope * a1 : slope * a2);
  if (over <= 0 && lim > 0) return true;
  const p1 = a1 * (dB - x1), p2 = a2 * (dB - x2);
  if (over > 0) return lim > 0 && over * over < lim * (p1 < p2 ? p1 : p2) * (1 - 1e-9);
  const half = (dB - dA) / 2, p = a1 <= half && a2 >= half ? half * half : p1 > p2 ? p1 : p2;
  return -over * over < lim * p * (1 + 1e-9);
}
// Worst knife edge between two points of the path (dA, hA) -> (dB, hB) of a ray D m long, not
// nearer than ignA, ignB to them. Written into out: v (-99: none), x, height (with the earth bulge),
// H (without), k (its step). first: the step where it probably is (the last answer for this ray):
// its block is looked at before the others.
// Compared without roots or divisions: v grows with h |h| / (d1 d2), h = height above the line.
function worstEdge(out, P, D, dA, hA, dB, hB, lam, ignA, ignB, first) {
  out.v = -99; out.k = -1; out.x = out.height = out.H = null;
  if (!P.h) return worstPoint(out, P, D, dA, hA, dB, hB, lam, ignA, ignB);
  const { h, at, step, top } = P, left = dA + ignA, right = dB - ignB, slope = (hB - hA) / (dB - dA);
  let k0 = Math.max(1, Math.floor(left / step)), k1 = Math.min(P.n - 1, Math.ceil(right / step));
  while (k0 * step <= left) k0++;
  while (k1 * step >= right) k1--;
  const q0 = Math.floor(k0 / BLOCK), q1 = Math.floor(k1 / BLOCK), start = first >= k0 && first <= k1 ? Math.floor(first / BLOCK) : -1;
  let bk = -1, lim = 0;   // lim: h |h| / (d1 d2) of the best so far
  for (let i = start < 0 ? q0 : q0 - 1; i <= q1; i++) {
    let q = i;
    if (i < q0) q = start;
    else if (i === start) continue;
    else if (bk >= 0) {
      if (i % GROUP === 0 && i > q0 && i + GROUP <= q1
        && tooLow(P.topG[i / GROUP], i * BLOCK * step, ((i + GROUP) * BLOCK - 1) * step, dA, hA, dB, slope, lim)) { i += GROUP - 1; continue; }
    }
    const a = q * BLOCK, from = a > k0 ? a : k0, to = a + BLOCK - 1 < k1 ? a + BLOCK - 1 : k1;
    if (bk >= 0 && tooLow(top[q], from * step, to * step, dA, hA, dB, slope, lim)) continue;
    for (let k = from, below = h[at + from - 1]; k <= to; k++) {
      const v = h[at + k], x = k * step, d1 = x - dA, p = d1 * (dB - x);
      const over = (v > below ? v : below) / 10 + x * (D - x) / 1.7e7 - hA - slope * d1, w = over < 0 ? -over * over : over * over;
      below = v;
      if (bk >= 0) {   // equal (within rounding): the one nearer to home
        const r = lim * p, same = 1e-12 * (r < 0 ? -r : r);
        if (w < r - same || (w <= r + same && k > bk)) continue;
      }
      bk = k; lim = w / p;
    }
  }
  if (bk >= 0) { out.x = bk * step; out.H = Math.max(h[at + bk - 1], h[at + bk]) / 10; }
  else {   // a whole short ray inside one step: its middle
    const k = Math.floor(left / step);
    if (dA !== 0 || dB !== D || !(left < right) || k >= P.n) return;
    out.x = (left + right) / 2; out.H = h[at + k] / 10;
  }
  const d1 = out.x - dA, d2 = dB - out.x;
  out.k = bk; out.height = out.H + bulge(out.x, D);
  out.v = (out.height - hA - (hB - hA) * d1 / (dB - dA)) * Math.sqrt(2 * (d1 + d2) / (lam * d1 * d2));
}
function worstPoint(out, P, D, dA, hA, dB, hB, lam, ignA, ignB) {   // the profiles of the first versions
  for (let i = 0; i < P.d.length; i++) {
    const x = P.d[i], d1 = x - dA, d2 = dB - x;
    if (x <= dA + ignA || x >= dB - ignB) continue;
    const height = P.H[i] + bulge(x, D), v = (height - (hA + (hB - hA) * d1 / (dB - dA))) * Math.sqrt(2 * (d1 + d2) / (lam * d1 * d2));
    if (v > out.v) { out.v = v; out.k = i; out.x = x; out.height = height; out.H = P.H[i]; }
  }
}
function profOf(j) {
  const prof = LOS.prof[source()] || LOS.prof;   // older saves have one profile
  return prof[j] || EMPTY_PROF;
}
// link margin along one obstacle profile to a point D m from home at B m ASL;
// edge = distance from home (m) of the main knife edge, or null.
// seen (newSeen): kept for several altitudes of one ray: the last edges, where the next ones probably
// are, and the loss between home and the main edge, which does not depend on the aircraft's altitude
const newSeen = () => ({ main: { k: -1 }, near: { k: -1 }, far: { k: -1 }, x: null, loss: 0 });
function linkProf(P, D, homeEle, R, B, seen = newSeen()) {
  if (P.h && !P.top) prepare(P);
  if (P.incomplete) return { m: null, st: null, edge: null };
  const m = marginAt(P, D, homeEle + HOME_AGL, R, 299.792458 / R.f, B, seen), e = seen.main;
  return { m, st: m < 0 ? 2 : (m < WEAK_DB ? 1 : 0), edge: e.v > -0.78 ? e.x : null };
}
// need: an answer below it may be too high (the main edge alone already takes the margin below it)
function marginAt(P, D, A, R, lam, B, seen, need = -Infinity) {
  const ig = IGNORE_M, e = seen.main, f = seen.far, D3 = Math.sqrt(D * D + (B - A) * (B - A));
  const fspl = D3 < 1 ? 0 : 20 * Math.log10(D3 / 1000) + 20 * Math.log10(R.f) + 32.44;
  worstEdge(e, P, D, 0, A, D, B, lam, ig, ig, e.k);                  // Deygout 3-edge
  let loss = J(e.v);
  if (R.tx + R.gt + R.gr - fspl - loss - R.sens < need - 0.001) return R.tx + R.gt + R.gr - fspl - loss - R.sens;
  if (e.v > -0.78) {
    if (seen.x !== e.x) {
      worstEdge(seen.near, P, D, 0, A, e.x, e.height, lam, ig, 1, seen.near.k);
      seen.x = e.x; seen.loss = J(seen.near.v);
    }
    worstEdge(f, P, D, e.x, e.height, D, B, lam, 1, ig, f.k);
    loss += seen.loss + J(f.v);
  }
  return R.tx + R.gt + R.gr - fspl - loss - R.sens;
}
// Everything about one ray: the margin at the planned altitude (m, st: 0 good, 1 weak, 2 lost; null: terrain
// missing), its main edge (edge: m from home, H its height, v), and the lowest altitude (m ASL) with a margin of
// 0 dB (lostBelow) and of WEAK_DB (fullFrom: full signal), from 1 m above the ground to LINK_FLOOR_MAX, to about
// 0.25 m; null if not even that is enough. Behind several edges more height can make it worse for a while: the
// search is on the side of the planned altitude where m says it is, so the two never contradict the route. Those two take most of the time and few are ever needed to the end:
// floor() works one out when it is asked for, and stops as soon as it is sure not to be above `bar`.
const LINK_FLOOR_MAX = 1000, FLOOR_TRIES = 12;
const scratch = { of: null, seen: null, at: new Float64Array(FLOOR_TRIES + 2), m: new Float64Array(FLOOR_TRIES + 2) };   // of the ray worked on last
class Link {
  constructor(j, A, R) {
    const tg = M.pts[j];
    this.ray = j; this.A = A; this.R = R; this.plan = tg.plan;   // ray: the one that decides (radio obstacle list)
    this.lat = tg.lat; this.lon = tg.lon; this.ground = tg.ground;   // for takeOver()
    this.D = Math.max(rayGeom(M.homePt, tg).D, 1);
    this.P = profOf(j);
    this.m = this.st = this.edge = this.H = this.v = this.lost = this.full = null;
    if (this.P.h && !this.P.top) prepare(this.P);
    if (this.P.incomplete) return;
    const seen = newSeen(), e = seen.main;
    this.m = marginAt(this.P, this.D, A, R, 299.792458 / R.f, tg.plan, seen);
    this.st = this.m < 0 ? 2 : this.m < WEAK_DB ? 1 : 0;
    if (e.v > -0.78) { this.edge = e.x; this.H = e.H; this.v = e.v; }
  }
  get lostBelow() { return this.floor(0); }
  get fullFrom() { return this.floor(WEAK_DB); }
  floor(need, bar = -Infinity) {
    if (this.m === null) return undefined;
    const f = need ? this.full ??= { lo: 0, hi: 0, left: -1 } : this.lost ??= { lo: 0, hi: 0, left: -1 };
    if (!f.left || (f.left > 0 && f.hi <= bar)) return f.hi === Infinity ? null : f.hi;
    const s = scratch;
    if (s.of !== this) { s.of = this; s.seen = newSeen(); s.at.fill(NaN); }
    // i: which try it is; both searches start alike, so the second one finds those of the first (worked out
    // for 0 dB: a margin below that may be given too high, but never above it)
    const at = (alt, i) => {
      if (s.at[i] === alt) return s.m[i];
      const m = marginAt(this.P, this.D, this.A, this.R, 299.792458 / this.R.f, alt, s.seen, need);
      if (!need) { s.at[i] = alt; s.m[i] = m; }
      return m;
    };
    if (f.left < 0) {
      const g = M.pts[this.ray].ground, ground = (g !== null && g !== undefined ? g : 0) + 1;
      f.left = FLOOR_TRIES;
      if (this.m >= need) {   // enough at the planned altitude: it is not above that
        f.lo = ground; f.hi = Math.max(ground, this.plan);
        if (this.plan <= ground || at(ground, FLOOR_TRIES) >= need) { f.hi = ground; f.left = 0; }
      } else {   // not enough: it is above that
        f.lo = Math.max(ground, this.plan); f.hi = LINK_FLOOR_MAX;
        if (f.lo >= f.hi || at(LINK_FLOOR_MAX, FLOOR_TRIES + 1) < need) { f.hi = Infinity; f.left = 0; }
      }
    }
    while (f.left && f.hi > bar) {
      const mid = (f.lo + f.hi) / 2;
      if (at(mid, FLOOR_TRIES - f.left) >= need) f.hi = mid; else f.lo = mid;
      f.left--;
    }
    return f.hi === Infinity ? null : f.hi;
  }
}
// The radio numbers of one ray only change with the building source, the radio, the home and
// the planned altitude there: kept per line of sight result, so a redraw for anything else (margin,
// theme, a waypoint popup) does not work out thousands of rays again.
// After a waypoint edit most rays come back the same (the server reuses them): a ray of the line of sight
// before with the same end, plan, ground and heights gives the same numbers, so its Link is taken over.
let lastLinks = null;   // {key, LOS}: the links made last
const rayPlace = p => p.lat * 1.6180339887 + p.lon;   // a number: much faster than text (equal for another place only by chance)
function sameSteps(a, b) {
  if (!a.h || !b.h || a.n !== b.n || a.step !== b.step || a.end !== b.end) return false;
  for (let i = a.at, k = b.at, e = a.at + a.n, x = a.h, y = b.h; i < e; i++, k++) if (x[i] !== y[k]) return false;
  return true;
}
function oldLinks(key) {   // the Links of the line of sight before, by rayPlace() of the ray's end (several: a list), or null
  const o = lastLinks;
  if (!o || o.LOS === LOS || o.key !== key || !o.LOS._links || o.LOS._links.key !== key) return null;
  const by = new Map();
  o.LOS._links.at.forEach(a => { if (a) { const k = rayPlace(a), was = by.get(k); by.set(k, was ? [].concat(was, a) : a); } });
  return by;
}
function takeOver(by, j, P) {   // the old Link of the same ray as a copy for ray j, on this line of sight's heights (the old ones are let go)
  const tg = M.pts[j], x = by.get(rayPlace(tg)), same = a => a.lat === tg.lat && a.lon === tg.lon;
  const a = Array.isArray(x) ? x.find(o => same(o) && o.plan === tg.plan) : x;   // a place flown twice: the one at this altitude
  if (!a || !same(a) || a.plan !== tg.plan || a.ground !== tg.ground || !sameSteps(a.P, P)) return null;
  if (!P.top && a.P.top) { P.top = a.P.top; P.topG = a.P.topG; P.incomplete = a.P.incomplete; }
  return Object.assign(Object.create(Link.prototype), a, { ray: j, P });
}
// The link of every route sample: between two rays the worse one.
function linkMargins(homeEle) {
  const R = RADIOS[$('radio').selectedIndex], rays = LOS.rays, h = M.homePt, pts = M.pts;
  const key = `${source()}|${R.name}|${homeEle}|${h.lat}|${h.lon}`;
  let before = null;
  if (!LOS._links || LOS._links.key !== key) { LOS._links = { key, at: new Array(rays.length).fill(null) }; before = oldLinks(key); }
  const at = LOS._links.at, out = new Array(pts.length);
  for (let k = 0; k < rays.length; k++) {
    const j = rays[k], tg = pts[j];
    if (!at[k] || at[k].plan !== tg.plan)
      at[k] = (before && takeOver(before, j, profOf(j))) || new Link(j, homeEle + HOME_AGL, R);
  }
  lastLinks = { key, LOS };
  for (let j = 0, k = 0; j < pts.length; j++) {
    while (k < rays.length - 1 && rays[k + 1] <= j) k++;
    const a = at[k], b = rays[k] === j || k === rays.length - 1 ? a : at[k + 1];
    out[j] = a.m === null ? a : b.m === null ? b : a.m <= b.m ? a : b;
  }
  return out;
}

// ---- radio obstacles (list at the top left, purple triangles on the map and graph) ----
// For every ray, the main knife edge of the Deygout calculation is the building that costs the
// link the most there. Edges on one building (askShapes) are one obstacle; without building data,
// edges of neighbouring rays within OBST_MERGE_M.
// Each weak or lost part of the route belongs to one building (blockers()). Buildings whose parts follow each other
// without a break are one obstacle of the list (oneStretch(), 0.605): the one that ruins the most route (km) first.
const OBST_MERGE_M = 30, OBST_STRIP_GAP_M = 40;   // strip: gaps up to this are joined
function mainEdge(a) {   // of a ray's link, as a place on the map; null: no loss by an obstacle there
  if (a.edge === null) return null;
  const tg = M.pts[a.ray], f = a.edge / a.D, h = M.homePt;
  return { lat: h.lat + (tg.lat - h.lat) * f, lon: h.lon + (tg.lon - h.lon) * f, H: a.H, db: J(a.v), dHome: a.edge };
}
// Which building a mark stands on (0.586, /api/building_shapes): a tower is many roof parts in the city
// data, and marks on two of its corners were two obstacles. Answers are kept per mark; a mark without
// building data around it (outside the city data, or only in Open Buildings) has none.
const SHAPES = new Map(), SHAPE_MARKS = 2000;   // mark -> {seed: its roof part, shape} or null; marks per question
let shapesAsked = false, shapesOf, shapesVer = 0;   // shapesOf: the building data they come from; shapesVer: goes up with every answer
const markKey = e => `${e.lat.toFixed(6)},${e.lon.toFixed(6)},${Math.round(e.H)}`;
function askShapes(marks) {
  if (shapesAsked || !marks.length) return;
  if (SHAPES.size > 50000) SHAPES.clear();
  shapesAsked = true;
  const forLos = LOS;
  // SHAPE_MARKS at a time, all of them before the one redraw (a long route has thousands, and its redraw takes long)
  const ask = from => {
    const part = marks.slice(from, from + SHAPE_MARKS);
    return request('/api/building_shapes', { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ points: part.map(e => [+e.lat.toFixed(6), +e.lon.toFixed(6), Math.round(e.H)]) }) })
      .catch(() => ({ points: [], shapes: [] }))   // the marks stay as they are: joined by distance
      .then(r => {
        r.shapes.forEach(x => { x.has = new Set(x.parts); });
        part.forEach((e, k) => { const a = r.points[k]; SHAPES.set(e.key, a ? { seed: a[0], shape: r.shapes[a[1]] } : null); });
        if (from + SHAPE_MARKS < marks.length && LOS === forLos) return ask(from + SHAPE_MARKS);
      });
  };
  ask(0).then(() => {
    shapesAsked = false;
    shapesVer++;
    if (M && LOS) render();   // the list waits for it
  }, () => { shapesAsked = false; });   // a bad answer: asked again at the next redraw, as before
}
// Every part of the route is blocked by one building of the list (0.586). Two towers behind each other block
// the same part: only the one that blocks more of the route is listed. For that, what each building does
// alone: its own knife edge on every ray that passes it (its place from the outline, its height from the
// ray), against the free-space margin. It accounts for a ray if it makes it as bad as it is (weak, lost)
// by itself, or if it is the main edge there.
// Then the building with the most route first, and so on with what is left.
const BESIDE_M = 15, SLIVER_M = 20;   // buildings this far beside a ray count (los_half_w); less than this next to a blocked part: the same part
const LEAST_M = 5;   // a building is in the list when it blocks more than this of the route
function hull(pts) {   // the corners that stick out: all that aloneOn() needs of an outline
  if (pts.length < 4) return pts;
  const sorted = [...pts].sort((a, b) => a[0] - b[0] || a[1] - b[1]);
  const side = list => {
    const out = [];
    for (const p of list) {
      for (let n; (n = out.length) > 1;) {
        const a = out[n - 2], b = out[n - 1];
        if ((b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0]) > 0) break;
        out.pop();
      }
      out.push(p);
    }
    return out.slice(0, -1);
  };
  const out = [...side(sorted), ...side(sorted.reverse())];
  return out.length ? out : [pts[0]];
}
function aloneOn(g, q, R) {   // the loss (dB) by building g alone on ray q (see blockers)
  const { ux, uy, len, D, A, B, P } = q;
  let a0 = Infinity, a1 = -Infinity, c0 = Infinity, c1 = -Infinity;
  for (const [x, y] of g.xy) {
    const a = x * ux + y * uy, c = x * uy - y * ux;
    if (a < a0) a0 = a; if (a > a1) a1 = a; if (c < c0) c0 = c; if (c > c1) c1 = c;
  }
  if (c0 > BESIDE_M || c1 < -BESIDE_M || a1 <= 0 || a0 >= len) return 0;
  a0 = Math.max(0, a0) * D / len; a1 = Math.min(len, a1) * D / len;
  const slope = (B - A) / D, lam = 299.792458 / R.f;
  let worst = -99;
  const see = (x, H) => {
    if (x <= IGNORE_M || x >= D - IGNORE_M) return;
    const v = (Math.min(H, g.high) + bulge(x, D) - A - slope * x) * Math.sqrt(2 * D / (lam * x * (D - x)));
    if (v > worst) worst = v;
  };
  if (P.h) {
    const { h, at, n, step } = P;
    for (let k = Math.floor(a0 / step); k <= Math.min(n - 1, Math.floor(a1 / step)); k++)
      if (h[at + k] > GAP) { see(k * step, h[at + k] / 10); see((k + 1) * step, h[at + k] / 10); }
  } else for (let i = 0; i < P.d.length; i++) if (P.d[i] >= a0 - 5 && P.d[i] <= a1 + 5) see(P.d[i], P.H[i]);
  return J(worst);
}
// -> for every bad ray the building that stands for it: {ray: group}
function blockers(groups, bad, ofRay, metres, lk, home, R) {
  const h = M.homePt, ky = 110574, kx = 111320 * Math.cos(h.lat * Math.PI / 180), A = home + HOME_AGL, rays = [];
  const local = (lat, lon) => [(lon - h.lon) * kx, (lat - h.lat) * ky];
  bad.forEach((st, j) => {
    const tg = M.pts[j], [x, y] = local(tg.lat, tg.lon), len = Math.max(Math.hypot(x, y), 1), P = profOf(j);
    const D = Math.max(rayGeom(h, tg).D, 1), B = tg.plan, D3 = Math.sqrt(D * D + (B - A) * (B - A));
    const free = R.tx + R.gt + R.gr - R.sens - (D3 < 1 ? 0 : 20 * Math.log10(D3 / 1000) + 20 * Math.log10(R.f) + 32.44);
    rays.push({ j, ux: x / len, uy: y / len, len, D, A, B, P, enough: free - (st === 2 ? 0 : WEAK_DB), by: null });
  });
  groups.forEach(g => {
    g.xy = g.shape ? g.shape.outline.flat().map(p => local(p[0], p[1])) : g.marks.map(e => local(e.lat, e.lon));
    const cx = g.xy.reduce((t, p) => t + p[0], 0) / g.xy.length, cy = g.xy.reduce((t, p) => t + p[1], 0) / g.xy.length;
    const r = Math.max(...g.xy.map(p => Math.hypot(p[0] - cx, p[1] - cy))) + BESIDE_M;
    g.xy = hull(g.xy);
    g.on = [];   // the rays it accounts for, and its loss there
    rays.forEach(q => {
      const main = ofRay[q.j] === g;
      if (!main && (Math.abs(cx * q.uy - cy * q.ux) > r || cx * q.ux + cy * q.uy < -r)) return;
      const db = aloneOn(g, q, R);
      if (main || db > q.enough) g.on.push([q, main ? Math.max(db, g.dbOn[q.j]) : db]);
    });
    g.left = g.on.reduce((t, [q]) => t + metres.get(q.j), 0);
  });
  const left = groups.filter(g => g.left > 0), picked = [];
  while (left.length) {   // what a building still adds only gets less: look again at the best one until it stays the best
    left.sort((a, b) => b.left - a.left || b.db - a.db);
    const g = left[0], now = g.on.reduce((t, [q]) => t + (q.by ? 0 : metres.get(q.j)), 0);
    if (now < g.left - 1e-6) { g.left = now; if (!now) left.shift(); continue; }
    left.shift(); picked.push(g);
    g.on.forEach(([q]) => { if (!q.by) q.by = g; });
  }
  // a building whose parts are all blocked by others taken after it is not needed; the smallest one first
  const times = new Map();
  picked.forEach(g => g.on.forEach(([q]) => times.set(q, (times.get(q) || 0) + 1)));
  const spare = picked.filter(g => g.on.every(([q]) => times.get(q) > 1)).sort((a, b) => a.left - b.left);
  spare.forEach(g => {
    if (!g.on.every(([q]) => times.get(q) > 1)) return;
    g.on.forEach(([q]) => { times.set(q, times.get(q) - 1); if (q.by === g) q.by = null; });
    g.on = [];
  });
  picked.forEach(g => { g.db = 0; g.on.forEach(([q, db]) => { if (!q.by) q.by = g; if (q.by === g && db > g.db) g.db = db; }); });
  return Object.fromEntries(rays.filter(q => q.by).map(q => [q.j, q.by]));
}
// The buildings of the list -> its obstacles: {parts: the buildings, the one with the most route first, and what
// they ruin together}. A building with parts of the route in two places joins what it touches in both.
function joinRuns(runs) {
  const out = [];
  runs.sort((a, b) => a[0] - b[0]).forEach(r => {
    const last = out[out.length - 1];
    if (last && r[0] - last[1] <= OBST_STRIP_GAP_M) last[1] = Math.max(last[1], r[1]); else out.push([...r]);
  });
  return out;
}
function oneStretch(list) {
  const of = new Map(list.map(g => [g, [g]]));   // building -> all of its obstacle
  let last = null, end = 0;
  list.flatMap(g => g.weakRuns.map(r => [r, g])).sort((a, b) => a[0][0] - b[0][0]).forEach(([r, g]) => {
    const a = last && of.get(last), b = of.get(g);
    if (a && a !== b && r[0] - end <= OBST_STRIP_GAP_M) b.forEach(o => { a.push(o); of.set(o, a); });
    last = g; end = Math.max(end, r[1]);
  });
  const sum = (parts, f) => parts.reduce((t, g) => t + f(g), 0);
  return [...new Set(list.map(g => of.get(g)))].map(all => {
    const parts = list.filter(g => of.get(g) === all), { lat, lon, H, first, shape } = parts[0];
    return { parts, lat, lon, H, first, shape, len: sum(parts, g => g.len), lost: sum(parts, g => g.lost),
      db: Math.max(...parts.map(g => g.db)), fix: Math.max(...parts.map(g => g.fix)),
      worst: parts.reduce((w, g) => (g.worst.link < w.link ? g.worst : w), parts[0].worst),
      weakRuns: joinRuns(parts.flatMap(g => g.weakRuns)), lostRuns: joinRuns(parts.flatMap(g => g.lostRuns)) };
  }).sort((a, b) => b.len - a.len || b.db - a.db);
}
function radioObstacles(home, lk) {
  chosenOb = obSel === null ? null : peaks[obSel] || chosenOb;   // none while the line of sight is worked out again
  peaks = [];
  M.pts.forEach(p => { p.obk = p.tower = undefined; });   // number of the obstacle, and its building
  if (!lk) return;
  const R = RADIOS[$('radio').selectedIndex], groups = [], ofRay = {}, unknown = new Map();
  // only the rays that decide a weak or lost sample: the others ruin nothing
  const P = M.pts, n = P.length, bad = new Map(), metres = new Map();   // ray -> state, metres of route it decides
  const stepAt = j => (P[Math.min(j + 1, n - 1)].d - P[Math.max(j - 1, 0)].d) / 2;
  lk.forEach((a, j) => { if (a && a.st >= 1) { bad.set(a.ray, a.st); metres.set(a.ray, (metres.get(a.ray) || 0) + stepAt(j)); } });
  const edges = [...bad.keys()].map(j => [j, mainEdge(lk[j])]).filter(x => x[1]).sort((a, b) => b[1].db - a[1].db);
  edges.forEach(([, e]) => { e.key = markKey(e); if (SHAPES.get(e.key) === undefined) unknown.set(e.key, e); });
  if (unknown.size) return askShapes([...unknown.values()]);   // the list comes with the answer, a blink later
  // Marks of one building are one obstacle. Where the building is not known: groups by grid square
  // (OBST_MERGE_M across): only the 9 squares around an edge can hold a group within OBST_MERGE_M
  // of it; of those, the oldest group wins, as when every group was checked.
  const ky = 110574, kx = 111320 * Math.cos(M.homePt.lat * Math.PI / 180), grid = new Map();
  const cell = (a, b) => a * 4194304 + b;
  const near = (e, cx, cy, free) => {
    let g = null;
    for (let a = cx - 1; a <= cx + 1; a++) {
      for (let b = cy - 1; b <= cy + 1; b++) {
        for (const o of grid.get(cell(a, b)) || []) {
          if (free && o.shape) continue;
          if ((!g || o.n < g.n) && map.distance(o.first, [e.lat, e.lon]) <= OBST_MERGE_M) g = o;
        }
      }
    }
    return g;
  };
  edges.forEach(([j, e]) => {   // strongest edge first: it names the building
    const cx = Math.floor(e.lon * kx / OBST_MERGE_M), cy = Math.floor(e.lat * ky / OBST_MERGE_M);
    const on = SHAPES.get(e.key);
    let g = on && groups.find(o => o.shape && (o.shape.top === on.shape.top || o.shape.has.has(on.seed))) || null;
    if (!g) {
      g = near(e, cx, cy, !!on);   // a known building never joins another one
      if (g && on) { g.shape = on.shape; [g.lat, g.lon] = on.shape.at; }
    }
    if (!g) {
      g = { ...e, first: [e.lat, e.lon], shape: on ? on.shape : null, n: groups.length, marks: [], dbOn: {}, high: -Infinity, len: 0, lost: 0, fix: -Infinity, worst: null, weakRuns: [], lostRuns: [] };
      if (on) [g.lat, g.lon] = on.shape.at;
      groups.push(g);
      const k = cell(cx, cy);
      if (!grid.has(k)) grid.set(k, []);
      grid.get(k).push(g);
    }
    ofRay[j] = g;
    g.marks.push(e); g.dbOn[j] = e.db; g.high = Math.max(g.high, e.H);
  });
  const by = blockers(groups, bad, ofRay, metres, lk, home, R);
  P.forEach((p, j) => {
    const a = lk[j];
    if (!a || a.st < 1) return;
    const g = by[a.ray];
    if (!g) return;   // weak only from distance, no building in the way
    const step = stepAt(j);
    g.len += step; if (a.st === 2) g.lost += step;
    g.fix = Math.max(g.fix, a.floor(WEAK_DB, g.fix) ?? Infinity);
    if (!g.worst || a.m < g.worst.link) g.worst = p;
    const add = runs => {   // stretches for the strip: [from, to] m along the route
      const last = runs[runs.length - 1];
      if (last && p.d - last[1] <= OBST_STRIP_GAP_M) last[1] = p.d; else runs.push([p.d, p.d]);
    };
    add(g.weakRuns); if (a.st === 2) add(g.lostRuns);
  });
  const list = groups.filter(g => g.len > LEAST_M).sort((a, b) => b.len - a.len || b.db - a.db);   // all of them (3 at most until 0.585)
  // a few metres at the edge of a part that a bigger one blocks are the same part, not one more building
  const beside = (r, o) => o.weakRuns.some(x => r[0] <= x[1] + OBST_STRIP_GAP_M && r[1] >= x[0] - OBST_STRIP_GAP_M);
  for (let k = list.length - 1; k > 0; k--) {
    const g = list[k];
    if (g.len < SLIVER_M && g.weakRuns.every(r => list.some(o => o !== g && beside(r, o)))) list.splice(k, 1);
  }
  peaks = oneStretch(list);
  peaks.forEach((o, k) => o.parts.forEach(g => { g.rank = k; g.on = g.marks = g.dbOn = null; }));
  P.forEach((p, j) => { const a = lk[j], g = a && a.st >= 1 && by[a.ray]; if (g && g.rank !== undefined) { p.obk = g.rank; p.tower = g; } });
  if (chosenOb) {   // the chosen obstacle stays chosen, whatever its number is now: the one with its biggest building that is left
    const same = (a, b) => (a.shape && b.shape ? a.shape.top === b.shape.top : map.distance(a.first, b.first) <= OBST_MERGE_M);
    const at = chosenOb.parts.map(c => peaks.findIndex(o => o.parts.some(g => same(g, c)))).find(k => k >= 0);
    obSel = at === undefined ? null : at;
  }
}

// click a radio obstacle (list row or map triangle): draw the area it ruins. For every route
// stretch it makes weak or lost, a fan from each building to its part (the radio shadow it
// casts), in the purple of the obstacles: how weak the signal is there, the route line shows. Click
// again, ✕ or Esc to remove it. Stays drawn through new route checks.
const obLayer = L.layerGroup().addTo(map);
let obSel = null, chosenOb = null;   // the number in the list, and that obstacle
const SHADOW = 0.35;   // how solid the area between the building and the route is (the user chose it out of six sketches)
function obStretches(g) {   // consecutive samples ruined by a building: [[p, p, …], …]
  const out = [];
  let last = null;
  M.pts.forEach((p, j) => {
    if (p.tower !== g) return;
    if (last !== null && (j - last <= 1 || p.d - M.pts[last].d <= OBST_STRIP_GAP_M)) out[out.length - 1].push(p);
    else out.push([p]);
    last = j;
  });
  return out;
}
// The fan from a building to a stretch, in pieces that all turn the same way: drawn together as one shape
// (fillRule nonzero), so that where fans lie on each other it is not darker, and a leg flown back leaves no hole.
function fanOf([y, x], pts) {
  const out = [];
  let from = 0, way = 0;
  const cut = to => { const piece = pts.slice(from, to + 1); if (way < 0) piece.reverse(); out.push([[[y, x], ...piece]]); from = to; };
  for (let i = 1; i < pts.length; i++) {
    const [ay, ax] = pts[i - 1], [by, bx] = pts[i], turn = (ax - x) * (by - y) - (ay - y) * (bx - x);
    if (Math.abs(turn) <= 1e-5 * Math.hypot(ax - x, ay - y) * Math.hypot(bx - x, by - y)) continue;   // straight away from it
    if (way && turn > 0 !== way > 0) cut(i - 1);
    way = turn;
  }
  cut(pts.length - 1);
  return out;
}
function shapeOutline(o, weight, fill) {   // the whole building, where the city data has it
  return L.polygon(o.shape.outline.map(ring => [ring]), { color: TH().peak, weight, fillColor: PEAK_COL, fillOpacity: fill, interactive: false });
}
function drawObstacle() {
  obLayer.clearLayers();
  const o = obSel === null || !M ? null : peaks[obSel];
  osdMark();
  if (!o) return null;
  const bounds = L.latLngBounds([]), fans = [];
  o.parts.forEach(g => {
    bounds.extend([g.lat, g.lon]);
    obStretches(g).forEach(run => {
      const pts = run.map(p => [p.lat, p.lon]);
      pts.forEach(q => bounds.extend(q));
      fans.push(...fanOf([g.lat, g.lon], pts));
    });
  });
  // under the route line
  if (fans.length) L.polygon(fans, { stroke: false, fillColor: PEAK_COL, fillOpacity: SHADOW, fillRule: 'nonzero', interactive: false }).addTo(obLayer).bringToBack();
  o.parts.forEach(g => {
    if (g.shape) shapeOutline(g, 3, 0.35).addTo(obLayer);
    else L.circle([g.lat, g.lon], { radius: OBST_MERGE_M / 2, color: PEAK_COL, weight: 2, fillOpacity: 0.15, interactive: false }).addTo(obLayer);
  });
  return bounds;
}
function pickObstacle(k) {
  obSel = obSel === k ? null : k;
  const b = drawObstacle();
  if (!b || !b.isValid()) return;
  // beside the list and the telemetry panel, not under them, where the map is wide enough
  const box = map.getContainer().getBoundingClientRect(), tp = $('tpanel').getBoundingClientRect();
  const left = $('osd').offsetWidth + 50, atRight = tp.height > 150 && tp.left > (box.left + box.right) / 2;
  const right = atRight ? box.right - tp.left + 40 : 60, room = box.width - left - right > 250;
  map.fitBounds(b, { paddingTopLeft: [room ? left : 60, 60], paddingBottomRight: [room ? right : 60, 60], maxZoom: 18 });
}
function osdMark() {   // highlight the chosen row
  document.querySelectorAll('#osd .ob').forEach(r => r.classList.toggle('chosen', +r.dataset.k === obSel));
}
document.addEventListener('keydown', e => {
  if (e.key === 'Escape' && obSel !== null && !/^(INPUT|SELECT|TEXTAREA)$/.test(e.target.tagName)) { obSel = null; drawObstacle(); }
});

// The link of every sample and the radio obstacles, again only when something they depend on is new
// (the margin, the theme or a popup do not change them). M.radio.sum: what the report says.
function radioNow(home) {
  const key = LOS && `${source()}|${$('radio').selectedIndex}|${home}|${M.homePt.lat}|${M.homePt.lon}|${M.wps.map(w => w.asl)}`, old = M.radio;
  if (old && old.LOS === LOS && old.key === key && old.shapes === shapesVer) return old.lk;
  const lk = !LOS ? null : old && old.LOS === LOS && old.key === key ? old.lk : linkMargins(home);
  const sum = { unknown: 0, weak: 0, lost: null, low: Infinity };
  M.pts.forEach((p, j) => {
    const a = p.radio = lk ? lk[j] : undefined;
    p.link = lk ? a.m : null; p.lst = lk ? a.st : null;
    if (p.link === null) { sum.unknown++; return; }
    if (p.link < sum.low) sum.low = p.link;
    if (p.lst >= 1) sum.weak++;
    if (p.lst === 2 && !sum.lost) sum.lost = p;
  });
  M.radio = { LOS, key, shapes: shapesVer, lk, sum };
  graphVer++;
  radioObstacles(home, lk);
  return lk;
}
// A number that would lie on a part of the route that is too close to a building or would hit one goes beside it:
// that warning is never covered (0.608). -> how far, in pixels of the map
const PEAK_CLEAR = 13;
let peakMarks = [];   // [marker, number in the list, building]
const peakIcon = (k, [x, y]) => L.divIcon({ className: 'peakicon', iconSize: [22, 22], iconAnchor: [11 - x, 13 - y], html: peakSvg(k + 1) });
function peakShift(g, zoom = map.getZoom()) {
  const px = 156543.034 * Math.cos(g.lat * Math.PI / 180) / 2 ** zoom;   // metres of one pixel there
  const kx = 111320 * Math.cos(g.lat * Math.PI / 180) / px, ky = 111320 / px, near = [];
  for (const p of M.clear.warn ??= M.pts.filter(p => p.st)) {
    const x = (p.lon - g.lon) * kx, y = (g.lat - p.lat) * ky;
    if (Math.abs(x) < 3 * PEAK_CLEAR && Math.abs(y) < 3 * PEAK_CLEAR) near.push([x, y]);
  }
  let to = [0, 0], best = -1;
  const route = near.length;
  if (!route) return to;
  for (const o of peaks) for (const t of o.parts) {   // nor on another number
    const x = (t.lon - g.lon) * kx, y = (g.lat - t.lat) * ky;
    if (t !== g && Math.abs(x) < 4 * PEAK_CLEAR && Math.abs(y) < 4 * PEAK_CLEAR) near.push([x, y]);
  }
  search: for (const far of [0, 0.5, 1, 1.5, 2]) for (let a = 0; a < (far ? 12 : 1); a++) {   // the nearest place that is free, else the freest
    const x = far * PEAK_CLEAR * Math.cos(a * Math.PI / 6), y = far * PEAK_CLEAR * Math.sin(a * Math.PI / 6);
    let free = Infinity;
    for (let i = 0; i < (far ? near.length : route); i++) free = Math.min(free, Math.hypot(near[i][0] - x, near[i][1] - y) - (i < route ? 0 : 7));
    if (free > best + 1e-6) { best = free; to = [Math.round(x + 1e-6), Math.round(y + 1e-6)]; }
    if (free >= PEAK_CLEAR) break search;
  }
  return to;
}
map.on('zoomend', () => { if (M?.clear) peakMarks.forEach(([mark, k, g]) => { if (mark._map) mark.setIcon(peakIcon(k, peakShift(g))); }); });
function extras(home, line) {
  const lk = radioNow(home);
  const km = m => (m / 1000).toFixed(2);
  peaks.forEach(o => o.parts.forEach(g => { if (g.shape) shapeOutline(g, 2, 0.2).addTo(routeLayer); }));
  // every building of an obstacle has its number
  peakMarks = [];
  peaks.forEach((o, k) => o.parts.forEach(g => { const mark = L.marker([g.lat, g.lon], { keyboard: false, zIndexOffset: 500 - Math.min(k, 300), icon: peakIcon(k, peakShift(g)) }); peakMarks.push([mark, k, g]); mark
    .bindTooltip(`Radio obstacle ${k + 1}${o.parts.length > 1 ? `, one of its ${o.parts.length} buildings` : ''}: −${Math.round(g.db)} dB, roof ${Math.round(g.H)} m ASL, `
      + `ruins ${km(g.len)} km of route${o.parts.length > 1 ? ` (all of them ${km(o.len)} km)` : ''}`)
    .on('click', () => pickObstacle(k)).addTo(routeLayer); }));
  drawObstacle();   // keep the chosen area up to date
  const name = RADIOS[$('radio').selectedIndex].name;
  if (!lk) { line(losMsg); $('report').lastChild.id = 'losline'; return; }
  const { unknown, weak, lost, low } = M.radio.sum;
  if (unknown) line(`${name}: link unknown at ${unknown} of ${M.pts.length} route samples (missing terrain).`);
  const known = M.pts.length - unknown;
  if (known) {
    const pct = Math.round(100 * weak / known);
    const lowest = linkPct(low);
    const extent = unknown ? 'the checked samples' : 'the whole route';
    line(lost ? `${name}: link LOST from ${(lost.d / 1000).toFixed(2)} km (weak or lost on ${pct}% of checked samples, lowest ${lowest}%)`
      : weak ? `${name}: weak on ${pct}% of checked samples (lowest ${lowest}%)` : `${name}: link OK on ${extent} (lowest ${lowest}%)`);
  }
  losNotes().forEach(t => line(t));
}
// what the line of sight result does not cover (0.5): below 5 m, altitudes it was not placed
// for, Open Buildings not checked inside the city, checked by an older version
function staleHeights(i) {
  if (i?.alt_margin == null || !i.alt) return false;
  const a = altBody();
  return i.alt.alt_mode !== a.alt_mode || i.alt.home_alt !== a.home_alt ||
    (i.alt.home_ground ?? null) !== a.home_ground;
}
function losNotes() {
  const i = LOS && LOS.info, out = [];
  if (LOS && !i?.terrain_coverage) out.push('This saved check predates terrain gap reporting. Calculate now to verify coverage.');
  if (!i) return out;
  if (i.below_5m) out.push(`Line of sight below 5 m: rays every ${i.step_m} m, steps of ${i.bin_m} m (route longer than the precision's ${i.full_km} km, or Custom). Automatic keeps 2 m.`);
  else if (i.widened) out.push(`Very long check: rays every ${i.step_m} m (not 2 m), so it stays within the work limit.`);
  if (i.alt_margin != null) {
    out.push(`Radio lines ("lost below", "weak below") are exact down to ${i.alt_margin} m below the planned altitude; approximate lower down.`);
    if (staleHeights(i))
      out.push('Altitudes changed since the line of sight was worked out: Calculate now places the rays for them.');
  }
  if (i.local_rays && source() === 'ob') out.push('Open Buildings is not checked inside the city data (config.ini [earthengine] inside_city = local): the line of sight here uses the city data.');
  if (i.grid_limited) out.push('Home and route span a large area: evenly spaced rays are used, to limit memory.');
  (i.warnings || []).forEach(w => out.push('config.ini: ' + w));
  return out;
}
// Calculate now: line of sight off, missing, or placed for other altitudes
function losButton() {
  const running = losPill.ticket === ticket && ['wait', 'run'].includes(losPill.state);
  const i = LOS && LOS.info;
  $('losNow').style.display = M && !EDIT && (!i?.terrain_coverage || staleHeights(i)) && !running ? '' : 'none';
}

// radio obstacle list (top left of the map): the buildings that ruin the most route for the
// radio (see radioObstacles), and the point selected on the graph. Clicking a row goes there.
function clrCol(c) {
  const margin = parseFloat($('clr').value) || 0;
  const t = TH();
  return c === null || c === undefined ? t.caution : c < 0 ? t.bad : c < margin ? t.caution : t.ok;
}
const signed = c => (c === null || c === undefined ? '?' : (c >= 0 ? '+' : '') + Math.round(c) + ' m');
let osdOpen = true;   // the radio obstacle list ("Worst for radio") starts open; it stays as the user leaves it
function osd() {
  const box = $('osd');
  if (!M) { box.style.display = 'none'; return; }
  box.style.display = 'flex';
  box.classList.toggle('folded', !osdOpen); box.classList.toggle('many', osdOpen && peaks.length > 2);
  const head = `<div class="ohead">${osdOpen ? `<span class="otitle">Worst for radio${peaks.length ? ': ' + peaks.length : ''}</span>` : peaks.slice(0, 4).map((p, k) => peakSvg(k + 1, 16)).join('') + (peaks.length > 4 ? `<small>+${peaks.length - 4}</small>` : '')}`
    + `<button class="ofold" title="${osdOpen ? 'Hide the radio obstacle list' : 'Show the radio obstacle list'}">${osdOpen ? '–' : '+'}</button></div>`;
  if (!osdOpen) { box.innerHTML = head; return; }
  const list = box.querySelector('.olist'), at = list ? list.scrollTop : 0;
  const total = M.pts[M.pts.length - 1].d || 1, t = TH();
  const rows = peaks.map((o, k) => {
    const fix = o.fix === Infinity ? `> ${LINK_FLOOR_MAX} m` : `≥ ${Math.round(o.fix)} m`;
    const seg = (runs, c) => runs.map(r => `<i class="${c}" style="left:min(${(100 * r[0] / total).toFixed(2)}%,100% - 6px);width:${(100 * (r[1] - r[0]) / total).toFixed(2)}%"></i>`).join('');
    const strip = seg(o.weakRuns, 'weak') + seg(o.lostRuns, 'lost');   // dashes and dots, as on the route; lost on top
    return `<div class="pk ob" data-k="${k}" title="Click: show the area it ruins on the map (click again or Esc to hide)"><span class="tri">${peakSvg(k + 1)}${o.parts.length > 1 ? `<small title="${o.parts.length} buildings, one after the other: the route is weak or lost all along">×${o.parts.length}</small>` : ''}</span><span class="mid">`
      + `<span class="l1"><b>−${Math.round(o.db)} dB</b>`
      + `<small><span class="w">${(o.len / 1000).toFixed(2)} km</span> · fly <span style="color:${t.ok}">${fix}</span></small></span>`
      + `<span class="ostrip">${strip}</span></span></div>`;
  });
  if (!rows.length) rows.push(`<div class="pk none"><small>${!LOS ? 'waiting for line of sight' : shapesAsked ? 'finding the buildings…'
    : M.radio?.sum.unknown ? 'terrain coverage incomplete' : 'no building ruins the radio link on this route'}</small></div>`);
  let point = '';   // below the list, always in view
  if (sel) {
    const link = sel.link !== null && sel.link !== undefined ? ` · radio ${linkPct(sel.link)}% ${LINK_TXT[sel.lst]}` : '';
    point = (`<div class="pk sel" data-k="sel"><span class="tri"><svg width="22" height="22" viewBox="-12 -12 24 24"><circle r="8" fill="none" stroke="#fff" stroke-width="2.5"/></svg></span>`
      + `<span class="mid"><b>${Math.round(sel.plan)} m</b><small>${(sel.d / 1000).toFixed(2)} km · WP${wpNumber(sel.leg)}→${wpNumber(sel.leg + 1)} · obstacle ${sel.obs === null ? '?' : Math.round(sel.obs) + ' m'}${link}</small></span>`
      + `<span class="end"><b style="color:${clrCol(sel.clr)}">${signed(sel.clr)}</b></span></div>`);
  }
  box.innerHTML = `${head}<div class="olist">${rows.join('')}</div>${point}`;
  if (at) box.querySelector('.olist').scrollTop = at;   // as far down as it was
  osdMark();
}
function selectPoint(p) {
  sel = p;
  cursor.setLatLng([sel.lat, sel.lon]).addTo(map);
  map.setView([sel.lat, sel.lon], Math.max(map.getZoom(), 18));
  osd(); draw();
}
$('osd').onclick = e => {
  if (e.target.closest('.ofold') || !osdOpen) { osdOpen = !osdOpen; osd(); return; }
  const row = e.target.closest('.pk');
  if (!row || !M) return;
  if (row.dataset.k === undefined) return;
  if (row.dataset.k === 'sel') selectPoint(sel); else pickObstacle(+row.dataset.k);
};

// distance (m) from a position to the part of the route of sample i, and how far along the route that is
function project(i, lat, lon) {
  const kx = 111320 * Math.cos(lat * Math.PI / 180), ky = 110574, p = M.pts[i];
  const xy = c => [(c[1] - lon) * kx, (c[0] - lat) * ky];
  const own = xy([p.lat, p.lon]), pts = [own];
  if (i > 0) pts.unshift(xy(halfway(i - 1)));
  if (i < M.pts.length - 1) pts.push(xy(halfway(i)));
  let best = { off: Math.hypot(...pts[0]), d: p.d };
  for (let i = 1; i < pts.length; i++) {
    const [ax, ay] = pts[i - 1], [bx, by] = pts[i], dx = bx - ax, dy = by - ay;
    const t = Math.max(0, Math.min(1, -(ax * dx + ay * dy) / (dx * dx + dy * dy || 1)));
    const x = ax + t * dx, y = ay + t * dy, off = Math.hypot(x, y);
    if (off <= best.off) {
      const before = Math.hypot(ax - own[0], ay - own[1]) > Math.hypot(bx - own[0], by - own[1]);
      best = { off, d: p.d + (before ? -1 : 1) * Math.hypot(x - own[0], y - own[1]) };
    }
  }
  return best;
}

const SRC_NAME = { replay: 'recording', usb: 'radio (USB)', udp: 'radio (WiFi)', demo: 'simulator' };
// why the live data cannot be used right now, or null if it can
function problem(u) {
  if (!u) return 'No live data';
  const from = SRC_NAME[u.source] || 'radio';
  if (!u.connected) return `No telemetry from the ${from}`;
  if (u.lat === null || u.alt_asl_m === null) return `No position from the ${from} yet`;
  const age = TelemetryPanel.age(u, 'pos');
  if (age > STALE_S && u.source !== 'replay') return `STALE: no new position for ${Math.round(age)} s`;
  if (u.fix === null || u.fix < 3) return 'No 3D GPS fix';
  return null;
}

// bearing of the route at a sample (degrees, 0 = north)
function legBearing(p) {
  const a = M.wps[p.leg], b = M.wps[p.leg + 1];
  return (Math.atan2((b.lon - a.lon) * Math.cos(a.lat * Math.PI / 180), b.lat - a.lat) * 180 / Math.PI + 360) % 360;
}
// ---- next waypoint (card under the peak list) ----
// On the route: distance along the route to the end of the current leg, in the direction
// flown. Off the route (e.g. out from home): straight line to the waypoint it was heading
// for (WP1 at the start). After the last waypoint: home.
let nextIdx = 0, nextMission = null;   // index into M.wps, or -1 = home
let nextOpen = true;   // – folds the card to a small tab, + opens it
// autoNext: A on the card. On (orange) = automatic: the card and the scope go on to the next waypoint
// once the UAV has reached the one shown. Off = manual: they stay on the waypoint you chose, whatever
// the UAV does. ◀ ▶ choose one and switch to manual.
// pinIdx: the waypoint they are on, whatever the route matching says: the chosen one, or (automatic)
// one that was moved close to the UAV in flight (pinMoved: dropped on the UAV, the route matching would
// count it as passed at once). pinNear: nextIdx when the UAV was there last, null = not there yet.
// pinNew: its number in the edited file after waypoints were added or deleted, until the check of that
// file is in.
let autoNext = true, pinIdx = null, pinMoved = false, pinNear = null, pinNew = null;
// target: a point placed by hand (middle click on the map, or ⌖ on the card = where the UAV is now),
// e.g. a drop zone. While it exists the card and the approach scope show it instead of the
// waypoints; ✕ on the card (or right-click on it) removes it and the waypoints come back.
// Not part of the mission: no re-check, not saved in the .mission file.
let target = null, targetMark = null, targetScope = false;
try { const t = JSON.parse(localStorage.getItem('uavmap-target') || 'null'); if (t && isFinite(t.lat) && isFinite(t.lon)) target = t; }
catch (e) { /* no storage */ }
// the waypoints as they are now, in the order flown: while an edit is being checked again, the edited
// ones. With a JUMP the route (M.wps) visits waypoints of the file (M.edit_wps, EDIT.wps) again.
function liveWps() {
  if (!M) return [];
  if (!EDIT || !EDIT.wps) return M.wps;
  if (!M.edit_wps) return EDIT.wps;
  return EDIT.wps.length === M.edit_wps.length ? M.wps.map(w => EDIT.wps[w.wp_index]) : M.wps;
}
// where waypoint i of the editor is on the route (index into M.wps): the visit the card shows, else
// the next one from where the UAV is, else the last one; null = never reached (behind an endless JUMP)
function visitOf(i, shown) {
  if (!M.edit_wps) return i;
  if (M.wps[shown]?.wp_index === i) return shown;
  const visits = M.wps.map((w, k) => (w.wp_index === i ? k : -1)).filter(k => k >= 0);
  const from = nextIdx === -1 ? M.wps.length : nextIdx;
  return visits.find(k => k >= from) ?? visits.pop() ?? null;
}
// a new route check of the same mission after a waypoint edit (same number of waypoints) keeps
// where the UAV is in the mission; any other new mission starts again from WP1
function syncProgress() {
  if (nextMission === M) return;
  const keep = M._sameWps && nextMission, edited = M._sameFile && nextMission;
  nextMission = M;
  if (!keep) {
    if (!edited || autoNext || nextIdx !== -1) nextIdx = 0;   // (manual, on Home: it stays there)
    scopeIdx = null; scopeDone = null;
    if (!edited) unpin();
  }
  if (pinIdx !== null && pinNew !== null) pinIdx = M.edit_wps ? M.wps.findIndex(w => w.wp_index === pinNew) : pinNew;
  pinNew = null;
  if (pinIdx !== null && !M.wps[pinIdx]) unpin();
  if (!autoNext && pinIdx === null && nextIdx !== -1) pinWp(0);   // manual: a new mission starts on WP1 and stays there
}
function unpin() { pinIdx = pinNew = pinNear = null; pinMoved = false; }
// waypoints were added or deleted (n left): the chosen one stays, under its new number; when that one
// was deleted, the one in its place
function shiftPin(op, n) {
  if (pinIdx === null) return;
  const was = pinNew ?? M?.wps[pinIdx]?.wp_index ?? pinIdx;
  if (autoNext && op.op === 'delete' && op.index === was) return unpin();
  pinNew = op.op === 'insert' && op.index + (op.where === 'after' ? 1 : 0) <= was ? was + 1
    : op.op === 'delete' && op.index < was ? was - 1 : Math.min(was, n - 1);
  if (!M?.edit_wps) pinIdx = pinNew;   // with a JUMP the old route is shown until the check is in
}
// automatic: on to the next waypoint once the UAV has been at the one shown (SCOPE_PASS_M) and left it
// (SCOPE_OFF_M), or the route matching has it behind. way: on the route 1 forward, -1 backward; 0 = off it
function goOn(u, way) {
  if (pinIdx === null) return;
  const w = liveWps()[pinIdx], d = w ? map.distance([u.lat, u.lon], [w.lat, w.lon]) : Infinity, last = M.wps.length - 1;
  if (d <= SCOPE_PASS_M) pinNear = nextIdx;
  if (!autoNext) return;
  const passed = !pinMoved && (nextIdx === -1 ? pinIdx === last : way > 0 ? pinIdx < nextIdx : way < 0 && pinIdx > nextIdx);
  if (!passed && !(pinNear !== null && d > SCOPE_OFF_M)) return;
  // off the route: the one after it, unless the UAV has flown on along the route since
  if (!way && (pinNear === null || pinNear === nextIdx)) nextIdx = pinIdx < last ? pinIdx + 1 : -1;
  unpin();
}
function pinWp(i, moved = false) {
  pinIdx = i; pinNew = pinNear = null; pinMoved = moved;
  if (scopeIdx !== null && scopeIdx !== i) scopeIdx = null;
  if (scopeDone === i) scopeDone = null;
}
function wpDistances(m) {   // distance along the route of every waypoint
  if (!m._wpD) {
    m._wpD = [0];
    m.pts.forEach(p => { m._wpD[p.leg + 1] = Math.max(m._wpD[p.leg + 1] || 0, p.d); });
  }
  return m._wpD;
}
// ---- approach scope (inside the next-waypoint card) ----
// Shows within SCOPE_ON_M of the waypoint the UAV is heading for, stays while passing it and
// hides SCOPE_OFF_M after it (or back past SCOPE_ON_M if the UAV turns away before reaching it).
// North up. Green ring = 5 m, dashed = 10 m; the scale zooms in by itself as the UAV gets closer.
const SCOPE_ON_M = 50, SCOPE_OFF_M = 25, SCOPE_PASS_M = 15, SCOPE_R_PX = 186;
const SCOPE_EDGE_M = 50;   // metres from the waypoint to the scope's edge (fixed scale)
let scopeIdx = null, scopeMin = Infinity, scopeDone = null;
let scopeOn = true;
try { scopeOn = localStorage.getItem('uavmap-scope') !== 'off'; } catch (e) { /* no storage */ }
function scopeSvg(u, w) {
  const s = SCOPE_R_PX / SCOPE_EDGE_M;                    // pixels per metre
  const kx = 111320 * Math.cos(w.lat * Math.PI / 180);
  let x = (u.lon - w.lon) * kx * s, y = -(u.lat - w.lat) * 110574 * s;
  const r = Math.hypot(x, y), lim = SCOPE_R_PX + 6;
  if (r > lim) { x *= lim / r; y *= lim / r; }            // keep the UAV just inside the view
  const c = SCOPE_R_PX + 10, rot = uavTurn;
  return `<svg class="scope" width="${2 * c}" height="${2 * c}" viewBox="${-c} ${-c} ${2 * c} ${2 * c}">`
    + `<circle r="${20 * s}" fill="none" stroke="#777" stroke-width="1" stroke-dasharray="2 3"/>`
    + `<circle r="${10 * s}" fill="none" stroke="#66bb6a" stroke-width="1.5"/>`
    + `<text x="${20 * s + 3}" y="4" font-size="11" font-family="monospace" fill="#9e9e9e">20 m</text>`
    + `<text x="${10 * s + 3}" y="4" font-size="11" font-family="monospace" fill="#66bb6a">10 m</text>`
    + `<path d="M0 -4 V4 M-4 0 H4" stroke="currentColor" stroke-width="1.2"/>`
    + `<g transform="translate(${x.toFixed(1)} ${y.toFixed(1)}) rotate(${rot})" stroke-linecap="round">`
    + `<line x1="0" y1="-8" x2="0" y2="-16" stroke="#000" stroke-width="4"/><line x1="0" y1="-8" x2="0" y2="-16" stroke="#fff" stroke-width="2"/>`
    + `<circle r="8" fill="none" stroke="#000" stroke-width="4"/><circle r="8" fill="none" stroke="#fff" stroke-width="2"/>`
    + `<circle r="1.33" fill="#e53935"/></g></svg>`;
}
function scopeFor(u) {   // the waypoint index to show in the scope, or null
  if (!scopeOn || !M) return null;
  const W = liveWps();
  const dist = i => (W[i] ? map.distance([u.lat, u.lon], [W[i].lat, W[i].lon]) : Infinity);
  if (scopeIdx !== null) {
    // passed = it got within SCOPE_PASS_M, or the distance is growing again (it is moving away);
    // the chosen one is never done: the scope shows whenever the UAV is within SCOPE_ON_M of it
    const d = dist(scopeIdx), chosen = scopeIdx === pinIdx;
    scopeMin = Math.min(scopeMin, d);
    const passed = !chosen && (scopeMin <= SCOPE_PASS_M || d > scopeMin + 5);
    if (d > (passed ? SCOPE_OFF_M : SCOPE_ON_M)) { scopeDone = scopeIdx; scopeIdx = null; }
  }
  const want = pinIdx !== null ? pinIdx : nextIdx;
  if (scopeIdx !== null && pinIdx !== null && scopeIdx !== want) scopeIdx = null;   // another one was chosen
  if (scopeIdx === null && want >= 0 && (want !== scopeDone || want === pinIdx) && dist(want) <= SCOPE_ON_M) {
    scopeIdx = want; scopeMin = dist(want);
  }
  return scopeIdx;
}
// bearing from a to b in degrees (0 = north) and as a compass point
function bearingTo(a, b) {
  const kx = Math.cos(a.lat * Math.PI / 180);
  return (Math.atan2((b.lon - a.lon) * kx, b.lat - a.lat) * 180 / Math.PI + 360) % 360;
}
const COMPASS = ['N', 'NE', 'E', 'SE', 'S', 'SW', 'W', 'NW'];
function compassPt(b) { return COMPASS[Math.round(b / 45) % 8]; }
const fmtDist = d => (d >= 1000 ? `${(d / 1000).toFixed(2)} km` : `${Math.round(d)} m`);
function showNext(u, best, stale) {
  const box = $('nextwp');
  if (!M || !u || u.lat === null || u.lat === undefined) { box.style.display = 'none'; return; }
  syncProgress();
  const wpD = wpDistances(M), last = M.wps.length - 1;
  let dist, direct = false;
  let onRouteNext = !!best && nextIdx !== -1;
  if (onRouteNext) {   // on the route (once past the last waypoint it stays on home)
    const leg = best.p.leg, prev = nextIdx;
    const cand = best.forward ? leg + 1 : leg;
    // a mission that ends back at home: before it starts, the UAV at home is also at the end of
    // the last leg. Not started yet (WP1 still next, near home): stay on WP1, straight line.
    const home = M.homePt || M.wps[0];
    if (prev === 0 && leg === last - 1 && last > 0 && map.distance([u.lat, u.lon], [home.lat, home.lon]) < 30) onRouteNext = false;
    else {
      nextIdx = cand;
      dist = Math.abs(wpD[nextIdx] - best.d);
      // last waypoint reached: home next, only after flying towards it (not by jumping there)
      if (best.forward && nextIdx === last && prev === last && dist < 15) nextIdx = -1;
    }
  }
  goOn(u, onRouteNext && nextIdx !== -1 ? (best.forward ? 1 : -1) : 0);
  if (!onRouteNext || nextIdx === -1) {   // straight line
    const t = nextIdx === -1 ? M.homePt : M.wps[nextIdx];
    dist = map.distance([u.lat, u.lon], [t.lat, t.lon]);
    direct = true;
  }
  const W = liveWps();
  let si = null, name, note = direct ? 'direct (off the route)' : '', scopeAt = null;
  if (target) {   // a target placed by hand: the card and the scope show it
    dist = map.distance([u.lat, u.lon], [target.lat, target.lon]);
    targetScope = dist <= (targetScope ? SCOPE_ON_M + 10 : SCOPE_ON_M);
    name = 'Target';
    const wp = nextIdx === -1 ? 'Home' : `WP${wpNumber(nextIdx)}`;
    note = `${compassPt(bearingTo(u, target))} of the UAV · next ${wp}`;
    if (targetScope) scopeAt = target;
  } else {
    si = scopeFor(u);
    const shown = si !== null ? si : pinIdx;
    if (shown !== null && shown !== undefined && W[shown] && (shown !== nextIdx || pinIdx !== null)) {
      // chosen, or just passed: the card stays on that waypoint (straight line to where it is now)
      dist = map.distance([u.lat, u.lon], [W[shown].lat, W[shown].lon]);
      direct = false; note = pinIdx !== null && autoNext ? 'until it is reached' : '';
    }
    if (!autoNext) note = 'manual';
    name = shown !== null && shown !== undefined && W[shown] ? `WP${wpNumber(shown)}` : nextIdx === -1 ? 'Home' : `WP${wpNumber(nextIdx)}`;
    if (si !== null && W[si]) scopeAt = W[si];
  }
  box.classList.toggle('folded', !nextOpen);
  box.classList.toggle('wide', nextOpen && scopeAt !== null);
  box.classList.toggle('target', !!target);
  const btn = (cls, txt, title) => `<button class="${cls}" title="${title}">${txt}</button>`;
  const tools = target
    ? btn('ntgtuav', '⌖', 'Move the target to where the UAV is now') + btn('ntgtdel', '✕', 'Remove the target: back to the waypoints')
    : btn('nprev', '◀', 'Waypoint before (manual: the card stays on it)') + btn('nnext', '▶', 'Waypoint after (manual: the card stays on it)')
      + btn('nauto' + (autoNext ? ' on' : ''), 'A', autoNext ? 'Automatic is on: goes to the next waypoint once this one is reached. Click for manual: stay on this one'
        : 'Manual: stays on this waypoint. Click for automatic: go to the next one once this one is reached')
      + btn('ntgtuav', '⌖', 'Target here: place a target where the UAV is now (or middle-click the map)');
  const far = fmtDist(dist), html = nextOpen
    ? `<button class="nfold" title="Hide">–</button><div class="row"><span class="wp">→ ${name}</span><span class="dist${far.length > 6 ? ' long' : ''}"></span></div>`
      + `<div class="nbar"><small>${note}</small><span class="ntools">${tools}</span></div>`
      + (scopeAt ? scopeSvg(u, scopeAt) : '')
    : `<span class="wp">→</span><button class="nfold" title="Show the distance to the next waypoint">+</button>`;
  if (html !== box._html) { box._html = html; box.innerHTML = html; box._far = null; }   // unchanged: no work
  if (nextOpen && far !== box._far) { box._far = far; box.querySelector('.dist').textContent = far; }   // most of the time only this
  box.classList.toggle('stale', !!stale);
  box.style.display = nextOpen ? 'block' : 'flex';
}
$('scopeon').checked = scopeOn;
$('scopeon').onchange = () => {
  scopeOn = $('scopeon').checked;
  try { localStorage.setItem('uavmap-scope', scopeOn ? 'on' : 'off'); } catch (e) { /* no storage */ }
  live();
};
// on press, not click: the card is rebuilt many times a second, a click could land on a new one
$('nextwp').onpointerdown = e => {
  if (e.button !== 0) return;
  if (e.target.closest('.nfold') || !nextOpen) { e.preventDefault(); nextOpen = !nextOpen; live(); return; }
  const b = e.target.closest('button');
  if (!b || !M) return;
  e.preventDefault();
  const last = liveWps().length - 1;
  const shown = scopeIdx !== null ? scopeIdx : pinIdx !== null ? pinIdx : nextIdx === -1 ? last + 1 : nextIdx;
  if (b.classList.contains('nprev')) { autoNext = false; pinWp(Math.max(0, Math.min(last, shown - 1))); }
  else if (b.classList.contains('nnext')) { autoNext = false; pinWp(Math.min(last, Math.max(0, shown + 1))); }
  else if (b.classList.contains('nauto')) {
    autoNext = !autoNext;
    if (!autoNext && shown <= last) pinWp(shown);   // manual: on the one shown (Home stays by itself)
  }
  else if (b.classList.contains('ntgtuav')) { if (uav && !problem(uav)) setTarget({ lat: uav.lat, lon: uav.lon }); }
  else if (b.classList.contains('ntgtdel')) setTarget(null);
  live();
};
// ---- target placed by hand (see `target` above) ----
const TARGET_ICON = L.divIcon({ className: 'tgticon', iconSize: [30, 30], iconAnchor: [15, 15],
  html: '<svg width="30" height="30" viewBox="-15 -15 30 30"><circle r="10" fill="none" stroke="#000" stroke-width="4"/>'
    + '<circle r="10" fill="none" stroke="#ff9800" stroke-width="2"/><path d="M0 -14V-5M0 5V14M-14 0H-5M5 0H14" stroke="#000" stroke-width="4"/>'
    + '<path d="M0 -14V-5M0 5V14M-14 0H-5M5 0H14" stroke="#ff9800" stroke-width="2"/><circle r="1.5" fill="#ff9800"/></svg>' });
function setTarget(t) {
  target = t ? { lat: t.lat, lon: t.lon } : null;
  targetScope = false;
  targetSet = true; shareView();
  try { localStorage.setItem('uavmap-target', JSON.stringify(target)); } catch (e) { /* no storage */ }
  drawTarget();
  trace('target', target ? { lat: +target.lat.toFixed(7), lon: +target.lon.toFixed(7) } : { removed: true });
  live();
}
function drawTarget() {
  if (!target) { if (targetMark) { targetMark.remove(); targetMark = null; } return; }
  if (!targetMark) {
    targetMark = L.marker([target.lat, target.lon], { icon: TARGET_ICON, draggable: true, keyboard: false, zIndexOffset: 950 })
      .bindTooltip('Target: drag to move it, right-click it to remove it (middle-click the map moves it there)',
                   { direction: 'top', offset: [0, -14] })
      .on('dragstart', () => { lastDragEvent = performance.now(); })
      .on('drag', () => { lastDragEvent = performance.now(); })
      .on('dragend', () => { lastDragEvent = performance.now(); const ll = targetMark.getLatLng(); setTarget({ lat: ll.lat, lon: ll.lng }); })
      .on('click', e => L.DomEvent.stopPropagation(e))
      .on('contextmenu', e => { if (e.originalEvent) e.originalEvent.preventDefault(); setTarget(null); })
      .addTo(map);
  } else targetMark.setLatLng([target.lat, target.lon]);
}
drawTarget();
// Where the UAV is on the route, and the clearance there: worked out once per telemetry
// sample, shared by the map part and the next-waypoint part below.
let located = null;
function locate() {
  const u = uav;
  if (located && located.u === u && located.M === M) return located;
  noteCourse(u);   // the route matching uses it: either part may run first
  const r = located = { u, M, bad: problem(u), best: null, onRoute: null, onGraph: null, text: '', color: undefined };
  if (r.bad) { r.text = r.bad; return r; }
  const age = Math.max(0, Math.round(TelemetryPanel.age(u, 'pos')));
  const lq = u.lq_up !== null && u.lq_up !== undefined && TelemetryPanel.age(u, 'link') < 5 ? `Radio LQ ${u.lq_up}%. ` : '';
  const tag = (u.demo ? 'SIMULATED. ' : '') + `Fix ${age} s old. ` + lq;
  // UAV altitude straight from the GPS: height above sea level (it drifts: the margin has to cover that)
  const asl = u.alt_asl_m;
  if (!M) { r.text = tag + `UAV ${Math.round(asl)} m ASL. No mission loaded`; return r; }
  // only route samples near the UAV need the exact (slower) distance: quick check first
  const kx = 111320 * Math.cos(u.lat * Math.PI / 180), NEAR = 120;
  const all = [], step = M.maxStep ??= M.pts.reduce((m, p, i) => (i ? Math.max(m, p.d - M.pts[i - 1].d) : m), 0.1);
  for (let i = 0; i < M.pts.length;) {
    const p = M.pts[i], ns = Math.abs(p.lat - u.lat) * 110574, ew = Math.abs(p.lon - u.lon) * kx, far = Math.max(ns, ew);
    if (far < NEAR) { all.push({ p, ...project(i, u.lat, u.lon) }); i++; continue; }
    // the samples after a far one are not near either: as many as it takes to fly here (not over the date line)
    i += Math.abs(p.lon - u.lon) > 180 ? 1 : Math.max(1, Math.floor((far - NEAR) * 0.7 / step));
  }
  // place on the graph: nearest part of the route flown in the UAV's direction
  // (out-and-back routes overlap, the course tells which way it is going)
  const cand = all.filter(n => n.off <= GRAPH_NEAR_M).map(n => {
    const diff = Math.abs(((uavCourse - legBearing(n.p)) + 540) % 360 - 180);
    return { ...n, forward: diff <= 90 };
  });
  const pick = list => list.reduce((a, b) => (b.off < a.off ? b : a));
  const best = r.best = cand.length ? pick(cand.filter(n => n.forward).length ? cand.filter(n => n.forward) : cand) : null;
  if (best) r.onGraph = { d: best.d, asl, forward: best.forward, inCorridor: best.off <= M.corridor };
  // every strip within the corridor counts for clearance (routes can cross themselves)
  const near = all.filter(n => n.off <= M.corridor);
  if (!near.length) { r.text = tag + 'OFF ROUTE: no obstacle data here'; r.color = '#e65100'; return r; }
  r.onRoute = { d: best && best.off <= M.corridor ? best.d : pick(near).d, asl };
  if (near.some(n => n.p.obs === null)) { r.text = tag + 'No obstacle data here'; r.color = '#e65100'; return r; }
  const clr = asl - Math.max(...near.map(n => n.p.obs));
  const margin = parseFloat($('clr').value) || 0;   // also covers the error of the GPS height (the user's choice)
  r.text = tag + `Clearance ${Math.round(clr)} m (UAV about ${Math.round(asl)} m ASL)`;
  r.color = clr < 0 ? '#b71c1c' : clr < margin ? '#e65100' : '#1b5e20';
  return r;
}
// the drone icon on the map: cheap, so its own limit (config.ini [map] uav_icon_rate)
function liveUav() { placeUav(uav, problem(uav)); }
// map part: clearance box, UAV on the graph
function liveMap() {
  const r = locate();
  onRoute = r.onRoute; onGraph = r.onGraph;
  say('live', r.text, r.color); draw();
}
// next-waypoint part: distance and approach scope
function liveNext() {
  const r = locate(), u = r.u;
  showNext(u && u.lat !== null && u.lat !== undefined ? u : null, r.best, !!r.bad);
  showTarget(trackTarget(u && u.lat !== null && u.lat !== undefined ? u : null));
}
// Altitude marker on the telemetry panel: the altitude of one waypoint.
// markerCfg.mode 'normal' (default): the next waypoint, as in the next waypoint card, only while
// the flight mode is WP. 'strg': shown all the time, the waypoint chosen like this:
// - at the start (or a new mission) the closest waypoint; on a mission that ends back at home,
//   WP1 while the UAV is still at home (the last waypoint is there too)
// - while the UAV gets closer it stays, remembering the closest distance reached
// - it moves to the next waypoint in order (WP3 -> WP4) once the UAV is markerCfg.awayM further
//   than that, or (markerCfg.early) earlier, once it moves away (more than GPS jitter) and the
//   next waypoint is closer than this one (waypoints closer together than markerCfg.awayM)
// - after the last waypoint: no marker
// config.ini [horizon] altitude_marker, marker_mode, marker_switch_after_m, marker_switch_early, marker_gps_jitter_m
const markerCfg = { on: true, mode: 'normal', awayM: 150, early: true, jitterM: 5 };
let wpTgt = { key: null, i: null, dmin: Infinity };
function trackTarget(u) {
  if (!markerCfg.on || !M || !M.wps || !M.wps.length || !u || problem(u)) return null;
  if (markerCfg.mode !== 'strg') {   // normal: next waypoint (showNext() ran just before), WP mode only
    if (!/^WP/.test(String(u.flight_mode || '').trim().toUpperCase())) return null;
    const i = pinIdx !== null ? pinIdx : nextIdx;   // the waypoint the card shows (chosen or next)
    const w = nextMission === M && i >= 0 ? M.wps[i] : null;
    return w && isFinite(w.asl) ? w.asl : null;
  }
  const wps = M.wps, last = wps.length - 1, dist = i => map.distance([u.lat, u.lon], [wps[i].lat, wps[i].lon]);
  const key = M._tgtKey || (M._tgtKey = wps.map(w => `${w.lat},${w.lon}`).join(';'));
  if (wpTgt.key !== key) {   // a new mission (re-analysing the same one keeps the marker where it is)
    let i = 0;
    wps.forEach((w, k) => { if (dist(k) < dist(i)) i = k; });
    const home = M.homePt || wps[0];
    if (i === last && last > 0 && map.distance([u.lat, u.lon], [home.lat, home.lon]) < 30) i = 0;
    wpTgt = { key, i, dmin: dist(i) };
  }
  while (wpTgt.i <= last) {
    const d = dist(wpTgt.i);
    wpTgt.dmin = Math.min(wpTgt.dmin, d);
    const away = d - wpTgt.dmin;
    const nextCloser = markerCfg.early && wpTgt.i < last && away > markerCfg.jitterM && dist(wpTgt.i + 1) < d;
    if (away <= Math.max(markerCfg.awayM, markerCfg.jitterM) && !nextCloser) break;
    wpTgt.i++; wpTgt.dmin = Infinity;
  }
  const w = wps[wpTgt.i];
  return w && isFinite(w.asl) ? w.asl : null;
}
// the pop-out panel gets the marker through a browser channel (it has no mission of its own)
const panelChannel = 'BroadcastChannel' in window ? new BroadcastChannel('uavmap-panel') : null;
let panelTarget = null;
function showTarget(a) {
  if (a === panelTarget) return;
  panelTarget = a;
  try { tpanel.setTarget(a); } catch (e) { /* panel not made yet (page still starting) */ }
  if (panelChannel) panelChannel.postMessage({ target: a });
}
if (panelChannel) panelChannel.onmessage = e => { if (e.data && e.data.hello) panelChannel.postMessage({ target: panelTarget }); };
function live() { located = null; liveUav(); liveMap(); liveNext(); }   // everything now (settings changed, 1 s check)

// The graph is drawn in layers, each a stored picture of itself and all below it (graphLayer()): the buildings
// (grid, bars, alert level: a rectangle per sample, by far the most work), the flight (radio lines, plan, waypoint
// numbers), the radio obstacles and the legend. Each is only redrawn when what it shows or the size changes
// (graphVer: results or settings); mouse movement and live updates only copy the last one and draw the crosshair,
// the selected point and the UAV on top.
let graphVer = 0;
const graphLayers = { walls: null, flight: null, marks: null };
function graphLayer(name, key, W, H, r, paint) {   // key: a list of what it shows; paint(g): on what is below it
  const old = graphLayers[name];
  if (old && old.key.length === key.length && old.key.every((v, i) => v === key[i])) return old;
  const canvas = old?.canvas || document.createElement('canvas');
  canvas.width = Math.round(W * r); canvas.height = Math.round(H * r);   // empties it too (as the graph's: draw())
  const g = canvas.getContext('2d');
  g.setTransform(r, 0, 0, r, 0, 0);
  paint(g);
  return graphLayers[name] = { key, canvas };
}
function copyLayer(g, layer, r) { g.setTransform(1, 0, 0, 1, 0, 0); g.drawImage(layer.canvas, 0, 0); g.setTransform(r, 0, 0, r, 0, 0); }
let GX = 150;   // graph: plot area starts GX px from the left (legend column + heights); set in draw()
const GR = 10;   // and ends GR px from the right
const GRAPH_W = 3;   // the flight line
// radio lines: the signs of the flight line below them (the dots: round, no longer than nothing)
const WEAK_LINE = { dash: [DASH, GAP_MIN], w: 1.4, cap: 'butt' }, LOST_LINE = { dash: [0, DOT_EVERY], w: 2 * DOT_R[0], cap: 'round' };
const FLOOR_STEP_PX = 3;   // radio lines: one point every this many pixels (the worst of the route in it)
const TOP_LABEL_PX = 250;   // radio lines above the graph: at most one "full/lost ↑ m" label per this many pixels
const LABEL_ROOM_PX = 100;   // between the middles of two of them
const TOP_GAP_PX = 60;      // and a stretch above the graph only ends at a gap wider than this (no rays)
function graphScale(W, H, margin, compare) {
  if (!M.scaleCache || M.scaleCache.key !== `${graphVer}|${margin}|${compare}`) {
    let hi = -Infinity, lo = Infinity;
    M.pts.forEach(p => {
      for (const v of [p.plan, p.obs === null ? null : p.obs + margin, p.lineTop, compare ? p.ob : null]) {
        if (v === null || v === undefined) continue;
        if (v > hi) hi = v; if (v < lo) lo = v;
      }
    });
    // the radio lines do not change the scale: above the top they are cut and marked (drawRadioLines)
    M.scaleCache = { key: `${graphVer}|${margin}|${compare}`, hi, lo };
  }
  let { hi, lo } = M.scaleCache;
  if (onGraph) { hi = Math.max(hi, onGraph.asl); lo = Math.min(lo, onGraph.asl); }
  const top = Math.ceil((hi + 10) / 10) * 10, bottom = Math.min(0, Math.floor(lo / 10) * 10);
  return { top, bottom, X: d => GX + (W - GX - GR) * d / (M.total || 1), Y: v => H - 20 - (H - 30) * (v - bottom) / (top - bottom) };
}
// legend column on the left of the graph: a sample of each element and a few words
function legendItems(compare) {
  const t = TH(), items = [], ring = [{ x: 0, y: 0 }, { x: 22, y: 0 }];
  // the flight line as the map and the graph draw it
  const flight = (name, weak, st) => items.push([name, g2 => drawSignal(g2, [signalDrawn({ at: [0, 1], weak: [weak, weak], st: [st, st] }, ring)], t.line, GRAPH_W)]);
  const cut = (name, draw) => items.push([name, g2 => { g2.save(); g2.beginPath(); g2.rect(0, -8, 22, 16); g2.clip(); draw(g2); g2.restore(); }]);   // two dashes: the ends of both
  const floor = (name, { dash, w, cap }, x) => cut(name, g2 => { g2.strokeStyle = t.floor; g2.lineWidth = w; g2.lineCap = cap; g2.setLineDash(dash); g2.beginPath(); g2.moveTo(x, 0); g2.lineTo(28, 0); g2.stroke(); });
  flight(LOS ? 'full signal' : 'plan', 0, 0);
  if (LOS) {
    cut('weak signal', g2 => drawSignal(g2, [signalDrawn({ at: [0, 1], weak: [.01, .01], st: [0, 0] }, [{ x: -6, y: 0 }, { x: 28, y: 0 }])], t.line, GRAPH_W));
    flight('lost signal', LOST, 0);
  }
  flight('too close', 0, 1); flight('would hit', 0, 2);
  items.push(
    ['building', g2 => { g2.fillStyle = 'rgba(229,57,53,.75)'; g2.fillRect(7, -6, 8, 12); }],
    ['alert level', g2 => { g2.fillStyle = '#fb8c00'; g2.fillRect(0, -1, 22, 2); }]);
  if (LOS) { floor('weak below', WEAK_LINE, -6); floor('lost below', LOST_LINE, 2); }
  if (compare) items.push(['Open Bldgs', g2 => { g2.strokeStyle = 'rgba(96,125,139,.9)'; g2.lineWidth = 1; g2.setLineDash([3, 3]); g2.beginPath(); g2.moveTo(0, 0); g2.lineTo(22, 0); g2.stroke(); g2.setLineDash([]); }]);
  if (peaks.length) items.push(['radio obstacle', g2 => { g2.fillStyle = PEAK_COL; g2.strokeStyle = '#000'; g2.lineWidth = 1; g2.beginPath(); g2.moveTo(11, -6); g2.lineTo(17, 5); g2.lineTo(5, 5); g2.closePath(); g2.fill(); g2.stroke(); }]);
  items.push(['UAV', g2 => { [['#000', 4], ['#fff', 2]].forEach(([c, w]) => { g2.strokeStyle = c; g2.lineWidth = w; g2.beginPath(); g2.arc(11, 0, 5, 0, 7); g2.stroke(); }); }]);
  return items;
}
// where the plot starts: right after the longest legend label and the height numbers. "radio obstacle" always
// counts: the graph does not move when the first one is found.
const TEXT_WIDE = new Map();   // the graph's words: how wide each one is (measuring them at every redraw takes time)
function textWide(g, text) {
  if (!TEXT_WIDE.has(text)) TEXT_WIDE.set(text, g.measureText(text).width);
  return TEXT_WIDE.get(text);
}
function graphLeft(g, compare) {
  g.save(); g.font = '11px sans-serif';
  const label = Math.max(...legendItems(compare).map(([l]) => textWide(g, l)), textWide(g, 'radio obstacle'));
  const nums = textWide(g, '8888');
  g.restore();
  return Math.ceil(36 + label + 8 + nums + 6);
}
function drawLegend(g, H, compare) {
  const t = TH(), items = legendItems(compare);
  g.save(); g.font = '11px sans-serif'; g.textBaseline = 'middle';
  items.forEach(([label, sample], i) => {
    const y = 14 + i * 16;
    if (y > H - 26) return;
    g.save(); g.translate(8, y); sample(g); g.restore();
    g.fillStyle = t.legend; g.fillText(label, 36, y);
  });
  g.fillStyle = t.gridText; g.textBaseline = 'alphabetic'; g.fillText('m ASL', GX - 40, H - 6);
  g.restore();
}
function drawPlan(g, X, Y) {   // the flight line: as on the map, on a dark edge (light in the light theme)
  const drawn = signalLegs(false).map(leg => signalDrawn(leg, leg.of.map(j => ({ x: X(M.pts[j].d), y: Y(M.pts[j].plan) }))));
  g.save(); g.strokeStyle = TH().numOutline; g.lineWidth = GRAPH_W + 2; g.lineJoin = 'round'; g.beginPath();
  drawn.forEach(({ ring }) => ring.forEach((q, i) => g[i ? 'lineTo' : 'moveTo'](q.x, q.y)));
  g.stroke(); g.restore();
  drawSignal(g, drawn, TH().line, GRAPH_W);
}
// For the radio lines: the highest lostBelow and fullFrom in each stretch of the graph (bin: its number for a
// distance), of the rays that decide its samples (p.radio): so the lines cross the flight line where its own signs
// change. The ray with the worst link goes first: most of the others are then known to be lower after a few
// tries (Link.floor()). NaN: a ray with missing terrain, the line is broken there.
function floorBins(bin) {
  const parts = new Map(), lost = new Map(), full = new Map();
  M.pts.forEach(p => {
    const k = bin(p.d), a = p.radio;
    let t = parts.get(k);
    if (!t) parts.set(k, t = { rays: [], worst: null, gap: false });
    if (!a || a.m === null) { t.gap = true; return; }
    if (t.rays[t.rays.length - 1] === a) return;
    t.rays.push(a);
    if (!t.worst || a.m < t.worst.m) t.worst = a;
  });
  parts.forEach((t, k) => {
    let low = -Infinity, high = -Infinity;
    if (t.gap) low = high = NaN;
    else for (const a of [t.worst, ...t.rays]) {
      low = Math.max(low, a.floor(0, low) ?? Infinity);
      high = Math.max(high, a.floor(WEAK_DB, high) ?? Infinity);
    }
    lost.set(k, low); full.set(k, high);
  });
  return [lost, full];
}
function drawWalls(g, W, H, X, Y, bottom, top, margin, compare) {
  g.font = '11px sans-serif'; g.fillStyle = TH().gridText; g.strokeStyle = TH().gridLine;
  for (let i = 0; i <= 4; i++) {
    const v = bottom + (top - bottom) * i / 4, d = M.total * i / 4;
    g.beginPath(); g.moveTo(GX, Y(v)); g.lineTo(W - GR, Y(v)); g.stroke();
    g.textAlign = 'right'; g.fillText(Math.round(v), GX - 5, Y(v) + 4); g.textAlign = 'start';
    g.fillText((d / 1000).toFixed(1) + ' km', Math.max(GX + 2, Math.min(X(d) - 12, W - 42)), H - 6);
  }
  // what the route line crosses (exact)
  g.fillStyle = 'rgba(229,57,53,.45)';
  for (let i = 0, b = M.bars || [], foot = Y(bottom); i < b.length; i += 3) {
    const x = X(b[i]), y = Y(b[i + 2]);
    g.fillRect(x, y, Math.max(1, X(b[i + 1]) - x), foot - y);
  }
  // alert level: tallest obstacle within the 20 m corridor + margin (what UNSAFE / CAUTION use)
  g.fillStyle = '#fb8c00';
  for (let i = 0, n = M.pts.length; i < n;) {   // samples of the same height in a row: one line
    const p = M.pts[i];
    let k = i;
    while (k + 1 < n && M.pts[k + 1].obs === p.obs) k++;
    if (p.obs !== null) { const x = X(p.from); g.fillRect(x, Math.floor(Y(p.obs + margin)), X(M.pts[k].to) - x + .5, 2); }
    i = k + 1;
  }
  if (compare) {   // Open Buildings, for comparison (optional)
    g.strokeStyle = 'rgba(96,125,139,.9)'; g.lineWidth = 1; g.setLineDash([3, 3]); g.beginPath();
    let pen = false;
    M.pts.forEach(p => { if (p.ob === null) { pen = false; return; } g[pen ? 'lineTo' : 'moveTo'](X(p.d), Y(p.ob)); pen = true; });
    g.stroke(); g.setLineDash([]);
  }
}
function drawFlight(g, W, X, Y, top) {
  if (LOS) {   // radio: below the dotted line it is lost (dots), below the dashed one weak (dashes)
    // one point every FLOOR_STEP_PX, the highest value in that stretch (you need to be above the worst one),
    // nothing smoothed: where a line crosses the flight line, the flight line's own signs change too.
    // They do not change the graph's scale: where a line is above the top it is cut, and the stretch is
    // marked at the top edge with its highest value ("lost ↑320 m").
    // Rays where even LINK_FLOOR_MAX is not enough count as Infinity (shown as ">1000 m").
    const [lostBins, fullBins] = floorBins(d => Math.floor((X(d) - GX) / FLOOR_STEP_PX));
    const line = (bins, { dash, w, cap }) => {   // -> {bars: the stretches above the top, parts: its labels}
      const xk = k => GX + (k + 0.5) * FLOOR_STEP_PX, bars = [], over = [];
      g.save(); g.strokeStyle = TH().floor; g.lineWidth = w; g.lineCap = cap; g.lineJoin = 'round'; g.setLineDash(dash); g.beginPath();
      let last = null, bar = null, run = null;
      [...bins.keys()].sort((a, b) => a - b).forEach(k => {
        const h = bins.get(k), x = xk(k), up = h > top, y = Y(Math.min(h, top));
        if (Number.isNaN(h)) { last = bar = run = null; return; }
        if (last && !(up && last.up)) g.lineTo(x, y);   // up to the top edge, and down from it
        else g.moveTo(x, y);
        last = { up };
        if (!up) { bar = null; return; }
        if (bar) bar.k1 = k; else bars.push(bar = { k0: k, k1: k });
        // one label for stretches close together (TOP_GAP_PX)
        if (run && (k - run.k1) * FLOOR_STEP_PX <= TOP_GAP_PX) { run.k1 = k; run.pts.push([k, h]); }
        else over.push(run = { k0: k, k1: k, pts: [[k, h]] });
      });
      g.stroke(); g.restore();
      const half = FLOOR_STEP_PX / 2;
      // one label per TOP_LABEL_PX of a stretch, centred on its part, showing that part's highest value
      const parts = over.flatMap(r => {
        const a = xk(r.k0) - half, b = xk(r.k1) + half, n = Math.max(1, Math.round((b - a) / TOP_LABEL_PX)), w = (b - a) / n;
        return Array.from({ length: n }, (_, i) => {
          const pa = a + i * w, pb = pa + w;
          return { a: pa, b: pb, max: Math.max(...r.pts.filter(([k]) => xk(k) >= pa - 0.01 && xk(k) <= pb + 0.01).map(([, h]) => h), -Infinity) };
        }).filter(p => p.max > -Infinity);
      });
      return { bars: bars.map(r => ({ a: xk(r.k0) - half, b: xk(r.k1) + half })), parts };
    };
    const lost = line(lostBins, LOST_LINE), full = line(fullBins, WEAK_LINE);
    // marks at the top edge: a short bar over each stretch and its highest value
    const yT = Y(top), val = v => (v === Infinity ? `>${LINK_FLOOR_MAX}` : Math.round(v)) + ' m';
    const bar = (r, h, alpha) => {
      const a = Math.max(r.a, GX), b = Math.min(r.b, W - GR);
      g.globalAlpha = alpha; g.fillStyle = TH().floor; g.fillRect(a, yT, Math.max(2, b - a), h); g.globalAlpha = 1;
    };
    const label = (p, txt) => {
      const a = Math.max(p.a, GX), b = Math.min(p.b, W - GR);
      g.font = '11px system-ui,sans-serif'; g.textAlign = 'center'; g.textBaseline = 'top';
      const tw = g.measureText(txt).width, x = Math.min(Math.max((a + b) / 2, GX + tw / 2 + 2), W - GR - tw / 2 - 2);
      g.fillStyle = TH().chart; g.fillRect(x - tw / 2 - 2, yT + 4, tw + 4, 13);   // the lines pass behind it
      g.fillStyle = TH().legend; g.fillText(txt, x, yT + 5); g.textAlign = 'left'; g.textBaseline = 'alphabetic';
    };
    lost.bars.forEach(r => bar(r, 3, 1));
    full.bars.forEach(r => bar(r, 2, 0.6));
    lost.parts.forEach(p => label(p, `lost ↑${val(p.max)}`));
    // full-signal labels only where there is room beside the "lost" ones
    full.parts.filter(p => !lost.parts.some(l => Math.abs(l.a + l.b - p.a - p.b) < 2 * LABEL_ROOM_PX))
      .forEach(p => label(p, `full ↑${val(p.max)}`));
  }
  drawPlan(g, X, Y);
  g.strokeStyle = TH().tick; g.lineWidth = 1.2;   // waypoint ticks across the line
  M.pts.forEach(p => {
    if (!((p.leg === 0 && p.t === 0) || p.t === 1)) return;
    g.beginPath(); g.moveTo(X(p.d), Y(p.plan) - 6); g.lineTo(X(p.d), Y(p.plan) + 6); g.stroke();
  });
  // waypoint numbers above the flight line, in its colour (dark outline to stay readable)
  g.save();
  g.font = 'bold 16px sans-serif'; g.textAlign = 'center'; g.textBaseline = 'bottom';
  g.lineJoin = 'round'; g.lineWidth = 4; g.strokeStyle = TH().numOutline; g.fillStyle = TH().line[0];
  M.pts.forEach(p => {
    if (!((p.leg === 0 && p.t === 0) || p.t === 1)) return;
    const n = String(wpNumber(p.t === 0 ? 0 : p.leg + 1)), x = Math.max(GX + 8, Math.min(X(p.d), W - 18)), y = Math.max(18, Y(p.plan) - 6);
    g.strokeText(n, x, y); g.fillText(n, x, y);
  });
  g.restore();
}
const MARK_UNDER = 16;
function drawMarks(g, H, X, Y, compare) {
  g.font = '11px sans-serif';
  // numbered purple triangles where the link is worst behind that obstacle, under the flight line: it stays in view.
  // One that would lie on a worse one is left out (the list and the map have them all)
  const taken = [];
  peaks.forEach((o, k) => {
    if (taken.some(x => Math.abs(x - X(o.worst.d)) < 14)) return;
    taken.push(X(o.worst.d));
    const p = o.worst, x = X(p.d), y = Math.min(Y(p.plan) + MARK_UNDER, H - 27);
    g.fillStyle = PEAK_COL; g.strokeStyle = '#000'; g.lineWidth = 1.5; g.lineJoin = 'round';
    g.beginPath(); g.moveTo(x, y - 9); g.lineTo(x + 8.5, y + 6); g.lineTo(x - 8.5, y + 6); g.closePath(); g.fill(); g.stroke();
    g.fillStyle = '#fff'; g.font = 'bold 9px sans-serif'; g.textAlign = 'center'; g.fillText(k + 1, x, y + 4.5); g.textAlign = 'start';
    g.font = '11px sans-serif';
  });
  drawLegend(g, H, compare);
}
let chartSize = null;   // kept: asking for it makes the browser lay the page out, many times a second in flight
let drawn = null;       // what the graph shows now: live updates that move nothing on it draw nothing
if ('ResizeObserver' in window) new ResizeObserver(() => { chartSize = null; draw(); }).observe($('chart'));
function draw() {
  const c = $('chart'), g = c.getContext('2d'), r = window.devicePixelRatio || 1;
  const { W, H } = chartSize ||= { W: c.clientWidth, H: c.clientHeight };
  // whole dots, compared as they are set (a canvas takes W * r cut down: at 125 or 150 % it was made anew at every draw)
  const cw = Math.round(W * r), ch = Math.round(H * r);
  if (c.width !== cw || c.height !== ch) { c.width = cw; c.height = ch; drawn = null; }
  if (!M || M.pts[0].plan === undefined) {
    if (drawn === '') return;
    drawn = '';
    g.setTransform(r, 0, 0, r, 0, 0); g.clearRect(0, 0, W, H);
    return;
  }
  const margin = parseFloat($('clr').value) || 0;
  const compare = $('compare').checked && source() !== 'ob' && M.pts[0].ob !== undefined;
  GX = graphLeft(g, compare);
  const { top, bottom, X, Y } = graphScale(W, H, margin, compare);
  const key = `${graphVer}|${W}|${H}|${r}|${top}|${bottom}|${margin}|${compare}|${GX}`;
  const at = onGraph && [X(onGraph.d), Y(onGraph.asl), speedLine(uav && uav.speed_ms)].map(v => Math.round(2 * v));   // half pixels
  const now = `${key}|${sel && sel.d}|${hover && hover.d}|${at}|${onGraph && onGraph.forward}|${onGraph && onGraph.inCorridor}`;
  if (now === drawn) return;
  drawn = now;
  const walls = graphLayer('walls', [M.bars, W, H, r, top, bottom, margin, compare, GX, LIGHT], W, H, r, o => drawWalls(o, W, H, X, Y, bottom, top, margin, compare));
  const flight = graphLayer('flight', [walls, M.clear, M.radio?.lk], W, H, r, o => { copyLayer(o, walls, r); drawFlight(o, W, X, Y, top); });
  const marks = graphLayer('marks', [flight, peaks, M.radio?.sum], W, H, r, o => { copyLayer(o, flight, r); drawMarks(o, H, X, Y, compare); });
  g.setTransform(r, 0, 0, r, 0, 0);
  g.clearRect(0, 0, W, H);
  copyLayer(g, marks, r);
  if (sel) { g.fillStyle = TH().sel; g.fillRect(X(sel.d), 10, 1, H - 30); }
  if (hover) {   // crosshair and markers at the hovered sample
    g.strokeStyle = TH().cross; g.lineWidth = 1; g.setLineDash([4, 3]);
    g.beginPath(); g.moveTo(X(hover.d), 10); g.lineTo(X(hover.d), H - 20); g.stroke(); g.setLineDash([]);
    const dot = (v, col) => { if (v === null || v === undefined) return; g.fillStyle = col; g.strokeStyle = '#000'; g.beginPath(); g.arc(X(hover.d), Y(v), 4, 0, 7); g.fill(); g.stroke(); };
    dot(hover.obs, '#e53935'); dot(hover.plan, TH().line[0]);
  }
  if (onGraph) {   // the UAV icon, pointing right when flying forward along the route, left when coming back
    // same icon as on the map: ring, red dot, speed line pointing along the route
    const rr = UAV_RING_R, len = speedLine(uav && uav.speed_ms), sgn = onGraph.forward ? 1 : -1;
    g.save(); g.translate(X(onGraph.d), Y(onGraph.asl));
    g.globalAlpha = onGraph.inCorridor ? 1 : 0.5;   // faded: off the obstacle corridor
    g.lineCap = 'round';
    [['#000', 5], ['#fff', 2.5]].forEach(([col, w]) => {
      g.strokeStyle = col; g.lineWidth = w;
      g.beginPath(); g.moveTo(sgn * rr, 0); g.lineTo(sgn * (rr + len), 0); g.stroke();
      g.beginPath(); g.arc(0, 0, rr, 0, 2 * Math.PI); g.stroke();
    });
    g.fillStyle = '#e53935'; g.strokeStyle = '#000'; g.lineWidth = 0.4;
    g.beginPath(); g.arc(0, 0, UAV_DOT_R, 0, 2 * Math.PI); g.fill(); g.stroke();
    g.restore();
  }
}

async function request(url, options) {
  const res = await fetch(url, options);
  if (/octet-stream/.test(res.headers.get('Content-Type'))) return res.arrayBuffer();   // a line of sight (losFile) or a route check (checkFile)
  const body = await res.json();
  if (!res.ok) throw new Error(body.error);
  return body;
}
async function refreshSaved() {
  const list = await request('/api/missions');
  $('saved').replaceChildren(new Option(list.length ? 'choose…' : 'none yet', ''), ...list.map(m => new Option(m.label, m.id)));
}
// Clear all: the saved route checks and lines of sight on this computer. The mission on the map stays there.
let clearTimer = 0;
function clearNote(text) {   // in its own line: the result box keeps the result of the mission on the map
  $('clearnote').textContent = text;
  clearTimeout(clearTimer);
  clearTimer = setTimeout(() => { $('clearnote').textContent = ''; }, 10000);
}
$('clearsaved').onclick = async () => {
  const call = body => request('/api/missions/clear', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  const mb = b => `${b >= 1e7 ? Math.round(b / 1e6) : (b / 1e6).toFixed(1)} MB`;
  $('clearsaved').disabled = true;
  try {
    const is = await call({ ask: true });
    if (!is.missions && !is.bytes) return clearNote('Nothing is saved.');
    if (!confirm(`Remove all saved missions (${is.missions}) and their line of sight results, ${mb(is.bytes)}? This cannot be undone.\n\n`
      + 'A mission that you never saved as a file is lost. Your mission files, flight recordings, building data and downloaded areas stay.')) return;
    const r = await call({});
    await refreshSaved();
    clearNote(r.kept ? `${r.kept} files were in use. Press Clear all again.` : `Removed: ${mb(r.bytes)} free again.`);
  } catch (e) { clearNote('Not removed: ' + e.message); } finally { $('clearsaved').disabled = false; }
};
// which mission of the file is checked (1 = the first): a file can hold several, each ending with
// flag 165; the menu under the file chooser shows when it does
let missionNo = 1;
function post(url, mission, preset, home, extra = {}) {
  return request(url, { method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ mission, preset, home, mission_no: missionNo, ...extra }) });
}
function missionMenu(m) {
  const n = (m && m.missions) || 1;
  missionNo = (m && m.mission) || 1;
  $('missionrow').hidden = n < 2;
  if (n < 2) return;
  $('missionSel').replaceChildren(...Array.from({ length: n }, (_, k) => new Option(`Mission ${k + 1} of ${n}`, k + 1)));
  $('missionSel').value = missionNo;
}
// what the page knows of the altitudes, sent with the line of sight: the server places the rays
// for them (adaptive rays, manuals/ADAPTIVE_RAYS.md)
function sameHome(a, b) {
  return !!a && !!b && Math.abs(a.lat - b.lat) < 1e-7 && Math.abs(a.lon - b.lon) < 1e-7;
}
function altBody(home = M && M.homePt) {
  const current = M && sameHome(home, M.homePt);
  const v = current ? parseFloat($('home').value) : home?.alt;
  return { alt_mode: $('mode').value, home_alt: Number.isFinite(v) ? v : null,
    home_ground: current ? M.home ?? null : null };
}
function matchingLos(r, m) {
  if (!r) return null;
  if (!sameHome(r.home_pt, m.home_pt || m.homePt)) {
    losMsg = 'The radio profile belongs to a different home. Calculate again.';
    return null;
  }
  return r;
}
// A route check: its samples come as columns since 0.587 (route_file.py), before as a list of rows with the
// same names (saved checks; the oldest have only `obs`). M.pts has one object per sample either way; the
// page adds what it works out from them (see renderNow(), exactProfile(), extras()).
class Sample {
  constructor(leg, t, d, lat, lon, ob, ground, ob_line, cov, city_h, suspect) {
    this.leg = leg; this.t = t; this.d = d; this.lat = lat; this.lon = lon;
    this.ob = ob; this.ground = ground; this.ob_line = ob_line; this.cov = cov; this.city_h = city_h; this.suspect = suspect;
    this.plan = this.obs = this.clr = this.st = this.lineTop = this.from = this.to = undefined;
    this.link = this.lst = this.radio = this.obk = this.tower = undefined;
  }
}
function checkFile(buf) {
  if (!(buf instanceof ArrayBuffer)) return buf;
  const size = new DataView(buf).getUint32(0, true), m = JSON.parse(new TextDecoder().decode(new Uint8Array(buf, 4, size)));
  const n = m.points, at = 4 + size;
  if (buf.byteLength !== at + n * 77) throw new Error('the route check file is damaged');
  const [t, d, lat, lon, ob, ground, ob_line, city_h, suspect] = Array.from({ length: 9 }, (_, k) => new Float64Array(buf, at + k * 8 * n, n));
  const leg = new Int32Array(buf, at + 72 * n, n), cov = new Uint8Array(buf, at + 76 * n, n), or = v => (v === v ? v : null);   // nan: no data
  m.pts = new Array(n);
  for (let i = 0; i < n; i++) m.pts[i] = new Sample(leg[i], t[i], d[i], lat[i], lon[i], or(ob[i]), or(ground[i]), or(ob_line[i]), cov[i], or(city_h[i]), or(suspect[i]));
  return m;
}
// A line of sight as the app keeps it: r.prof[source][sample] = a ray's profile (stepProf). Since 0.58
// it comes as bytes (losFile); up to 0.579 as text, still read for the saved missions: per ray
// [boundaries, heights] of runs of equal height in whole decimetres ("v": 3), [start and end of each
// run, its height twice] in metres (0.5), [{d, H}, ...] points before, and first one table without sources.
const SOURCES = ['city', 'ob', 'max'];
// The format is described in los_profiles.py. The heights are used where they are, not copied.
function losFile(buf) {
  const n = new DataView(buf).getUint32(0, true), r = JSON.parse(new TextDecoder().decode(new Uint8Array(buf, 4, n)));
  const s = r.steps;
  let pos = 4 + n;
  const read = (Type, m) => { const a = new Type(buf, pos, m); pos += a.byteLength; return a; };
  const ids = read(Int32Array, s.rays), steps = read(Int32Array, s.rays), ends = read(Int32Array, s.rays);
  const own = read(Uint8Array, s.rays);
  pos += -s.rays & 3;
  const table = m => read(s.wide ? Int32Array : Int16Array, m), [city, ob, max] = s.total.map(table);
  const highs = s.high && s.high.map(table);   // the highest of every BLOCK steps, since 0.601
  if (pos !== buf.byteLength) throw new Error('the line of sight file is damaged');
  r.prof = { city: {}, ob: {}, max: {} };
  const next = [[city, 0, 0], [ob, 0, 0], [max, 0, 0]];   // each table, where its next ray starts, also in its highs
  const ray = (t, i) => {
    const q = next[t], m = steps[i], P = stepProf(q[0], q[1], m, s.bin_m, ends[i] / 10);
    if (highs) { P.high = highs[t]; P.highAt = q[2]; P.gap = (own[i] & 16 << t) > 0; q[2] += Math.ceil(m / BLOCK); }
    q[1] += m;
    return P;
  };
  for (let i = 0; i < s.rays; i++) {
    const j = ids[i];
    r.prof.city[j] = r.prof.ob[j] = r.prof.max[j] = ray(0, i);   // the other two only where they differ
    if (own[i] & 1) r.prof.ob[j] = ray(1, i);
    if (own[i] & 2) r.prof.max[j] = ray(2, i);
  }
  return r;
}
// runs of equal height (boundaries b, one more than heights h, null = no terrain data), both in dm
function runProf(b, h, step) {
  const n = h.length, end = b[n] / 10;
  if (!n) return EMPTY_PROF;
  const at = b.map(v => Math.round(v / 10 / step));
  at[n] = Math.max(at[n - 1] + 1, Math.ceil(end / step - 1e-9));
  if (b.every((v, k) => k === n || (Math.abs(v / 10 - at[k] * step) < 0.06 && at[k] < at[k + 1]))) {
    const all = new Int32Array(at[n]);
    h.forEach((v, k) => all.fill(v === null ? GAP : v, at[k], at[k + 1]));
    return stepProf(all, 0, at[n], step, end);
  }
  const d = [], H = [];   // another step length than the check says: every boundary, and points between them
  let incomplete = false;
  h.forEach((v, k) => {
    const from = b[k] / 10, to = b[k + 1] / 10;
    if (v === null) { if (to > IGNORE_M && from < end - IGNORE_M) incomplete = true; return; }
    for (let x = from; x < to; x += step) { d.push(x); H.push(v / 10); }
    d.push(to); H.push(v / 10);
  });
  return { d: Float64Array.from(d), H: Float64Array.from(H), incomplete };
}
function savedProf(x, step) {
  if (!Array.isArray(x)) return EMPTY_PROF;
  if (x.length !== 2 || !Array.isArray(x[0])) return { d: Float64Array.from(x, p => p.d), H: Float64Array.from(x, p => p.H) };
  const [d, h] = x;
  if (d.length === h.length + 1) return runProf(d, h, step);
  const starts = h.map((_, k) => 2 * k).filter(k => k < h.length);
  return runProf([...starts.map(k => Math.round(d[k] * 10)), Math.round(d[d.length - 1] * 10)],
    starts.map(k => h[k] === null ? null : Math.round(h[k] * 10)), step);
}
function unpackLos(r) {
  if (r instanceof ArrayBuffer) return losFile(r);
  if (!r || !r.prof) return r;
  const step = r.info?.bin_m >= 0.1 ? r.info.bin_m : 5;
  const table = t => { const out = {}; for (const [j, x] of Object.entries(t)) out[j] = savedProf(x, step); return out; };
  if (!Object.keys(r.prof).some(k => SOURCES.includes(k))) { r.prof = table(r.prof); return r; }   // oldest saves
  for (const src of SOURCES) if (r.prof[src]) r.prof[src] = table(r.prof[src]);
  // 0 = same as city (sent once): "max" since 0.5, "ob" too since "v": 3
  for (const src of r.v >= 3 ? ['max', 'ob'] : ['max']) {
    const t = r.prof[src];
    if (t && r.prof.city) for (const j of Object.keys(t)) if (t[j] === EMPTY_PROF && r.prof.city[j]) t[j] = r.prof.city[j];
  }
  return r;
}
// the line of sight for the loaded mission, now (Calculate now, or the box switched on)
async function calcLos() {
  if (!M || busy || EDIT || !$('text').value.trim()) return;
  const mine = ++ticket;
  losPillStart(mine);
  losMsg = 'Calculating line of sight…'; LOS = null; render();
  let err = null, r = null;
  try { r = unpackLos(await post('/api/los', $('text').value, $('presetSel').value, M.homePt, { ...altBody(), page: TRACE.page })); }
  catch (e) { err = e.message; }
  losPillEnd(mine, err);
  if (mine !== ticket) return;
  losMsg = err ? 'Line of sight failed: ' + err : '';
  LOS = matchingLos(r, M);
  losButton(); render();
}
// drop the old mission first so it is never mistaken for the new one
function clearView() {
  EDIT = null;   // (the waypoint popup stays open while an edited route is checked again)
  M = null; LOS = null; sel = null; hover = null; peaks = []; cursor.remove(); $('tip').style.display = 'none'; if (hoverMark) hoverMark.remove();
  routeLayer.clearLayers(); obLayer.clearLayers(); $('report').textContent = ''; $('sec-report').classList.remove('has'); osd(); live(); showLoneHome();
}
function reset(text) {
  ticket++;
  busy = false;
  if (['wait', 'run'].includes(losPill.state)) losPillSet('idle');
  map.closePopup();   // another mission: its popup goes
  obSel = null;       // and its radio obstacle area
  nextMission = null; unpin(); scopeIdx = null; scopeDone = null;   // and where the UAV was in it
  clearView();
  say('banner', text);
}
// Invalidate old popup timers, requests and responses before changing the document.
function beginDocument() {
  documentId++;
  lastLinks = null;   // the line of sight before is not kept for another document
  selectionId++;
  clearTimeout(editTimer);
  clearTimeout(losEstTimer);
  losEstTicket++;
  editChain = Promise.resolve();
  flushPopup = null;
  wpPopupRefresh = null;
  editErrors.clear();
  homeOverride = mapHome;        // the home you set on the map stays for the next mission
  lastUavHome = pendingHome = null;   // the arm point is compared with the new mission's home again
  $('home').value = '';
  NEW = null; mapEmpty = false; unsaved = false;
  reset('Loading…');
  $('text').value = '';
  missionName = null;
  return documentId;
}
// Typed values go in first. One that was refused (editErrors) stops Save or the change of mission
// once, with the reason: the file does not hold what was typed. The next press goes on with the
// mission as the map shows it. While the box with the refused value is open it is tried again.
async function finishEdits(id, again) {
  if (flushPopup) flushPopup();
  let pending;
  do {
    pending = editChain;
    await pending;
  } while (id === documentId && pending !== editChain);
  if (id !== documentId) return false;
  if (!editErrors.size) return true;
  const [field, why] = editErrors.entries().next().value;
  editErrors.clear();
  say('banner', `WP${+field.split('/')[1] + 1} was not changed: ${why} Correct it, or ${again} again to go on without that change.`, '#b71c1c');
  return false;
}
async function switchSegment(n) {
  const id = documentId, choice = ++selectionId;
  const ok = await finishEdits(id, 'choose the mission');
  if (id !== documentId || choice !== selectionId) return;
  if (!ok && n !== missionNo) { $('missionSel').value = missionNo; return; }   // same mission: a new precision
  if (NEW) { if (!tooShort()) analyze(true, 'edit'); return; }   // it is in no file: never taken off the map
  documentId++;
  clearTimeout(editTimer);
  missionNo = n;
  analyze(false);
}
$('missionSel').onchange = () => switchSegment(+$('missionSel').value);
// The same file again, changed meanwhile in another program: browsers only report a choice that differs
// from the last one, so the box is emptied when it opens (and gets its file back on Cancel).
let fileBefore = null;
$('file').onclick = () => {
  fileBefore = new DataTransfer();   // a copy: the box empties its own list
  for (const f of $('file').files) fileBefore.items.add(f);
  $('file').value = '';
};
$('file').oncancel = () => { if (fileBefore?.files.length) $('file').files = fileBefore.files; };
$('file').onchange = async () => {
  const file = $('file').files[0];
  if (!file) return;
  const id = beginDocument();
  try {
    const text = await file.text();
    if (id !== documentId) return;
    $('text').value = text;
    missionName = file.name;
    missionNo = 1;
    analyze(false);
  } catch (e) {
    if (id === documentId) { mapEmpty = true; say('banner', 'Cannot read mission. ' + e.message, '#b71c1c'); }
  }
};
// home: null = mission file (mwp planned home) or WP1; else {lat, lon, src}
// mapHome: the one set with "Set home on map", until Reset or a reload. It wins over the UAV's arm
// point. A home that came with a saved check does not (homeOverride only).
let homeOverride = null, mapHome = null, picking = false, busy = false;
function uavHome() {
  if (!$('follow').checked || !uav || !uav.connected || uav.home_lat === null || uav.home_lat === undefined) return null;
  return { lat: uav.home_lat, lon: uav.home_lon, src: 'UAV arm point' };
}
async function analyze(keep = false, why = 'home') {
  // keep = update for a new home without clearing the current results first
  const known = uavHome();
  if (known && (!homeOverride || homeOverride !== mapHome)) homeOverride = known;   // arm point first: no second run
  const text = $('text').value, preset = $('presetSel').value, home = homeOverride;
  // A moved WP1 can also move the implicit home. Never send ground from the previous location, and
  // only the place of WP1: its altitude is the flight's, not a height of the ground station.
  const previous = keep && why === 'edit' ? M?.homePt : null, wp1 = EDIT?.wps?.[0];
  const resolved = previous?.src === 'WP1' ? wp1 && { lat: wp1.lat, lon: wp1.lon } : previous;
  const heights = altBody(home || resolved || null);
  const ta = performance.now();
  trace('check_start', { why: keep ? why : 'new', chars: text.length });
  if (!keep) reset('Analyzing…');
  else say('banner', !M ? 'Checking the route…' : why === 'edit' ? 'EDITED: checking the route…' : 'Updating for the new home…');
  const mine = ++ticket;
  busy = true;
  // route check and line of sight run at the same time (line of sight only when it is on)
  let shown = false, newLos = null, losErr = null;
  const withLos = losOn;
  updateEstimate();
  // re-checks while waypoints are edited are drafts: the app keeps only the newest of them
  const draft = keep && why === 'edit';
  if (withLos) {
    losPillStart(mine);
    post('/api/los', text, preset, home, { ...heights, draft, page: TRACE.page }).then(r => { newLos = unpackLos(r); }, e => { losErr = e.message; }).then(() => {
      losPillEnd(mine, losErr);
      if (mine !== ticket || !shown) return;   // not shown yet: picked up below
      losMsg = losErr ? 'Line of sight failed: ' + losErr : '';
      LOS = matchingLos(newLos, M);
      losButton(); render();
    });
  }
  try {
    const res = checkFile(await post('/api/analyze', text, preset, home, { ...heights, draft }));
    if (wpDragging) { trace('check_waits_for_drag', {}); await dragEnded(); }   // markers are not swapped under the mouse
    trace('check_done', { why: keep ? why : 'new', took_ms: Math.round(performance.now() - ta), current: mine === ticket });
    if (mine !== ticket) return;
    // the same mission checked again (edit, new home): the UAV's place in it is kept
    res._sameWps = !!(keep && M && res.wps && res.wps.length === M.wps.length);
    res._sameFile = !!(keep && M);
    clearView();
    losMsg = !withLos ? 'Line of sight: off (route check only). Calculate now works it out for this mission.'
      : losErr ? 'Line of sight failed: ' + losErr : newLos ? '' : 'Calculating line of sight…';
    LOS = matchingLos(newLos, res);
    shown = true;
    viewDraft = draft;
    show(res, !keep);
    refreshSaved();

  } catch (e) {
    trace('check_failed', { why: keep ? why : 'new', took_ms: Math.round(performance.now() - ta), error: String(e.message).slice(0, 300) });
    if (mine !== ticket) return;
    if (keep && M) {
      render();
      if (why === 'edit') say('banner', 'Edited, but the route could not be checked: ' + e.message, '#b71c1c');
      else {
        say('banner', 'Home changed but the analysis could not be updated: ' + e.message, '#b71c1c');
        $('homeinfo').textContent = 'Home: UAV arm point (dashed circle), analysis NOT updated: ' + e.message;
      }
    }
    else say('banner', (NEW ? 'The route could not be checked: ' : '') + e.message, '#b71c1c');
  } finally { if (mine === ticket) busy = false; }
  if (mine === ticket && shown && losOn && !withLos) calcLos();   // switched on meanwhile
}
// line of sight progress at the top left of the map ("LOS 62%" and a thin line):
// waiting for Earth Engine = moving line, rays = percent, done = "✓ 23 s" for LOS_PILL_DONE_MS,
// failed = red until the next calculation. Hidden when nothing is being calculated.
const LOS_PILL_DONE_MS = 5000;
const losPill = { el: null, txt: null, bar: null, state: 'idle', t0: 0, ticket: 0, hideAt: 0 };
const LosPill = L.Control.extend({
  options: { position: 'topleft' },
  onAdd() {
    const box = L.DomUtil.create('div', 'lospill idle');
    box.innerHTML = '<div><span class="ll">LOS</span> <span class="lv"></span></div><div class="lt"><div class="lb"></div></div>';
    box.title = 'Line of sight calculation';
    L.DomEvent.disableClickPropagation(box);
    losPill.el = box; losPill.txt = box.querySelector('.lv'); losPill.bar = box.querySelector('.lb');
    return box;
  },
});
new LosPill().addTo(map);
function losPillSet(state, info = {}) {
  const P = losPill;
  P.state = state;
  if (!P.el) return;
  ['idle', 'wait', 'run', 'done', 'fail'].forEach(c => P.el.classList.toggle(c, c === state));
  P.bar.classList.toggle('ind', state === 'wait');
  if (state === 'wait') { P.txt.textContent = 'EE…'; P.bar.style.width = ''; }
  if (state === 'run') { const pc = info.total ? Math.floor(100 * info.done / info.total) : 0; P.txt.textContent = pc + '%'; P.bar.style.width = pc + '%'; P.el.title = 'Line of sight: ' + losProgressText(info); return; }
  if (state === 'done') { P.txt.textContent = `✓ ${Math.round((performance.now() - P.t0) / 1000)} s`; P.bar.style.width = '100%'; P.hideAt = performance.now() + LOS_PILL_DONE_MS; }
  if (state === 'fail') { P.txt.textContent = 'failed'; P.bar.style.width = '0'; P.el.title = 'Line of sight failed: ' + (info.msg || ''); }
  else P.el.title = 'Line of sight calculation';
}
// "rays 412 / 845 · 11 s · about 13 s left": from the speed so far, or the estimate before the check
function losProgressText(p) {
  const what = p.stage === 'Earth Engine' ? `waiting for Earth Engine (part ${p.done + 1} / ${p.total})`
    : p.stage === 'rays' ? `rays (${p.total})` : p.stage === 'profiles' ? `profiles ${p.done} / ${p.total}`
    : p.stage === 'choosing rays' ? 'choosing rays' : p.stage === 'downloaded area' ? 'downloaded area' : 'starting';
  const est = losEst && !losEst.error ? losEst.seconds : null;
  let left = null;
  if (p.stage === 'profiles' && p.done > 0) left = p.stage_seconds * (p.total - p.done) / p.done;
  if (est != null) left = left == null ? Math.max(0, est - p.seconds) : Math.min(left + 0.2 * Math.max(0, est - p.seconds), Math.max(left, 0));
  let txt = `${what} · ${Math.round(p.seconds)} s`;
  if (est != null && p.seconds > 2 * est + 5) txt += ` · taking longer than the estimate (about ${Math.round(est)} s)`;
  else if (left != null) txt += ` · about ${Math.max(1, Math.round(left))} s left`;
  return txt;
}
function losPillStart(t) { losPill.t0 = performance.now(); losPill.ticket = t; losPillSet('wait'); }
function losPillEnd(t, err) { if (t === losPill.ticket) losPillSet(err ? 'fail' : 'done', { msg: err }); }
setInterval(() => { if (losPill.state === 'done' && performance.now() > losPill.hideAt) losPillSet('idle'); }, 500);
// while the line of sight is calculated on the server, show how far it got
let pollingLos = false;
setInterval(async () => {
  if (pollingLos || !['wait', 'run'].includes(losPill.state)) return;
  pollingLos = true;
  const started = losPill.t0;
  try {
    const p = await request('/api/los_progress?page=' + encodeURIComponent(TRACE.page));
    if (started !== losPill.t0 || !['wait', 'run'].includes(losPill.state) || !p.stage) return;
    if (['rays', 'profiles', 'Earth Engine'].includes(p.stage) && p.total) losPillSet('run', p);
    else losPillSet('wait');
    if (M && !LOS) {
      losMsg = 'Line of sight: ' + losProgressText(p);
      if ($('losline')) $('losline').textContent = losMsg;
    }
  } catch (e) { /* app stopped */ } finally { pollingLos = false; }
}, 1000);
$('sethome').onclick = () => {
  picking = !picking;
  $('sethome').textContent = picking ? 'Click the map…' : 'Set home on map';
  $('map').classList.toggle('picking', picking);
};
let pickedAt = -1e9;
map.on('click', e => {
  if (!picking) return;
  pickedAt = performance.now();   // this click sets home: no building popup for it
  setHomeAt(e.latlng);
});
async function setHomeAt(ll) {
  picking = false; $('sethome').textContent = 'Set home on map'; $('map').classList.remove('picking');
  const choice = homeOverride = mapHome = { lat: ll.lat, lon: ll.lng, src: 'set on map', alt: null };
  showLoneHome();
  // ground station on that spot: roof height above sea level if it is a city building
  try {
    const r = await cityAt(ll);
    choice.alt = r.asl ?? r.ground ?? null;
  } catch (err) { /* no city data here: the ground at home is used */ }
  if (choice !== homeOverride) return;
  if (homeOverride.alt != null) { $('home').value = homeOverride.alt.toFixed(1); if (M) render(); }
  newHome();
}
function newHome() {
  if (M) return analyze(true);
  homeInfo();
  if (NEW) { drawDraft(); if (EDIT && !tooShort()) analyze(true, 'edit'); }
  else if (homeOverride && $('text').value.trim()) analyze(false);   // opened, but it could not be checked without a home
}
$('resethome').onclick = () => { homeOverride = mapHome = null; newHome(); };
// INAV sets home where the UAV arms: follow it when the radio feed reports one
// re-analyze (line of sight from the new home) only when a NEW home arrives,
// i.e. when the flight controller sets one at arming
let lastUavHome = null, pendingHome = null;
function followUavHome() {
  const h = uavHome();
  if (h && (!lastUavHome || map.distance([h.lat, h.lon], [lastUavHome.lat, lastUavHome.lon]) > 1)) {
    lastUavHome = h;
    pendingHome = h;   // a new home: handle it once (now, or when the current analysis ends)
  }
  if (!pendingHome || !M || busy) return;
  const nh = pendingHome; pendingHome = null;
  if (homeOverride && homeOverride === mapHome) {   // your choice wins: say so
    homeInfo();
    $('homeinfo').textContent += ' · the UAV armed elsewhere: Reset to use its arm point';
    return;
  }
  if (map.distance([nh.lat, nh.lon], [M.homePt.lat, M.homePt.lon]) <= 15) return;   // same place: results still valid
  homeOverride = nh;
  // show the new home at once; the analysis from it follows (it may take a while online)
  armMark = armMark || L.circleMarker([0, 0], { radius: 12, color: '#fff', weight: 2.5, dashArray: '4 3', fill: false });
  armMark.setLatLng([nh.lat, nh.lon]).bindTooltip('UAV arm point: new home', { direction: 'top' }).addTo(map);
  $('homeinfo').textContent = 'Home: UAV arm point (updating the analysis…)';
  analyze(true);
}
let armMark = null;   // the new home while the analysis for it runs
// 0.578 took the altitude of WP1 for the home height after WP1 (being home) was moved, deleted or got
// a waypoint before it, and saved it (WP1 may have another altitude since): too good a radio result
function wrongHomeHeight(m) {
  return m.result_version === 6 && m.home_pt?.src === 'WP1' && m.home_alt != null
    && m.wps.some(w => w.alt === m.home_alt);
}
$('saved').onchange = async () => {
  const key = $('saved').value;
  if (!key) return;
  const id = beginDocument();
  try {
    const m = checkFile(await request('/api/mission/' + key));
    m.los = null;
    if (m.has_los && id === documentId) {
      say('banner', 'Opening the saved line of sight…');
      try { m.los = unpackLos(await request('/api/mission_los/' + key)); } catch (e) { trace('saved_los', { error: String(e.message).slice(0, 200) }); }
    }
    if (id !== documentId) return;
    const h = m.home_pt;
    homeOverride = h && !['WP1', 'mission file'].includes(h.src) ? { ...h, alt: m.home_alt ?? null } : null;
    $('file').value = '';
    $('text').value = m.text || '';
    // the altitude mode and home height of the line of sight saved with it (worked out last)
    const at = m.los?.info?.alt;
    if (at) { m.home_alt = at.home_alt ?? null; m.alt_mode = at.alt_mode; }
    $('mode').value = m.alt_mode || 'auto';
    if (m.preset) $('presetSel').value = m.preset === 'CUSTOM' ? 'CUSTOM' : 'AUTO';
    losMsg = 'No saved line of sight. Calculate now works it out.';
    if (wrongHomeHeight(m)) {
      m.home_alt = null; m.los = null;
      losMsg = 'Saved by 0.578 with a waypoint altitude as the home height. Calculate now works the line of sight out again.';
    }
    LOS = matchingLos(m.los, m);
    viewDraft = false;
    show(m);
    if (mapHome && !sameHome(mapHome, M.homePt)) $('homeinfo').textContent += ' · of this saved check, not the one you set on the map';
    losButton(); updateEstimate();
  } catch (e) {
    if (id === documentId) { mapEmpty = !$('text').value.trim(); say('banner', 'Cannot load saved mission. ' + e.message, '#b71c1c'); }
  }
};
// Cumulative distance is sorted. Keep the first occurrence on ties, including zero-length legs.
function nearestSample(pts, d) {
  const lowerBound = x => {
    let lo = 0, hi = pts.length;
    while (lo < hi) {
      const mid = (lo + hi) >>> 1;
      if (pts[mid].d < x) lo = mid + 1; else hi = mid;
    }
    return lo;
  };
  const i = lowerBound(d);
  if (!i || (i < pts.length && pts[i].d - d < d - pts[i - 1].d)) return pts[i];
  return pts[lowerBound(pts[i - 1].d)];
}
$('chart').onclick = e => {
  if (!M) return;
  const W = $('chart').clientWidth;
  const d = Math.max(0, Math.min(1, (e.offsetX - GX) / (W - GX - GR))) * M.total;
  selectPoint(nearestSample(M.pts, d));
};
// hover readout: every value at the point under the pointer
function sampleAt(e) {
  const W = $('chart').clientWidth, d = Math.max(0, Math.min(1, (e.offsetX - GX) / (W - GX - GR))) * M.total;
  return nearestSample(M.pts, d);
}
// hover tip: a header and label / value rows (compact; heights in m ASL like the graph)
function tipLines(p) {
  const r = v => (v === null || v === undefined ? '?' : Math.round(v));
  const rows = [];
  rows.push(['Flight', `${r(p.plan)} m`]);
  // building: roof height from the city database (Tejido Urbano) at this point of the route
  let bld = '—';
  if (p.ob !== undefined) bld = p.cov && p.city_h !== null && p.city_h !== undefined && p.ground !== null ? `${r(p.ground + p.city_h)} m` : 'none';
  else if (p.lineTop !== null && p.lineTop !== undefined) bld = `${r(p.lineTop)} m`;   // older saves / no city data
  rows.push(['Building', bld]);
  const clr = p.clr;
  rows.push(['Clearance', clr === null ? 'no data' : (clr >= 0 ? '+' : '') + Math.round(clr) + ' m', clrCol(clr)]);
  if (p.link !== null && p.link !== undefined) {
    const from = p.radio?.lostBelow, ok = from === undefined ? '' : from === null ? ` · ok >${LINK_FLOOR_MAX} m` : ` · ok ≥${Math.round(from)} m`;
    rows.push(['Radio', `${linkPct(p.link)}%${p.lst ? ' ' + LINK_TXT[p.lst] : ''}${ok}`]);
  } else rows.push(['Radio', LOS ? 'unknown (missing terrain)' : (losMsg || 'not calculated yet').replace(/^Line of sight: /, '')]);
  const home = M.homePt, km = map.distance([home.lat, home.lon], [p.lat, p.lon]) / 1000;
  rows.push(['Home', `${km.toFixed(2)} km`]);
  if (p.obk !== undefined && peaks[p.obk]) rows.push(['Blocked by', `${p.obk + 1} (−${Math.round(p.tower.db)} dB)`, TH().peak]);
  if (onRoute && Math.abs(onRoute.d - p.d) < 60) rows.push(['UAV now', `${Math.round(onRoute.asl)} m`, TH().uavHere]);
  if (p.suspect) rows.push(['Check', `${Math.round(p.suspect)} m structure?`, TH().caution]);
  return { head: `${(p.d / 1000).toFixed(2)} km · WP${wpNumber(p.leg)}→${wpNumber(p.leg + 1)}`, rows };
}
let hoverEv = null, hoverFrame = 0;
$('chart').onpointermove = e => {   // handled at most once per screen refresh
  hoverEv = e;
  if (!hoverFrame) hoverFrame = requestAnimationFrame(() => { hoverFrame = 0; hoverAt(hoverEv); });
};
function hoverAt(e) {
  if (!M || M.pts[0].plan === undefined) return;
  const p = sampleAt(e);
  if (p !== hover) {
    hover = p;
    // a light marker (not drawn in the map's canvas, so the route is not redrawn on every move)
    hoverMark = hoverMark || L.marker([0, 0], { interactive: false, keyboard: false, zIndexOffset: 900,
      icon: L.divIcon({ className: 'hovermark', iconSize: [18, 18], iconAnchor: [9, 9] }) });
    hoverMark.setLatLng([p.lat, p.lon]).addTo(map);
    const t = tipLines(p), head = document.createElement('div'), grid = document.createElement('div');
    head.className = 'th'; head.textContent = t.head; grid.className = 'tg';
    t.rows.forEach(([label, value, col]) => {
      const a = document.createElement('span'), b = document.createElement('b');
      a.textContent = label; b.textContent = value; if (col) b.style.color = col;
      grid.append(a, b);
    });
    $('tip').replaceChildren(head, grid);
    draw();
  }
  const tip = $('tip'); tip.style.display = 'block';
  const w = tip.offsetWidth, h = tip.offsetHeight;
  tip.style.left = Math.min(e.clientX + 14, innerWidth - w - 6) + 'px';
  tip.style.top = Math.max(6, e.clientY - h - 12) + 'px';
}
$('chart').onpointerleave = () => {
  if (hoverFrame) { cancelAnimationFrame(hoverFrame); hoverFrame = 0; }
  hover = null; $('tip').style.display = 'none';
  if (hoverMark) hoverMark.remove();
  draw();
};

// hover over the map: height of the building under the pointer, the one whose colour is there.
// near: one pixel of the map, so thin structures can be read (they are drawn a pixel wide)
const pixelM = ll => (156543.034 * Math.cos(ll.lat * Math.PI / 180) / 2 ** map.getZoom()).toFixed(3);
function cityAt(ll) {
  return request(`/api/city_at?lat=${ll.lat}&lon=${ll.lng}&near=${pixelM(ll)}`);
}
// hoverSeq changes when the label goes away (answers on their way are dropped). place: where the
// pointer is now, {latlng, ev, src}; tipRoof: the height in the label and tipPlace: where it was asked
let hoverSeq = 0, hoverTimer = null, place = null, asking = false, askedAt = -1e9, tipRoof = '', tipPlace = null;
const ROOF_WAIT_MS = 250;   // an older height is not carried along with the mouse: "…" until the new one is in
const ROOF_EVERY_MS = 40;
function mapTip(text, ev) {
  const t = $('maptip');
  if (!text) { t.style.display = 'none'; return; }
  t.textContent = text; t.style.display = 'block';
  t.style.left = Math.min(ev.clientX + 14, innerWidth - t.offsetWidth - 6) + 'px';
  t.style.top = (ev.clientY + 16) + 'px';
}
// coordinates as INAV Configurator's mission planner shows them: decimal degrees, 7 decimals
function fmtLL(ll) { return `${ll.lat.toFixed(7)}, ${ll.lng.toFixed(7)}`; }
function coordsOn() { return $('coords').checked; }
function cityHere() { return hasCity && map.hasLayer(cityLayer) && map.getZoom() >= 15; }
// a downloaded area holds this point: its Open Buildings heights are on this computer
function inArea(ll) {
  return areaList.some(a => { const [w, so, e, n] = a.bbox; return ll.lng >= w && ll.lng <= e && ll.lat >= so && ll.lat <= n; });
}
// which building data the map shows at this point: the readout follows the map
// (city data inside its squares, Open Buildings outside them; both when the map shows both).
// Inside a downloaded area Open Buildings is read from this computer, also offline, when the map
// has no Open Buildings layer (no Earth Engine at start: its pictures come from Earth Engine).
function roofSources(ll) {
  const obWanted = buildingOrder[0] === 'all' || buildingOrder.includes('openbuildings');
  const obLayer = buildingLayers.openbuildings && map.hasLayer(buildingLayers.openbuildings);
  const ob = (inArea(ll) && outlinesShown())
    || (map.getZoom() >= 15 && !!(obLayer || (inArea(ll) && obWanted && !buildingLayers.openbuildings)));
  if (!cityHere()) return { city: false, ob };
  const inCity = !cityCells || cityCells.has(Math.floor(ll.lng / cityCell) + ',' + Math.floor(ll.lat / cityCell));
  const both = buildingOrder[0] === 'all';
  const cityFirst = buildingOrder.indexOf('city') <= buildingOrder.indexOf('openbuildings') || buildingOrder.indexOf('openbuildings') < 0;
  return { city: inCity || both, ob: ob && (both || !inCity || !cityFirst) };
}
// Open Buildings roof (Earth Engine, kept by the app): asked only once the pointer pauses. Where the map
// draws building outlines (a downloaded area) it is the roof of the outline under the pointer.
const obCache = new Map();
async function obText(ll) {
  const key = ll.lat.toFixed(5) + ',' + ll.lng.toFixed(5), shapes = inArea(ll) && outlinesShown();
  let r = shapes ? null : obCache.get(key);
  if (!r) {
    const under = shapes && underCity(masksFor('outlines', Math.round(map.getZoom())));   // as the map draws them
    r = await request(`/api/ob_at?lat=${ll.lat}&lon=${ll.lng}` + (shapes ? `&outlines=${pixelM(ll)}` : '') + (under ? '&city=1' : ''));
    if (obCache.size > 2000) obCache.delete(obCache.keys().next().value);
    if (!shapes) obCache.set(key, r);
  }
  if (r.src === null) return '';   // made-up heights (testing): nothing to show
  if (r.roof !== undefined)
    return `roof ${r.roof.toFixed(1)} m ASL` + (r.ground !== null ? `, ${Math.max(0, r.roof - r.ground).toFixed(0)} m above ground` : '')
      + ' (Open Buildings)';
  if (r.src === 'area')   // the highest point of each 4 m square: the roof, or the surface where there is no building
    return `top ${r.asl.toFixed(1)} m ASL` + (r.ground !== null ? `, ${Math.max(0, r.asl - r.ground).toFixed(0)} m above ground` : '')
      + ' (Open Buildings, downloaded area)';
  if (r.asl === null) return 'Open Buildings: no building';
  return `roof ${r.asl.toFixed(1)} m ASL (Open Buildings` + (r.ground !== null ? `, ${Math.max(0, r.asl - r.ground).toFixed(0)} m tall)` : ')');
}
async function roofTexts(ll, sources, click) {
  const parts = [];
  if (sources.city) {
    try {
      const r = await cityAt(ll);
      if (!click || r.h !== null) parts.push(buildingText(r) + (sources.ob ? ' (city data)' : ''));
    } catch (err) { /* no city answer */ }
  }
  if (sources.ob) {
    try { const t = await obText(ll); if (t) parts.push(t); } catch (err) { parts.push('Open Buildings: ' + err.message); }
  }
  return parts;
}
function showTip(roof = tipRoof) {
  tipRoof = roof;
  mapTip([roof, coordsOn() ? fmtLL(place.latlng) : ''].filter(Boolean).join('  ·  ') || null, place.ev);
}
const onThisComputer = p => (p.src.city || p.src.ob) && (!p.src.ob || inArea(p.latlng));
const sameSpot = (a, b) => !!a && !!b && a.lat.toFixed(5) === b.lat.toFixed(5) && a.lng.toFixed(5) === b.lng.toFixed(5);
// City data and downloaded areas are on this computer: asked while the mouse moves, one question at a
// time and at most one every ROOF_EVERY_MS, the last one always for the place where it stopped.
async function askRoof() {
  clearTimeout(hoverTimer);
  const at = place, seq = hoverSeq, local = onThisComputer(at);
  if (local) {
    if (asking) return;   // the answer on its way asks again for the new place
    const wait = askedAt + ROOF_EVERY_MS - performance.now();
    if (wait > 0) { hoverTimer = setTimeout(askRoof, wait); return; }
    asking = true; askedAt = performance.now();
  }
  const slow = local && setTimeout(() => { if (seq === hoverSeq) showTip('…'); }, ROOF_WAIT_MS);
  let parts = [];
  try { parts = await roofTexts(at.latlng, at.src, false); }
  finally { if (local) { clearTimeout(slow); asking = false; } }
  if (!place) return;
  if (seq === hoverSeq && (local ? onThisComputer(place) : sameSpot(at.latlng, place.latlng))) {
    tipPlace = at.latlng;
    showTip(parts.join('  ·  '));
  }
  if (local && place !== at && onThisComputer(place)) askRoof();
}
map.on('mousemove', e => {
  if (!$('mapmenu').hidden) return;   // the menu is open there
  const src = roofSources(e.latlng);
  clearTimeout(hoverTimer);
  place = { latlng: e.latlng, ev: e.originalEvent, src };
  if (!src.city && !src.ob) { hoverSeq++; tipPlace = null; return showTip(''); }
  if (onThisComputer(place)) {
    if (!place.ev.buttons) { showTip(); askRoof(); return; }
    showTip('');   // the map or a waypoint is being dragged: once it pauses
    hoverTimer = setTimeout(askRoof, 120);
    return;
  }
  // Earth Engine: asked once the pointer pauses (a spot of 1 m is asked once: obCache)
  if (sameSpot(tipPlace, e.latlng)) return showTip();
  hoverSeq++; tipPlace = null;
  showTip(src.city ? '…' : 'Open Buildings: …');
  hoverTimer = setTimeout(askRoof, 300);
});
// click: roof height (city data) and, with the option on, the coordinates (copied).
// The popups stay open (several at once, also while waypoints are moved or edited) until you
// close them with their ✕. A double click (adds a waypoint) makes no popup.
let lastMapClick = 0;
map.on('click', async e => {
  if (picking || performance.now() - pickedAt < 500 || wpDragging || performance.now() - lastDragEvent < 500) return;   // not the end of a waypoint drag
  const t0 = lastMapClick = performance.now();
  const src = roofSources(e.latlng);
  if (hasCity && map.hasLayer(cityLayer)) src.city = src.city || map.getZoom() < 15;   // as before: any zoom
  const parts = await roofTexts(e.latlng, src, true);
  if (coordsOn()) {
    const ll = fmtLL(e.latlng);
    let copied = false;
    try { await navigator.clipboard.writeText(ll); copied = true; } catch (err) { /* clipboard not allowed */ }
    parts.push(ll + (copied ? ' (copied)' : ''));
  }
  await new Promise(r => setTimeout(r, Math.max(0, 300 - (performance.now() - t0))));
  if (lastMapClick !== t0) return;   // a second click came: double click, not a roof measurement
  if (parts.length) L.popup({ className: 'roofpop', autoClose: false, closeOnClick: false, closeOnEscapeKey: false, autoPan: false })
    .setLatLng(e.latlng).setContent(parts.map(t => t.replace(/&/g, '&amp;').replace(/</g, '&lt;')).join('<br>')).addTo(map);
});
function stopMapTip() { clearTimeout(hoverTimer); hoverSeq++; place = tipPlace = null; tipRoof = ''; mapTip(null); }
map.on('zoomstart movestart', stopMapTip);
$('map').addEventListener('mouseleave', stopMapTip);   // not Leaflet's mouseout: that fires between tiles

// hide / show the left panel, leaving only map and graph
function setPanel(open) {
  document.body.classList.toggle('collapsed', !open);
  try { localStorage.setItem('uavmap-panel', open ? 'open' : 'closed'); } catch (e) { /* ignore */ }
  map.invalidateSize(); draw();
}
$('hide').onclick = () => setPanel(false);
$('show').onclick = () => setPanel(true);
try { if (localStorage.getItem('uavmap-panel') === 'closed') setPanel(false); } catch (e) { /* ignore */ }
// its sections stay folded or open as you leave them; a folded one says the main thing in its title
const SECTIONS = [...document.querySelectorAll('aside details')];
try {
  const was = JSON.parse(localStorage.getItem('uavmap-sections') || '{}');
  for (const d of SECTIONS) if (typeof was[d.id] === 'boolean') d.open = was[d.id];
} catch (e) { /* no storage */ }
for (const d of SECTIONS) d.addEventListener('toggle', () => {
  try { localStorage.setItem('uavmap-sections', JSON.stringify(Object.fromEntries(SECTIONS.map(x => [x.id, x.open])))); } catch (e) { /* no storage */ }
});
for (const [from, to, text] of [['homeinfo', 'hint-home', t => t.replace(/^Home: /, '')], ['telstat', 'hint-tel', t => t.split('\n')[0]], ['bldinfo', 'hint-bld', t => t]]) {
  const copy = () => { $(to).textContent = text($(from).textContent); };
  new MutationObserver(copy).observe($(from), { childList: true, characterData: true, subtree: true });
  copy();
}
function checkHint() { $('hint-check').textContent = `margin ${parseFloat($('clr').value) || 0} m · ${RADIOS[$('radio').selectedIndex]?.name || ''}`; }

RADIOS.forEach(r => $('radio').add(new Option(r.name)));
$('radio').onchange = () => { checkHint(); render(); };
$('clr').addEventListener('input', checkHint);
checkHint();
$('src').onchange = render;
try { $('coords').checked = localStorage.getItem('uavmap-coords') === 'on'; } catch (e) { /* ignore */ }
$('coords').onchange = () => { try { localStorage.setItem('uavmap-coords', coordsOn() ? 'on' : 'off'); } catch (e) { /* ignore */ } };
try { $('compare').checked = localStorage.getItem('uavmap-compare') === 'on'; } catch (e) { /* ignore */ }
$('compare').onchange = () => {
  graphVer++;
  try { localStorage.setItem('uavmap-compare', $('compare').checked ? 'on' : 'off'); } catch (e) { /* ignore */ }
  draw();
};
// a new preset means a new analysis (saved missions keep the preset they were made with)
$('presetSel').onchange = () => {
  try { localStorage.setItem('uavmap-preset', $('presetSel').value); } catch (err) { /* ignore */ }
  updateEstimate(); if ($('text').value.trim()) switchSegment(missionNo); };
$('losOn').onchange = async () => {
  losOn = $('losOn').checked;
  try { await request('/api/los_switch', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ on: losOn }) }); }
  catch (e) { say('banner', 'Line of sight setting not saved: ' + e.message, '#b71c1c'); }
  if (losOn && M && !LOS) calcLos();
  else if (!losOn && M && !LOS) { losMsg = 'Line of sight: off (route check only). Calculate now works it out for this mission.'; losButton(); render(); }
  updateEstimate();
};
$('losNow').onclick = () => calcLos();
// seconds between the last waypoint edit and the re-check: config.ini [waypoints] recheck_delay_s
$('recheck').onchange = async () => {
  const v = parseFloat($('recheck').value);
  if (!isFinite(v) || v < 0 || v > 600) { $('recheck').value = recheckDelayMs / 1000; return; }
  recheckDelayMs = 1000 * v;
  try { await postJson('/api/recheck_delay', { seconds: v }); }
  catch (e) { say('banner', 'Re-check delay not saved: ' + e.message, '#b71c1c'); }
};
// the line under the menu: route length, rays, time on this computer, warnings
function updateEstimate() {
  clearTimeout(losEstTimer);
  losEstTimer = setTimeout(async () => {
    const text = $('text').value.trim(), mine = ++losEstTicket, box = $('losest');
    const info = presetInfo[$('presetSel').value];
    if (!text || tooShort()) { box.textContent = info ? info.label : ''; losEst = null; return; }
    let e;
    try { e = await post('/api/los_estimate', text, $('presetSel').value, homeOverride || M?.homePt, altBody(homeOverride || M?.homePt)); }
    catch (err) { if (mine === losEstTicket) { box.textContent = ''; losEst = { error: err.message }; } return; }
    if (mine !== losEstTicket) return;
    losEst = e;
    const esc = t => String(t).replace(/[<>&]/g, c => ({ '<': '&lt;', '>': '&gt;', '&': '&amp;' })[c]);
    const parts = [`Route ${e.route_km} km, farthest point ${e.far_km} km from home.`];
    if (e.grid_limited) parts.push('Using uniform rays to limit memory for widely separated locations.');
    const name = e.preset === 'AUTO' ? 'Automatic' : e.preset.charAt(0) + e.preset.slice(1).toLowerCase();
    parts.push(e.adaptive ? `${name}: ${e.rays} rays (adaptive; ${e.uniform} at ${e.ray_step_m || 2} m), ${e.bin_m} m steps.`
      : `${name}: ${e.rays} rays every ${e.step_m} m, ${e.bin_m} m steps.`);
    const time = e.seconds == null ? 'Time: known after the first check on this computer.'
      : `About ${e.seconds < 1 ? '1' : Math.round(e.seconds)} s on this computer`
        + (e.ee_rays ? ` plus Earth Engine (${e.ee_rays} rays outside the city` + (e.area_rays ? `; ${e.area_rays} more in downloaded areas` : '') + ').'
           : e.area_rays ? ` (${e.area_rays} rays in downloaded areas, no Earth Engine).` : '.');
    let html = parts.map(esc).join(' ') + ' ';
    const cls = e.seconds == null ? '' : e.seconds > 600 ? 'bad' : e.seconds > 30 ? 'warn' : '';
    html += cls ? `<span class="${cls}">${esc(time)}</span>` : esc(time);
    if (!e.los_on) html += ' <span class="warn">Line of sight is off: route check only.</span>';
    if (e.over_length) {
      const keep = presetInfo.AUTO && presetInfo.AUTO.values.full_km >= e.route_km;
      html += ` <span class="warn">Longer than ${e.full_km} km: rays every ${e.step_m} m.` + (keep ? ' Automatic keeps 2 m.' : '') + '</span>';
    } else if (e.below_5m) html += ` <span class="warn">Below 5 m (Custom settings).</span>`;
    else if (e.widened) html += ` <span class="warn">Very long check: rays every ${e.step_m} m (not 2 m) to stay within the work limit.</span>`;
    if (e.over_limit) html += ' <span class="bad">Too much work for one check: use larger steps in config.ini [custom_preset], or Automatic.</span>';
    (e.warnings || []).forEach(w => { html += ` <span class="warn">config.ini: ${esc(w)}</span>`; });
    box.innerHTML = html;
  }, 400);
}
// legend for the building colours
function buildLegend() {
  const P = PALETTE, title = $('legend').firstChild;
  $('legend').replaceChildren(title);
  for (let i = 6; i >= 0; i--) {
    const x = i / 6 * (P.length - 1), k = Math.min(Math.floor(x), P.length - 2);
    const rgb = [0, 2, 4].map(n => Math.round(parseInt(P[k].substr(n, 2), 16) * (1 - (x - k)) + parseInt(P[k + 1].substr(n, 2), 16) * (x - k)));
    const row = document.createElement('div'), sw = document.createElement('i');
    sw.style.background = `rgb(${rgb})`;
    row.append(sw, String(Math.round(ASL_MAX * i / 6)));
    $('legend').append(row);
  }
}
function setDark() {
  $('map').style.background = dark ? '#000' : '#2a2a2a';
  buildLegend();
}
request('/api/info').then(i => {
  presetInfo = i.preset_info || {};
  $('ver').textContent = i.version || '';
  $('presetSel').replaceChildren(...i.presets.map(n => new Option(((presetInfo[n] || {}).label || n).split(':')[0], n)));   // the rest of it: the line below
  // the precision chosen in the page stays for the next start (one launcher, run.sh, opens Automatic)
  let keep = null;
  try { keep = localStorage.getItem('uavmap-preset'); } catch (err) { /* ignore */ }
  $('presetSel').value = keep && i.presets.includes(keep) ? keep : i.preset;
  $('presetSel').title = 'Automatic: a ray every 2 m on the whole route, whatever its length (fewer where nothing can '
    + 'get in the way: adaptive rays), and 5 m steps along each ray. Only a check too big for the work limit gets rays '
    + 'further apart, and the line below says so. Custom uses config.ini [custom_preset]. The time depends on this '
    + 'computer and on how many buildings are near the route: see the estimate below.';
  losOn = i.los_on !== false; $('losOn').checked = losOn;
  updateEstimate();
  if (i.ee_problem) {   // Earth Engine can't be used: new missions won't be analyzed (manuals/EARTH_ENGINE.md)
    $('eewarn').textContent = 'New missions can\'t be analyzed. ' + i.ee_problem;
    $('eewarn').style.display = 'block';
  }
});
let hasCity = false, groundGrid = false;
// roof height above sea level (city height + local ground), building height in brackets
function buildingText(r) {
  if (r.h === null) return 'no building';
  if (r.asl === null) return `building ${r.h.toFixed(1)} m tall (no ground data: sea level unknown)`;
  return `roof ${r.asl.toFixed(1)} m ASL`;
}
// ---- building layers on the map: one data per place (config.ini [map] building_layers) ----
// Each tile is drawn on a canvas, then the squares where a higher-priority layer that is
// switched on has data are cut out, so overlapping data is never drawn twice.
let buildingOrder = ['city', 'openbuildings'];   // config.ini [map] building_layers ('all' = no cutting)
let cityCells = null, cityCell = 0, cityBox = null;   // squares fully inside the city data (/api/city_cover)
let cityAll = null;   // those and the ones at its edge: outside them there is nothing of the city to draw
let cityKey = '';   // the city data and its drawing (/api/info tiles)
const buildingLayers = {};   // name -> map layer, once it exists
function coverOf(name) {     // where a layer has data: 'all', or a Set of "cx,cy" squares
  return name === 'openbuildings' ? 'all' : name === 'city' ? cityCells : null;
}
// 'outlines' (the sharp shapes of downloaded areas) is part of Open Buildings: same place in the order
const placeInOrder = name => buildingOrder.indexOf(name === 'outlines' ? 'openbuildings' : name);
function masksFor(name, z) {   // data of the switched-on layers that win over this one, drawn at zoom z
  if (buildingOrder[0] === 'all') return [];
  const i = placeInOrder(name);
  const above = i < 0 ? buildingOrder : buildingOrder.slice(0, i);   // not listed: below all the listed ones
  return above.filter(n => buildingLayers[n] && map.hasLayer(buildingLayers[n])
                           && z >= (buildingLayers[n].options.minZoom || 0))   // not where that layer has no squares
    .map(coverOf).filter(Boolean);
}
// The building outlines (downloaded areas) under the city data: the app leaves out those it stands for, also
// at the edge of its squares, where whole squares cannot be cut out (outlines.under_city()).
function underCity(masks) { return !!cityCells && masks.includes(cityCells); }
function everyCell(coords, size, ok) {   // is ok("cx,cy") true for all coverage squares a tile touches?
  const z = coords.z, ox = coords.x * size.x, oy = coords.y * size.y;
  const nw = map.unproject([ox, oy], z), se = map.unproject([ox + size.x, oy + size.y], z);
  const x0 = Math.floor(nw.lng / cityCell), x1 = Math.floor(se.lng / cityCell);
  const y0 = Math.floor(se.lat / cityCell), y1 = Math.floor(nw.lat / cityCell);
  if ((x1 - x0 + 1) * (y1 - y0 + 1) > 4096) return false;   // zoomed far out: just draw it
  for (let cx = x0; cx <= x1; cx++) {
    for (let cy = y0; cy <= y1; cy++) if (!ok(cx + ',' + cy)) return false;
  }
  return true;
}
function hiddenTile(coords, size, masks) {   // true: every part of the tile is cut out, so don't load it
  if (!masks.length) return false;
  if (masks.includes('all')) return true;
  return !!cityBox && everyCell(coords, size, c => masks.some(cells => cells.has(c)));
}
function noCity(coords, size) {   // true: the city data has nothing there (most squares of an area outside the city)
  return !!cityAll && everyCell(coords, size, c => !cityAll.has(c));
}
function cutsOf(coords, size, masks) {   // the parts of a tile that are cut out: [x, y, width, height] in its pixels
  if (!masks.length) return [];
  if (masks.includes('all')) return [[0, 0, size.x, size.y]];
  if (!cityBox) return [];
  const z = coords.z, ox = coords.x * size.x, oy = coords.y * size.y, cuts = [];
  const nw = map.unproject([ox, oy], z), se = map.unproject([ox + size.x, oy + size.y], z);
  const x0 = Math.max(cityBox[0], Math.floor(nw.lng / cityCell)), x1 = Math.min(cityBox[2], Math.floor(se.lng / cityCell));
  const y0 = Math.max(cityBox[1], Math.floor(se.lat / cityCell)), y1 = Math.min(cityBox[3], Math.floor(nw.lat / cityCell));
  for (const cells of masks) {
    for (let cx = x0; cx <= x1; cx++) {
      for (let cy = y0; cy <= y1; cy++) {
        if (!cells.has(cx + ',' + cy)) continue;
        const a = map.project([(cy + 1) * cityCell, cx * cityCell], z), b = map.project([cy * cityCell, (cx + 1) * cityCell], z);
        const px = Math.floor(a.x - ox), py = Math.floor(a.y - oy);   // whole pixels: no hairline gaps
        cuts.push([px, py, Math.ceil(b.x - ox) - px, Math.ceil(b.y - oy) - py]);
      }
    }
  }
  return cuts;
}
// Tiles from this app are drawn on request, which can take seconds on a slow notebook, and a
// browser opens at most 6 connections to the app: the live feed holds one. So at most
// APP_TILES_AT_ONCE city tiles are asked for at a time (the rest wait here, nearest first, as
// Leaflet asks), leaving connections free for the rest of the page. A tile that leaves the
// screen before it arrives is dropped or cancelled, so the app does not draw it for nothing.
// 0.603: nearest first over all layers together (job.rank): the outlines waited behind every square of the city.
const APP_TILES_AT_ONCE = 3, TILES_AHEAD = 256;   // px around the map that are drawn too, after all that is seen
const appTiles = { running: 0, queue: [] };
function appTileNext() {
  while (appTiles.running < APP_TILES_AT_ONCE && appTiles.queue.length) {
    let k = 0;
    appTiles.queue = appTiles.queue.filter(j => !j.cancelled);
    appTiles.queue.forEach((j, i) => { if (j.rank < appTiles.queue[k].rank) k = i; });
    const [job] = appTiles.queue.splice(k, 1);
    if (!job) return;
    appTiles.running++;
    (job.img ? loadImage(job) : loadBitmap(job))
      .then(img => { if (!job.cancelled) job.ok(img); }, e => { if (!job.cancelled) job.fail(e); })
      .finally(() => { appTiles.running--; appTileNext(); });
  }
}
function loadImage(job) {   // job.img shows the square itself; job.stop(): it left the screen, the browser stops loading it
  return new Promise((ok, fail) => {
    job.stop = () => { job.img.onload = job.img.onerror = null; job.img.src = L.Util.emptyImageUrl; fail(new Error('cancelled')); };
    job.img.onload = () => ok(job.img);
    job.img.onerror = () => fail(new Error('tile not available'));
    job.img.src = job.url;
  });
}
function loadBitmap(job) {   // a picture to draw on a canvas
  const ctl = new AbortController();
  job.stop = () => ctl.abort();
  return fetch(job.url, { signal: ctl.signal })
    .then(r => { if (!r.ok) throw new Error('tile not available'); return r.blob(); })
    .then(b => window.createImageBitmap ? createImageBitmap(b) : blobImage(b));
}
function blobImage(b) {   // older browsers without createImageBitmap
  return new Promise((ok, fail) => {
    const img = new Image(), u = URL.createObjectURL(b);
    img.onload = () => { URL.revokeObjectURL(u); ok(img); };
    img.onerror = () => { URL.revokeObjectURL(u); fail(new Error('tile not available')); };
    img.src = u;
  });
}
const BuildingTiles = L.GridLayer.extend({
  initialize(url, name, options) { this._url = url; this._name = name; L.GridLayer.prototype.initialize.call(this, { className: 'bldsq', ...options }); },
  onAdd(map) {
    L.GridLayer.prototype.onAdd.call(this, map);
    this.on('tileunload', this._cancelTile, this);
  },
  onRemove(map) {
    this.off('tileunload', this._cancelTile, this);
    for (const t of Object.values(this._tiles || {})) this._cancelTile(t);
    L.GridLayer.prototype.onRemove.call(this, map);
  },
  // Leaflet's own redraw() asks for squares of the zoom as it is: 15.5, which do not exist (the map went
  // black at every half step), and also below minZoom. _setView() rounds it and keeps to minZoom.
  redraw() {
    if (!this._map) return this;
    this._removeAllTiles();
    this._tileZoom = undefined;
    this._setView(this._map.getCenter(), this._map.getZoom());
    return this;
  },
  setUrl(url) {
    if (url === this._url) return;
    this._url = url;
    if (this._map) this.redraw();
  },
  // Zooming on: the squares of the zoom before that are not here yet are let go. Leaflet does this for its own
  // picture layers only; here they stayed in front in the queue, and the sharp ones came after all of them (0.603).
  _abortLoading() {
    for (const [key, t] of Object.entries(this._tiles)) {
      if (t.coords.z === this._tileZoom || t.loaded) continue;
      this._cancelTile(t);
      t.el.remove();
      delete this._tiles[key];
    }
  },
  _update(center) {   // Leaflet asks for the missing squares from here, nearest first
    this._nth = 0;
    L.GridLayer.prototype._update.call(this, center);
  },
  _getTiledPixelBounds(center) {   // also some around the map, so that dragging it does not show black
    const b = this._seen = L.GridLayer.prototype._getTiledPixelBounds.call(this, center);
    return this._url.startsWith('/') ? L.bounds(b.min.subtract([TILES_AHEAD, TILES_AHEAD]), b.max.add([TILES_AHEAD, TILES_AHEAD])) : b;
  },
  _tileReady(coords, err, tile) {   // shown at once: Leaflet lets each square come up in 0.2 s, a picture of the screen at a time
    L.GridLayer.prototype._tileReady.call(this, coords, err, tile);
    const t = this._tiles[this._tileCoordsToKey(coords)];
    if (t && t.loaded) t.loaded -= 200;
  },
  _cancelTile(e) {
    const job = (e.tile || e.el || {})._load;
    if (!job) return;
    job.cancelled = true;
    if (job.stop) job.stop();
  },
  createTile(coords, done) {
    const size = this.getTileSize(), masks = masksFor(this._name, coords.z);
    if (hiddenTile(coords, size, masks) || (this._name === 'city' && noCity(coords, size))) {   // nothing would show
      const none = document.createElement('div');
      setTimeout(() => done(null, none), 0);
      return none;
    }
    // A plain picture, unless something is cut out of it: the browser keeps pictures drawn together, while every canvas
    // is a layer of its own that it puts together again for each screen picture (0.602: dragging the map).
    const cuts = cutsOf(coords, size, masks), cut = cuts.length > 0, tile = document.createElement(cut ? 'canvas' : 'img');
    if (cut) { tile.width = size.x; tile.height = size.y; } else { tile.alt = ''; tile.decoding = 'async'; }
    const show = img => {
      if (cut) {
        const g = tile.getContext('2d');
        g.drawImage(img, 0, 0, size.x, size.y);
        if (img.close) img.close();
        for (const c of cuts) g.clearRect(...c);
      }
      done(null, tile);
    };
    let url = L.Util.template(this._url, { x: coords.x, y: coords.y, z: coords.z });
    if (this._name === 'outlines' && underCity(masks)) url += (url.includes('?') ? '&' : '?') + 'city=' + encodeURIComponent(cityKey);
    const job = tile._load = { cancelled: false, url, img: cut ? null : tile, rank: this._nth = (this._nth || 0) + 1 };
    const s = this._seen;
    if (s && !s.overlaps([[coords.x * size.x, coords.y * size.y], [(coords.x + 1) * size.x, (coords.y + 1) * size.y]])) job.rank += 1e6;   // beside the map
    if (url.startsWith('/')) {   // this app: queued, see APP_TILES_AT_ONCE
      Object.assign(job, { ok: show, fail: e => done(e, tile) });
      appTiles.queue.push(job);
      appTileNext();
    } else {   // another site (Earth Engine): its own connections; drawing its image is allowed,
      job.img ||= new Image();   // the page never reads its pixels
      loadImage(job).then(show, e => { if (!job.cancelled) done(e, tile); });
    }
    return tile;
  },
});
let appliedOrder = '';
function showBuildingLayers() {   // switch layers on or off as building_layers says
  const all = buildingOrder[0] === 'all';
  let covered = false;   // a layer listed after one that covers everywhere would never show
  const on = {};
  for (const name of (all ? Object.keys(buildingLayers) : buildingOrder)) {
    if (!buildingLayers[name]) continue;
    on[name] = all || !covered;
    if (!all && coverOf(name) === 'all') covered = true;
  }
  on.outlines = all || buildingOrder.includes('openbuildings');   // also when Earth Engine is out of reach
  for (const [name, layer] of Object.entries(buildingLayers)) {
    if (on[name] && !map.hasLayer(layer)) layer.addTo(map);
    if (!on[name] && map.hasLayer(layer)) map.removeLayer(layer);
  }
  redrawBuildings();
}
function setBuildingOrder(order) {   // from config.ini, via /api/telemetry; acts only when it changes
  if (!Array.isArray(order) || !order.length) return;
  const key = order.join(',');
  if (key === appliedOrder) return;
  appliedOrder = key; buildingOrder = order;
  showBuildingLayers();
}
// several changes come together at start (layers, coverage, config.ini order): each layer is
// redrawn once after them, not once per change (every redraw asks for all its tiles again)
const redrawPending = new Set();
let redrawTimer = null;
function redrawBuildings(changed) {   // changed: the layer switched on or off; only the ones below it change
  const all = buildingOrder[0] === 'all';
  for (const [name, layer] of Object.entries(buildingLayers)) {
    if (!map.hasLayer(layer) || layer === changed) continue;
    if (changed && (all || !wouldMask(changed, name))) continue;
    redrawPending.add(layer);
  }
  if (redrawPending.size && !redrawTimer) redrawTimer = setTimeout(() => {
    redrawTimer = null;
    for (const layer of redrawPending) if (map.hasLayer(layer)) layer.redraw();
    redrawPending.clear();
  }, 150);
}
function wouldMask(upper, name) {   // is layer `upper` above layer `name` in building_layers?
  const up = Object.keys(buildingLayers).find(n => buildingLayers[n] === upper);
  const i = placeInOrder(name), j = buildingOrder.indexOf(up);
  return j >= 0 && (i < 0 || j < i);
}
map.on('layeradd layerremove', e => { if (Object.values(buildingLayers).includes(e.layer)) redrawBuildings(e.layer); });
// Building squares exist at every zoom (0.586): drawn from the buildings from SHAPES_ZOOM on (city.py
// MIN_ZOOM), further out made from those, smaller. Until 0.585 the city stopped at 12.5 and the outlines
// at 14.5: the map went black.
const SHAPES_ZOOM = 13;
const cityLayer = new BuildingTiles('/city/{z}/{x}/{y}.png', 'city', { maxZoom: MAP_MAX_ZOOM, opacity: .9, keepBuffer: 2,
  zIndex: Z_CITY, attribution: '' });   // attribution: the data's own name (build_city.py --source)
// ---- building outlines of the downloaded areas (outlines.py), on top of the Open Buildings squares ----
const outlineLayer = new BuildingTiles('/outlines/{z}/{x}/{y}.png', 'outlines', { maxZoom: MAP_MAX_ZOOM,
  opacity: 1, keepBuffer: 2, zIndex: Z_OUTLINES, attribution: 'Open Buildings (Google, CC BY 4.0)' });
let outlineStamp = null;
// for the height at the mouse: single buildings can be seen and pointed at
function outlinesShown() { return outlineStamp !== null && map.hasLayer(outlineLayer) && map.getZoom() >= SHAPES_ZOOM - 0.5; }
function setOutlines(stamp) {   // from /api/areas: changes when outlines were downloaded or removed
  if (stamp === outlineStamp) return;
  const had = outlineStamp !== null;
  outlineStamp = stamp;
  if (stamp !== null) outlineLayer.setUrl('/outlines/{z}/{x}/{y}.png?v=' + stamp);
  if (stamp === null) {
    if (map.hasLayer(outlineLayer)) map.removeLayer(outlineLayer);
    layerControl.removeLayer(outlineLayer);
    delete buildingLayers.outlines;
  } else if (!had) {
    buildingLayers.outlines = outlineLayer;
    layerControl.addOverlay(outlineLayer, 'Building outlines (downloaded areas)');
    if (buildingOrder[0] === 'all' || buildingOrder.includes('openbuildings')) outlineLayer.addTo(map);
  }
}
function applyCityInfo(i) {   // at start, and after building data is installed or removed
  hasCity = !!i.city; groundGrid = !!i.ground_grid;
  $('preset').textContent = `Ground ${i.ground}` + (i.city ? ' · city data installed' : ' · no city data');
  if (i.city && $('src').disabled) $('src').value = 'city';   // new data: the route check uses it
  $('src').disabled = !i.city;
  if (!i.city) $('src').value = 'ob';
  cityCells = null; cityBox = null; cityAll = null;
  if (hasCity) {
    cityLayer.options.attribution = String(i.city).replace(/[<>&]/g, '');
    if (i.tiles !== shapesOf) { SHAPES.clear(); shapesOf = i.tiles; shapesVer++; }
    cityKey = i.tiles || '';
    cityLayer._url = '/city/{z}/{x}/{y}.png?v=' + encodeURIComponent(i.tiles || '');   // new data or drawing: new address
    if (!buildingLayers.city) {
      buildingLayers.city = cityLayer;
      layerControl.addOverlay(cityLayer, 'City buildings (m ASL)');
    }
    if (map.hasLayer(cityLayer)) map.removeLayer(cityLayer);   // added again below: new tiles and credits
    showBuildingLayers();
    request('/api/city_cover').then(c => {
      if (!c.cell || !c.cells.length) return;
      cityCell = c.cell;
      cityCells = new Set(c.cells.map(([x, y]) => x + ',' + y));
      cityAll = new Set([...cityCells, ...(c.edge || []).map(([x, y]) => x + ',' + y)]);
      const xs = c.cells.map(v => v[0]), ys = c.cells.map(v => v[1]);
      cityBox = [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)];
      redrawBuildings();
    }).catch(e => console.warn('City cover:', e.message));
  } else if (buildingLayers.city) {
    if (map.hasLayer(cityLayer)) map.removeLayer(cityLayer);
    layerControl.removeLayer(cityLayer);
    delete buildingLayers.city;
    showBuildingLayers();
  }
  setLegend();
}
// The Open Buildings picture comes straight from Google, at an address that is good for a few hours. With
// the page open for longer its squares stop coming: then a new address is asked for (not within
// ROOFS_FRESH_MS of the last one: those squares fail for another reason, like no internet).
const ROOFS_FRESH_MS = 30 * 60000;
let roofsAskedAt = -1e9;
async function loadRoofs() {
  roofsAskedAt = performance.now();
  const o = await request('/api/overlay');
  if (!o || !o.url) return;
  const old = buildingLayers.openbuildings;
  if (old) { old.setUrl(o.url); return; }
  const roofs = new BuildingTiles(o.url, 'openbuildings', { opacity: .85, maxZoom: MAP_MAX_ZOOM, maxNativeZoom: 20, keepBuffer: 2,
    zIndex: Z_OPEN_BUILDINGS, attribution: 'Google Earth Engine' });   // under the city buildings
  roofs.on('tileerror', () => {
    if (navigator.onLine !== false && performance.now() - roofsAskedAt > ROOFS_FRESH_MS) loadRoofs().catch(e => console.warn('Roof overlay:', e.message));
  });
  buildingLayers.openbuildings = roofs;
  layerControl.addOverlay(roofs, 'Open Buildings roof height (m ASL)');
  showBuildingLayers();
}
request('/api/info').then(i => {
  applyCityInfo(i);
  return loadRoofs();
}).catch(e => console.warn('Roof overlay:', e.message));
map.on('zoomend overlayadd overlayremove', setLegend);
setDark();

// ---- Building data (left panel): import a file, remove, map order ----
let bldPoll = null, bldState = null;
async function bldRefresh() {
  let s;
  try { s = await request('/api/buildings'); } catch (e) { return; }
  const d = s.data, j = s.job;
  $('bldinfo').textContent = d ? `${d.source} · ${d.buildings.toLocaleString()} buildings` + (d.built ? ` · ${d.built}` : '')
                               : 'None: Open Buildings everywhere';
  const busy = j.state === 'running';
  for (const id of ['bldimp', 'bldrm']) $(id).disabled = busy;
  $('bldrm').style.display = d ? '' : 'none';
  // several datasets: their order (first = used where they overlap), up / down, remove one
  const src = s.sources || [];
  $('bldlist').replaceChildren(...(src.length > 1 ? src : []).map((e, k) => {
    const row = document.createElement('div'); row.className = 'ds';
    const name = document.createElement('span');
    name.textContent = `${k + 1}. ${e.source} · ${e.buildings.toLocaleString()}`; name.title = e.source;
    row.appendChild(name);
    const btn = (txt, title, ok, order) => {
      const b = document.createElement('button'); b.textContent = txt; b.title = title; b.disabled = busy || !ok;
      b.onclick = () => bldPost('/api/buildings/order', { order });
      row.appendChild(b);
    };
    const ids = src.map(x => x.id), swap = (i, j) => { const o = ids.slice(); [o[i], o[j]] = [o[j], o[i]]; return o; };
    btn('↑', 'Higher priority', k > 0, k > 0 ? swap(k, k - 1) : ids);
    btn('↓', 'Lower priority', k < src.length - 1, k < src.length - 1 ? swap(k, k + 1) : ids);
    btn('✕', 'Remove this dataset (the others are merged again)', true, ids.filter(i => i !== e.id));
    return row;
  }));
  $('bldjob').textContent = busy ? j.lines.slice(-3).join('\n') || 'Starting…'
    : j.state === 'error' ? 'Not installed: ' + j.error
    : j.state === 'done' ? (j.lines.filter(l => l.startsWith('Done') || l.startsWith('Warning')).join('\n')) : '';
  $('bldjob').style.color = j.state === 'error' ? '#ff8a80' : '#9e9e9e';
  if (bldState === 'running' && j.state !== 'running') applyCityInfo(await request('/api/info'));   // new data: show it
  bldState = j.state;
  clearTimeout(bldPoll);
  if (busy) bldPoll = setTimeout(bldRefresh, 1000);
}
async function bldPost(url, body, changesData = true) {
  try { await request(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body || {}) }); }
  catch (e) { $('bldjob').textContent = e.message; return; }
  if (changesData) bldState = 'running';   // an install or a removal: the map is refreshed when it ends
  bldRefresh();
}
$('bldimp').onclick = () => $('bldfile').click();
$('bldfile').onchange = () => {
  const f = $('bldfile').files[0];
  $('bldfile').value = '';
  if (!f) return;   // nothing is replaced yet: the fields are shown first, Import confirms
  const x = new XMLHttpRequest();   // XMLHttpRequest, not fetch: it reports upload progress
  x.open('POST', '/api/buildings/import?name=' + encodeURIComponent(f.name));
  x.setRequestHeader('Content-Type', 'application/octet-stream');
  x.upload.onprogress = e => { $('bldjob').textContent = `Sending ${f.name}: ${Math.round(100 * e.loaded / (e.total || f.size || 1))} %`; };
  x.onload = () => {
    let r = {};
    try { r = JSON.parse(x.responseText); } catch (e) { /* not JSON */ }
    if (x.status !== 200) { $('bldjob').textContent = 'Not imported: ' + (r.error || x.status); return; }
    bldShowForm(r);
  };
  x.onerror = () => { $('bldjob').textContent = 'Not imported: the app did not answer'; };
  x.onabort = () => { $('bldjob').textContent = 'Not imported: the sending was stopped'; };
  x.onloadend = () => { for (const id of ['bldimp', 'bldrm']) $(id).disabled = false; };   // answered, failed or stopped
  for (const id of ['bldimp', 'bldrm']) $(id).disabled = true;
  x.send(f);
};
// what the file holds, with the app's guesses chosen: Import builds with what is shown
let bldToken = null;
function bldShowForm(r) {
  bldToken = r.token;
  const opts = (none) => [new Option(none, '')].concat(r.fields.map(f =>
    new Option(`${f.name}  (${f.filled} %, e.g. ${f.sample})`, f.name)));
  $('bldheight').replaceChildren(...opts('none'));
  $('bldfloors').replaceChildren(...opts('none'));
  $('bldheight').value = r.height || ''; $('bldfloors').value = r.floors || '';
  $('bldperfloor').value = r.per_floor; $('bldname').value = r.source;
  $('bldmode').value = 'replace';
  $('bldfound').textContent = `${r.file}: ${r.fields.length} number field(s) in the first ${r.sampled.toLocaleString()} buildings`;
  $('bldjob').textContent = 'Check the fields, then Import.';
  $('bldform').style.display = 'block';
}
function bldHideForm() { $('bldform').style.display = 'none'; bldToken = null; }
$('bldgo').onclick = async () => {
  if (!$('bldheight').value && !$('bldfloors').value) { $('bldjob').textContent = 'Choose a height or a floors field.'; return; }
  const body = { token: bldToken, height: $('bldheight').value, floors: $('bldfloors').value,
                 per_floor: +$('bldperfloor').value, source: $('bldname').value, mode: $('bldmode').value };
  bldHideForm();
  await bldPost('/api/buildings/build', body);
};
$('bldcancel').onclick = () => {
  request('/api/buildings/cancel', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ token: bldToken }) })
    .catch(() => {});
  bldHideForm(); $('bldjob').textContent = '';
};
$('bldrm').onclick = async () => {
  if (!confirm('Remove the building data? Open Buildings is then used everywhere. '
             + 'The file is kept as city_buildings.sqlite.bak in the data folder.')) return;
  await bldPost('/api/buildings/remove');
};
$('maplayers').onchange = () => bldPost('/api/map_layers', { building_layers: $('maplayers').value }, false);
bldRefresh();

// ---- Downloaded areas (Building data section): Open Buildings + ground for a box, kept on this computer ----
// The areas are drawn on the map when the switch "Downloaded areas on the map" is on (config.ini [map]
// show_areas), and always while a new box is being chosen. The boxes do not take the mouse (they would
// cover the route's hover and clicks); each area's name label does: details, and its row in the list.
const areaLayer = L.layerGroup();      // the downloaded areas: dashed boxes and name labels
const areaJobLayer = L.layerGroup().addTo(map);   // the box being downloaded
const AREA_PAD_M = 500;   // "This mission's area": this much more on every side of home and the route
let areaBox = null, areaPending = null, areaPoll = null, areaWas = null, areaDrawing = false;
let areasShown = false, areaShownAt = -1e9, areaList = [], areaRects = {};
const AreaLegend = L.Control.extend({
  options: { position: 'bottomleft' },
  onAdd() {
    const d = L.DomUtil.create('div', 'arealegend');
    d.innerHTML = '<span><i></i>downloaded: checks here are local</span><span class="unusedkey"><i class="unused"></i>other ground model: not used</span>';
    return d;
  },
});
const areaLegend = new AreaLegend();
const areaEsc = t => String(t).replace(/[<>&"]/g, c => ({ '<': '&lt;', '>': '&gt;', '&': '&amp;', '"': '&quot;' })[c]);
function areaVisible() {   // the overlay and its legend: switch on, or a box being chosen or downloaded
  const show = areasShown || areaDrawing || areaBox !== null || areaWas === 'running';
  if (show && !map.hasLayer(areaLayer)) areaLayer.addTo(map);
  if (!show && map.hasLayer(areaLayer)) areaLayer.remove();
  const legend = show && areaList.length > 0;
  if (legend && !areaLegend._map) areaLegend.addTo(map);
  if (!legend && areaLegend._map) areaLegend.remove();
  if (legend) areaLegend.getContainer().querySelector('.unusedkey').style.display = areaList.some(a => !a.used) ? '' : 'none';
  $('areashow').setAttribute('aria-pressed', areasShown ? 'true' : 'false');
}
function areaHighlight(id, on) {   // a row hovered, or its label on the map: the box and the row stand out
  const r = areaRects[id];
  if (r) r.setStyle({ weight: on ? 3.5 : 2 });
  const row = document.querySelector(`#arealist .ds[data-id="${id}"]`);
  if (row) row.classList.toggle('hl', on);
}
function areaDraw(ground) {
  areaLayer.clearLayers();
  areaRects = {};
  for (const a of areaList) {
    const [w, so, e, n] = a.bbox, b = L.latLngBounds([so, w], [n, e]);
    const col = a.used ? '#26a69a' : '#9e9e9e';
    areaRects[a.id] = L.rectangle(b, { color: col, weight: 2, dashArray: a.used ? '8 5' : '3 4', fill: true,
                                       fillColor: col, fillOpacity: a.used ? 0.13 : 0.08, interactive: false }).addTo(areaLayer);
    const label = L.marker([n, w], { keyboard: false, zIndexOffset: -100, icon: L.divIcon({
      className: '', iconSize: null, iconAnchor: [-4, -4],
      html: `<div class="arealabel${a.used ? '' : ' unused'}">${areaEsc(a.name)} · ${a.used ? a.km2 + ' km²' : 'not used'}</div>` }) });
    label.bindTooltip(`<b>${areaEsc(a.name)}</b><br>${a.km2} km² · ${a.mb >= 0.1 ? a.mb : '<0.1'} MB · downloaded ${areaEsc(a.created)}`
      + `<br>Open Buildings every 4 m, ${areaEsc(a.ground)} ground` + (a.used ? '' : `<br>Not used: the app now uses ${areaEsc(ground)} ground`),
      { direction: 'bottom', offset: [0, 8] });
    label.on('mouseover', () => areaHighlight(a.id, true));
    label.on('mouseout', () => areaHighlight(a.id, false));
    label.on('click', () => map.fitBounds(b, { padding: [20, 20] }));
    label.addTo(areaLayer);
  }
}
const areaPostJson = body => request('/api/areas', { method: 'POST', headers: { 'Content-Type': 'application/json' },
                                                     body: JSON.stringify(body) });
function areaJobText(j) {   // the download on its way (areas.JOB)
  const name = j.what === 'outlines' ? `Building outlines of "${j.name}"` : `Downloading "${j.name}"`;
  if (j.unit === 'save') return name + ': saving…';
  if (!j.total) return name + '…';
  const left = j.left == null || j.left < 2 ? '' : j.left < 90 ? `, about ${j.left} s left` : `, about ${Math.round(j.left / 60)} min left`;
  return name + (j.unit === 'MB' ? `: ${j.done.toLocaleString()} of ${j.total.toLocaleString()} MB` : `: part ${Math.min(j.done + 1, j.total)} of ${j.total}`) + left + '…';
}
async function areaRefresh() {
  let s;
  try { s = await request('/api/areas'); } catch (e) { return; }
  const j = s.job, busy = j.state === 'running';
  areaList = s.areas;
  setOutlines(s.outlines);
  areaDraw(s.ground);
  const km2 = areaList.reduce((t, a) => t + a.km2, 0), mb = areaList.reduce((t, a) => t + (a.mb || 0) + (a.outlines_mb || 0), 0);
  $('areasum').textContent = areaList.length
    ? `${areaList.length} area${areaList.length > 1 ? 's' : ''} · ${Math.round(km2).toLocaleString()} km² · `
      + `${mb >= 1 ? Math.round(mb) : mb >= 0.1 ? mb.toFixed(1) : '<0.1'} MB on this computer`
    : 'None on this computer yet.';
  const bad = e => { $('areajob').textContent = e.message; $('areajob').style.color = '#ff8a80'; };
  const unfinished = (s.unfinished || []).map(u => {   // stopped while its heights came in: goes on from there
    const [w, so, e, n] = u.bbox, row = document.createElement('div'), name = document.createElement('span');
    row.className = 'ds';
    name.textContent = `${Math.floor(100 * u.done / u.total)} % here: ${u.name} · ${u.km2} km²`;   // what does not fit is cut off
    name.title = `${u.name}: the download was stopped, ${u.done} of ${u.total} parts are here. Not used yet. ▶ goes on.`;
    const btn = (txt, title, fn) => { const x = document.createElement('button'); x.textContent = txt; x.title = title; x.onclick = fn; return x; };
    const go = btn('▶', 'Go on with this download', async () => {
      try { await areaPostJson({ op: 'resume', id: u.id }); } catch (err) { bad(err); return; }
      areaWas = 'running'; areaRefresh();
    });
    go.disabled = busy || s.fake;
    row.append(name, go, btn('⌖', 'Show it on the map', () => map.fitBounds([[so, w], [n, e]], { padding: [20, 20] })),
      btn('✕', 'Remove what came of it', async () => {
        if (!confirm(`Remove the unfinished download "${u.name}"?`)) return;
        try { await areaPostJson({ op: 'remove', id: u.id }); } catch (err) { bad(err); return; }
        areaRefresh();
      }));
    return row;
  });
  $('arealist').replaceChildren(...unfinished, ...s.areas.map(a => {
    const [w, so, e, n] = a.bbox, b = L.latLngBounds([so, w], [n, e]);
    const row = document.createElement('div'); row.className = 'ds'; row.dataset.id = a.id;
    row.onmouseenter = () => areaHighlight(a.id, true);
    row.onmouseleave = () => areaHighlight(a.id, false);
    const name = document.createElement('span');
    name.textContent = `${a.name} · ${a.km2} km² · ${a.mb >= 0.1 ? a.mb : "<0.1"} MB` + (a.used ? '' : ` · not used (${a.ground} ground)`);
    name.title = `${a.name}: downloaded ${a.created}, ${a.km2} km², ${a.mb} MB on disk, ground from ${a.ground}`
      + (a.outlines ? `, ${a.outlines.toLocaleString()} building outlines (${a.outlines_mb} MB)` : a.outlines === 0 ? ', no building outlines there (outside Google\'s data)' : '')
      + (a.used ? '' : `. The app now uses ${s.ground} ground, so this area is not used (start it with --ground ${a.ground}).`);
    row.appendChild(name);
    const btn = (txt, title, fn) => {
      const x = document.createElement('button'); x.textContent = txt; x.title = title; x.onclick = fn; row.appendChild(x);
    };
    if (a.outlines === undefined) {
      btn('+ outlines', 'Download the building outlines of this area: sharp shapes on the map (Google, from 50 cm pictures). The checks do not change.', async () => {
        try { await areaPostJson({ op: 'outlines', id: a.id }); }
        catch (e) { $('areajob').textContent = e.message; $('areajob').style.color = '#ff8a80'; return; }
        areaWas = 'running'; areaRefresh();
      });
      row.lastChild.disabled = busy || s.fake;
    }
    btn('⌖', 'Show it on the map', () => map.fitBounds(b, { padding: [20, 20] }));
    btn('✕', 'Remove this area from this computer', async () => {
      if (!confirm(`Remove the downloaded area "${a.name}"? Checks there ask Earth Engine again.`)) return;
      let said = '';
      try { await areaPostJson({ op: 'remove', id: a.id }); } catch (e) { said = e.message; }
      await areaRefresh(); updateEstimate();
      if (said) $('areajob').textContent = said;
    });
    return row;
  }));
  for (const id of ['areamission', 'areadraw', 'areago']) $(id).disabled = busy || s.fake;
  $('areamission').title = s.fake ? 'Not with --fake-obstacles (made-up data)' : "A box around home and the mission's route, 500 m more on every side";
  $('areastop').style.display = busy ? '' : 'none';
  if (busy) $('areajob').textContent = areaJobText(j);
  else if (j.state === 'error' && areaWas === 'running') $('areajob').textContent = 'Not downloaded: ' + j.error + (j.note ? '\n' + j.note : '');
  else if (j.state === 'idle' && areaWas === 'running') $('areajob').textContent = 'Stopped' + (j.note ? ': ' + j.note : ': nothing had come yet.');
  else if (j.state === 'done' && areaWas === 'running') {
    $('areajob').textContent = `Done: "${j.name}".` + (j.new ? ' Checks inside it no longer ask Earth Engine.' : '') + (j.note ? '\n' + j.note : '');
    updateEstimate();
  }
  $('areajob').style.color = j.state === 'error' && !busy ? '#ff8a80' : '#9e9e9e';
  areaJobLayer.clearLayers();
  if (busy && j.bbox) {
    const [w, so, e, n] = j.bbox;
    L.rectangle([[so, w], [n, e]], { color: '#ffa726', weight: 2, dashArray: '6 4', fill: false, interactive: false }).addTo(areaJobLayer);
  }
  areaWas = j.state;
  areaVisible();
  clearTimeout(areaPoll);
  if (busy) areaPoll = setTimeout(areaRefresh, 1000);
}
function areaClearBox() {
  if (areaBox) { areaBox.remove(); areaBox = null; }
  areaPending = null; $('areaform').style.display = 'none';
  areaVisible();
}
async function areaChoose(b, name) {   // show the box and what downloading it means; Download confirms
  areaClearBox();
  areaBox = L.rectangle(b, { color: '#ffa726', weight: 2, dashArray: '6 4', fill: false, interactive: false }).addTo(map);
  areaVisible();   // the areas you have, next to the new box
  const bbox = [b.getWest(), b.getSouth(), b.getEast(), b.getNorth()];
  let e;
  try { e = await areaPostJson({ op: 'estimate', bbox }); }
  catch (err) { $('areajob').textContent = 'This box: ' + err.message; $('areajob').style.color = '#ff8a80'; return; }
  areaPending = e.bbox;
  $('areaest').textContent = `${e.km2} km²: Open Buildings every ${e.step_m} m and ground heights, `
    + `about ${e.mb} MB on this computer, ${e.requests.toLocaleString()} Earth Engine requests. Then the building outlines, from Google's files or Earth Engine, whichever is faster.`;
  $('areaname').value = name;
  $('areaform').style.display = 'block';
  $('areajob').textContent = 'Check the orange box on the map, then Download.';
  $('areajob').style.color = '#9e9e9e';
}
$('areamission').onclick = () => {
  if (!M || !M.wps || !M.wps.length) { $('areajob').textContent = 'Open a mission first.'; return; }
  const pts = [...M.wps.map(w => [w.lat, w.lon]), [M.homePt.lat, M.homePt.lon]];
  const b = L.latLngBounds(pts), lat = b.getCenter().lat;
  const dy = AREA_PAD_M / 110574, dx = AREA_PAD_M / (111320 * Math.cos(lat * Math.PI / 180));
  const padded = L.latLngBounds([b.getSouth() - dy, b.getWest() - dx], [b.getNorth() + dy, b.getEast() + dx]);
  map.fitBounds(padded, { padding: [20, 20] });
  areaChoose(padded, (missionName || 'Mission area').replace(/\.mission$/i, ''));
};
$('areadraw').onclick = () => {   // drag a box on the map; the map does not pan meanwhile
  if (areaDrawing) return;   // pressed twice
  areaClearBox();
  areaDrawing = true; areaVisible();
  map.dragging.disable();
  map.getContainer().style.cursor = 'crosshair';
  $('areajob').textContent = 'Drag a box on the map (Esc: cancel).';
  // pointer events: press on the map's element (map events do not get through the canvas layers);
  // move and release anywhere in the window (the pointer may end over a panel on top of the map)
  const el = map.getContainer(), at = ev => map.mouseEventToLatLng(ev);
  let start = null, rect = null;
  const done = () => {
    el.removeEventListener('pointerdown', down, true); window.removeEventListener('pointermove', move, true);
    window.removeEventListener('pointerup', up, true); document.removeEventListener('keydown', esc);
    map.dragging.enable(); el.style.cursor = '';
    if (rect) rect.remove();
    areaDrawing = false; areaVisible();
  };
  const down = ev => {
    if (ev.button !== 0 || ev.target.closest('.leaflet-control')) return;   // the map's own buttons still work
    ev.stopPropagation(); ev.preventDefault();
    start = at(ev);
    rect = L.rectangle([start, start], { color: '#ffa726', weight: 2, fill: false, interactive: false }).addTo(map);
  };
  const move = ev => { if (start) { ev.stopPropagation(); rect.setBounds(L.latLngBounds(start, at(ev))); } };
  const up = ev => {
    if (!start) return;
    ev.stopPropagation();
    const b = L.latLngBounds(start, at(ev));
    pickedAt = performance.now();   // the click at its end: no roof popup
    done();
    areaChoose(b, 'Area ' + new Date().toISOString().slice(0, 10));
  };
  const esc = ev => { if (ev.key === 'Escape') { done(); $('areajob').textContent = ''; } };
  el.addEventListener('pointerdown', down, true); window.addEventListener('pointermove', move, true);
  window.addEventListener('pointerup', up, true);
  document.addEventListener('keydown', esc);
};
$('areago').onclick = async () => {
  if (!areaPending) return;
  try { await areaPostJson({ op: 'download', bbox: areaPending, name: $('areaname').value }); }
  catch (e) { $('areajob').textContent = 'Not downloaded: ' + e.message; $('areajob').style.color = '#ff8a80'; return; }
  areaClearBox();
  areaWas = 'running';
  areaRefresh();
};
$('areaback').onclick = () => { areaClearBox(); $('areajob').textContent = ''; };
$('areastop').onclick = async () => { try { await areaPostJson({ op: 'cancel' }); } catch (e) { /* refreshed below */ } areaRefresh(); };
$('areashow').onclick = async () => {   // the switch: saved in config.ini [map] show_areas
  areasShown = !areasShown; areaShownAt = performance.now(); areaVisible();
  try { await request('/api/map_layers', { method: 'POST', headers: { 'Content-Type': 'application/json' },
                                           body: JSON.stringify({ show_areas: areasShown }) }); }
  catch (e) { $('areajob').textContent = 'Not saved: ' + e.message; }
};
function areaShowFromConfig(v) {   // config.ini, every 2 s; a click just now wins until it is saved
  if (typeof v !== 'boolean' || performance.now() - areaShownAt < 4000 || v === areasShown) return;
  areasShown = v; areaVisible();
}
areaRefresh();
function setLegend() {
  const city = hasCity && map.hasLayer(cityLayer);
  $('legend').firstChild.textContent = city
    ? (groundGrid ? 'm ASL' : 'm above ground!') : 'm ASL';
}
window.onresize = draw;
// typing in these recalculates at once in the page (clearance, alerts, line of sight, radio):
// no new Earth Engine request is needed
['mode', 'home', 'clr'].forEach(id => { $(id).oninput = render; $(id).onchange = render; });
['mode', 'home'].forEach(id => $(id).addEventListener('change', () => { updateEstimate(); losButton(); }));

// ---- telemetry panel floating on the map (drag by its top strip, – folds it) ----
const TP_KEY = 'uavmap_panel';
let tpState = { x: null, y: 10, folded: false };
try { Object.assign(tpState, JSON.parse(localStorage.getItem(TP_KEY)) || {}); } catch (e) { /* no storage */ }
const tpSave = () => { try { localStorage.setItem(TP_KEY, JSON.stringify(tpState)); } catch (e) { /* no storage */ } };
const tpEl = $('tpanel');
function tpPopout() {
  const s = tpState.scale || 1;   // as big as it is here; its page then takes the exact height (panel.html)
  window.open('/panel', 'uavpanel', `width=${Math.round(TelemetryPanel.WIDTH * s) + 8},height=${Math.round(600 * s) + 8}`);
  tpanel.setFolded(true);
}
const tpanel = TelemetryPanel.create(tpEl, { foldable: true, onPopout: tpPopout, resizable: true, draggable: true,
  onFold: f => { tpState.folded = f; tpSave(); tpPlace(); },
  room: () => tpRoom() - 10, onScaling: () => tpPlace(true), onScale: s => { tpState.scale = s; tpPlace(true); tpSave(); } });
tpanel.setScale(tpState.scale || 1);
L.DomEvent.disableClickPropagation(tpEl);
L.DomEvent.disableScrollPropagation(tpEl);
// the height it can have: down to the foot of the graph, or of the window
function tpRoom() {
  const box = $('mapbox'), chart = $('chart').getBoundingClientRect();
  return Math.max(box.clientHeight, (chart.height ? chart.bottom : window.innerHeight) - box.getBoundingClientRect().top);
}
function tpPlace(whole) {   // keep it inside the map area; it may go down over the graph, to the bottom of the window
  const W = $('mapbox').clientWidth, H = tpRoom(), w = tpEl.offsetWidth;
  if (tpState.x === null) tpState.x = W - w - 60;   // first time: right side, clear of the layers button
  tpState.x = Math.max(0, Math.min(tpState.x, W - w));
  // being resized: it moves up instead of being cut at the foot (elsewhere its lower part may be out of sight)
  tpState.y = Math.max(0, Math.min(tpState.y, whole === true ? H - 10 - tpEl.scrollHeight : H - 40));
  tpEl.style.maxHeight = Math.max(40, H - 10 - tpState.y) + 'px';
  tpEl.style.left = tpState.x + 'px'; tpEl.style.top = tpState.y + 'px';
  barPlace();
}
// the replay bar, at the foot of the map: beside the flight panel, not over it, and above the zoom bar where it reaches it
function barPlace() {
  const W = $('mapbox').clientWidth, w = tpEl.offsetWidth;
  const bar = $('replaybar').style, inWay = tpState.y + tpEl.offsetHeight > $('mapbox').clientHeight - 80;
  const right = W - tpState.x - w, [from, to] = !inWay ? [0, W] : tpState.x >= right ? [0, tpState.x] : [tpState.x + w, W];
  if (to - from < 300) { bar.left = bar.width = bar.bottom = ''; return; }   // no room beside it: as without it
  const wide = Math.min(560, 0.8 * W, to - from - 20), mid = (from + to) / 2;
  bar.left = mid + 'px'; bar.width = wide + 'px'; bar.bottom = mid - wide / 2 < 270 ? '48px' : '';
}
tpanel.head.addEventListener('pointerdown', e => {
  if (e.target.tagName === 'BUTTON') return;
  const sx = e.clientX - tpState.x, sy = e.clientY - tpState.y;
  const move = ev => { tpState.x = ev.clientX - sx; tpState.y = ev.clientY - sy; tpPlace(); };
  const up = () => { window.removeEventListener('pointermove', move); window.removeEventListener('pointerup', up); tpSave(); };
  window.addEventListener('pointermove', move); window.addEventListener('pointerup', up);
  e.preventDefault();
});
tpanel.setFolded(tpState.folded);
window.addEventListener('resize', tpPlace);
// the map gets narrower when the left panel is shown again: the flight panel stays inside it
if ('ResizeObserver' in window) new ResizeObserver(() => tpPlace()).observe($('mapbox'));
tpPlace();
if ('ResizeObserver' in window) new ResizeObserver(barPlace).observe(tpEl);   // a line more at its top (REPLAY, STALE)
tpanel.update(null);

// In flight, everything a message changes (flight panel, drone icon, graph, card) is written together, right before the
// browser's next picture: each picture costs a slow computer about the same however little of the window changed, and
// apart they made two or three of them a message (measured in Firefox, 0.602).
// The panel follows every message; the parts of the map follow each new GPS position, each with its own upper limit
// (config.ini): the drone icon ([map] uav_icon_rate), the map part (clearance, graph; [telemetry] map_max_rate) and
// the next-waypoint part (distance, approach scope; waypoint_max_rate).
const liveParts = {
  uav: { ms: 1000 / 30, asked: false, due: 0, run: liveUav },
  map: { ms: 1000 / 10, asked: false, due: 0, run: liveMap },
  next: { ms: 1000 / 30, asked: false, due: 0, run: liveNext },
};
let liveFrame = null, liveTimer = null, liveShown = -1e9, liveTick = false;
function liveAsk() { for (const part of Object.values(liveParts)) part.asked = true; }
function liveSoon() {   // liveDraw() with the next picture; a window that is not seen gets none: then by the clock
  if (liveFrame) return;
  const go = () => { cancelAnimationFrame(f.frame); clearTimeout(f.timer); liveFrame = null; liveDraw(); };
  const f = liveFrame = { frame: requestAnimationFrame(go), timer: setTimeout(go, 250) };
}
function liveDraw() {
  const now = liveShown = performance.now();   // not Date.now(): that can jump back
  clearTimeout(liveTimer);
  if (liveTick) { liveTick = false; located = null; liveAsk(); }
  tpanel.update(uav);
  let next = Infinity;
  for (const part of Object.values(liveParts)) {
    if (!part.asked) continue;
    // up to half early: positions that come every 100 ms, give or take, are all shown at 10 a second (the time
    // gained is paid back: part.due). One that comes too soon waits for the next message, not for its own picture.
    if (now >= part.due - part.ms / 2) { part.asked = false; part.due = Math.max(part.due, now) + part.ms; part.run(); }
    else next = Math.min(next, part.due);
  }
  if (next < Infinity) liveTimer = setTimeout(liveSoon, next - now + 150);   // no message any more
}
const feed = new EventSource('/stream');
feed.onmessage = e => {
  const was = uav;
  uav = TelemetryPanel.stamp(JSON.parse(e.data));
  // the map only needs a new GPS position (or the link coming and going): not battery or link numbers
  if (!was || uav.pos_time !== was.pos_time || uav.connected !== was.connected || uav.source !== was.source) liveAsk();
  liveSoon();
  followUavHome();
};
feed.onerror = () => { uav = null; tpanel.update(uav); live(); };
// once a second everything, so a silent feed turns STALE: with the next message, or now when none comes
setInterval(() => {
  const late = liveTick || performance.now() - liveShown > 500;
  liveTick = true;
  if (late) liveSoon();
}, 1000);
refreshSaved();

// ---- telemetry from the radio (USB or WiFi) ----
function telShow(t) {
  const s = t.settings, st = t.status;
  // the boxes are refreshed every 2 s: leave alone the one being edited (it is saved when you leave it)
  const put = (id, k, v) => { if (document.activeElement !== $(id)) $(id)[k] = v; };
  put('telsrc', 'value', s.source); put('teldev', 'value', s.usb_dev); put('telport', 'value', s.udp_port);
  put('tomwp', 'checked', s.to_mwp); put('mwpport', 'value', s.mwp_port); $('mwpportx').textContent = s.mwp_port;
  put('homerule', 'value', s.home_rule);
  tpanel.setInvert(t.config);
  if (t.config && isFinite(t.config.recheck_delay_s)) {
    recheckDelayMs = 1000 * t.config.recheck_delay_s;
    put('recheck', 'value', t.config.recheck_delay_s);
  }
  if (t.config && t.config.map_max_rate >= 1) liveParts.map.ms = 1000 / t.config.map_max_rate;
  if (t.config && t.config.uav_icon_rate >= 1) liveParts.uav.ms = 1000 / t.config.uav_icon_rate;
  if (t.config && 'altitude_marker' in t.config) Object.assign(markerCfg, { on: !!t.config.altitude_marker, mode: t.config.marker_mode || 'normal',
    awayM: t.config.marker_switch_after_m, early: !!t.config.marker_switch_early, jitterM: t.config.marker_gps_jitter_m });
  if (t.config && t.config.waypoint_max_rate >= 1) liveParts.next.ms = 1000 / t.config.waypoint_max_rate;
  if (t.config && typeof t.config.trace === 'boolean') TRACE.on = t.config.trace;
  if (t.config) setBuildingOrder(t.config.building_layers);
  if (t.config) areaShowFromConfig(t.config.show_areas);
  if (t.config && t.config.building_layers && document.activeElement !== $('maplayers')) {
    const v = t.config.building_layers.join(', ');
    $('maplayers').value = [...$('maplayers').options].some(o => o.value === v) ? v : $('maplayers').value;
  }
  const radio = true;
  const demo = !!(uav && uav.source === 'demo');
  ['telsrc', 'teldev', 'telport', 'tomwp', 'mwpport', 'homerule'].forEach(id => { $(id).disabled = demo; });
  $('telusb').style.display = s.source === 'usb' ? '' : 'none';
  $('teludp').style.display = s.source === 'udp' ? '' : 'none';
  $('telfwd').style.display = s.source === 'replay' ? 'none' : '';
  $('telhome').style.display = radio ? '' : 'none';
  replayShow(t);
  let txt = '';
  if (uav && uav.source === 'demo') txt = 'Simulated UAV (--demo)';
  else if (radio) {
    txt = st.error ? 'Problem: ' + st.error : s.source === 'replay' ? 'Replaying ' + (st.from || '')
      : st.open ? (st.frames ? `Receiving: ${st.frames} frames` : 'Open, waiting for data…') : 'Opening…';
    if (st.from && s.source !== 'replay') txt += `\nfrom ${st.from}`;
    if (t.recording) txt += `\n● recording this flight`;
    if (s.to_mwp) txt += `\ncopied to mwp: ${st.forwarded}`;
    if (uav && uav.flight_mode) txt += `\nFlight mode ${uav.flight_mode} (${uav.armed ? 'ARMED' : 'disarmed'})`;
    if (uav && uav.home_note) txt += `\nHome: ${uav.home_note}`;
  }
  if ($('telstat').textContent !== txt) $('telstat').textContent = txt;
}
async function telLoad() {
  try { telShow(await (await fetch('/api/telemetry')).json()); } catch (e) { /* app stopped */ }
}
// ---- replay of recorded flights ----
const fmtT = s => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, '0')}`;
let replayActive = false, replayFile = null, replayNotice = '', rDragging = false, recList = '', recAsked = null, recAskedAt = -1e9;
let replayOpened = null;   // the recording whose mission was opened last: not again (and over changes) when the source comes back to it
async function refreshRecordings(selected) {
  // called on every step of the timeline: the app opens every recording for this list
  if (selected === recAsked && performance.now() - recAskedAt < 5000) return;
  recAsked = selected; recAskedAt = performance.now();
  let list = [];
  try { list = await (await fetch('/api/recordings')).json(); } catch (e) { return; }
  const key = JSON.stringify(list) + selected;
  if (key === recList) return;
  recList = key;
  $('recsel').replaceChildren(...(list.length ? list.map(r => {
    const when = r.name === 'flight_demo.jsonl' ? 'Demo flight' : r.started.slice(5, 16).replace('-', '/');
    const o = new Option(`${when} · ${fmtT(r.dur)}${r.mission ? '' : ' · no mission'}`, r.name);
    o.selected = r.name === selected;
    return o;
  }) : [new Option('no recorded flights yet', '')]));
}
function replayShow(t) {
  const on = t.settings.source === 'replay', r = t.replay || {};
  replayActive = on;
  $('telreplay').style.display = on ? '' : 'none';
  $('replaybar').style.display = on && r.file ? 'flex' : 'none';
  $('replaytag').style.display = on ? 'block' : 'none';
  if (!on || r.file !== replayFile) replayNotice = '';
  $('replaytag').textContent = 'REPLAY · not live' + replayNotice + (r.skipped ? ' · ' + r.skipped + ' damaged frames skipped' : '');
  if (!on) { replayFile = null; return; }
  refreshRecordings(t.settings.replay_file);
  if (!r.file || (!r.mission && !r.dur && !r.playing && !r.error)) return;
  $('rplay').textContent = r.playing ? '❚❚' : '▶';
  $('rspeed').textContent = `${r.speed}×`;
  $('rpos').max = r.dur || 1;
  if (!rDragging) $('rpos').value = r.pos;
  const time = `<b>${fmtT(r.pos)}</b><small>/ ${fmtT(r.dur)}</small>`;
  if ($('rtime')._html !== time) { $('rtime')._html = time; $('rtime').innerHTML = time; }
  if (replayFile !== r.file) {   // a new recording: marks, and the mission flown with it
    replayFile = r.file;
    $('rmarks').innerHTML = (r.marks || []).map(([s, k]) => {
      const x = (100 * s / (r.dur || 1)).toFixed(2);
      return `<i class="${k}" style="left:${x}%"></i><span style="left:${x}%;color:${k === 'arm' ? '#ff8a80' : '#c5e1a5'}">${k}</span>`;
    }).join('');
    const requested = documentId;
    if (r.mission && r.file !== replayOpened) fetch('/api/recording_mission?name=' + encodeURIComponent(r.file)).then(x => x.json()).then(m => {
      if (!m.mission || replayFile !== r.file || requested !== documentId) return;
      replayOpened = r.file;
      const segment = m.mission_no || 1;
      if (!m.mission_no && /flag\s*=\s*["']165["'][\s\S]*<missionitem\b/i.test(m.mission))
        replayNotice = ' · Original mission number unknown. Opened mission 1.';
      if (m.mission === $('text').value && missionNo === segment) return;
      beginDocument();
      $('file').value = '';
      $('text').value = m.mission;
      missionNo = segment;
      analyze(false);
    }).catch(() => {});
  }
}
async function replayCmd(action, value) {
  try {
    const r = await fetch('/api/replay', { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ action, value }) });
    telShow(await r.json());
  } catch (e) { /* app stopped */ }
}
$('rplay').onclick = () => replayCmd($('rplay').textContent === '▶' ? 'play' : 'pause');
$('rspeed').onclick = () => {
  const order = [1, 2, 4, 8, 16], now = parseFloat($('rspeed').textContent);
  replayCmd('speed', order[(order.indexOf(now) + 1) % order.length]);
};
$('rpos').oninput = () => { rDragging = true; $('rtime')._html = null; $('rtime').firstChild.textContent = fmtT(+$('rpos').value); };
$('rpos').onchange = () => { rDragging = false; replayCmd('seek', +$('rpos').value); };
$('recsel').onchange = telSave;
L.DomEvent.disableClickPropagation($('replaybar'));
setInterval(() => { if (replayActive) telLoad(); }, 400);   // smooth timeline while replaying
async function telSave() {
  const body = { source: $('telsrc').value, usb_dev: $('teldev').value, udp_port: +$('telport').value,
    to_mwp: $('tomwp').checked, mwp_port: +$('mwpport').value, home_rule: $('homerule').value,
    replay_file: $('recsel').value || '' };
  const r = await fetch('/api/telemetry', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  const t = await r.json();
  if (t.error) alert(t.error);
  telShow(t);
}
['telsrc', 'teldev', 'telport', 'tomwp', 'mwpport', 'homerule'].forEach(id => { $(id).onchange = telSave; });
// demo flight: a recorded flight shipped with the app, replayed with its mission
$('demoflight').onclick = async () => {
  try {
    const r = await fetch('/api/demo_flight', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
    const t = await r.json();
    if (t.error) return alert(t.error);
    $('telsrc').value = 'replay';
    telShow(t);
  } catch (e) { alert('The app is not running'); }
};
setInterval(telLoad, 2000);
telLoad();
$('panelbtn').onclick = tpPopout;
// uavmap installed as an app from the browser's own menu (Chrome, Edge; no button of its own, the user's choice):
// uavmap.exe then opens the app's window (lib/app_window.py).
(() => {
  const tell = installed => fetch('/api/app_installed', { method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ installed, browser: navigator.userAgent }) }).catch(() => {});
  addEventListener('beforeinstallprompt', () => tell(false));   // the browser offers it: not installed
  addEventListener('appinstalled', () => tell(true));
  if (matchMedia('(display-mode: window-controls-overlay), (display-mode: standalone)').matches) tell(true);
})();
function applyTheme() {
  document.body.classList.toggle('light', LIGHT);
  $('themebtn').textContent = LIGHT ? '☾' : '☀';
  $('themebtn').title = LIGHT ? 'Dark theme' : 'Light theme';
  graphVer++; draw(); osd(); live();
}
$('themebtn').onclick = () => {
  LIGHT = !LIGHT;
  try { localStorage.setItem('uavmap-theme', LIGHT ? 'light' : 'dark'); } catch (e) { /* no storage */ }
  applyTheme();
};
applyTheme();


// ---- waypoint editor: drag a waypoint to move it, click it for altitude / delete,
// double-click the map to add one at the end (or to start a mission: newMission()), Save (bottom of the
// panel) writes the file.
// Every edit is done on the server on the WHOLE mission file (mission_io), the text box
// gets the new file, and the route is checked again automatically.
let editChain = Promise.resolve(), editTimer = null;
const WP_ICON = L.divIcon({ className: 'wpicon', iconSize: [14, 14], iconAnchor: [7, 7] });
function postJson(url, body) {
  return request(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
}
function absAlt(w) { const mode = $('mode').value; return mode === 'asl' || (mode === 'auto' && (w.p3 & 1)); }
function aslOf(w) { const g = homeGround(); return absAlt(w) ? w.alt : (g === null ? null : g + w.alt); }
function rawAlt(w, asl) { const g = homeGround(); return absAlt(w) ? asl : asl - g; }
const WP_TYPES = { WAYPOINT: 'Waypoint', POSHOLD_TIME: 'Loiter', LAND: 'Land' };
function wpDetails() {
  const doc = new DOMParser().parseFromString($('text').value, 'application/xml');
  if (doc.getElementsByTagName('parsererror').length) return [];
  const out = [];
  let n = 1;   // a file can hold several missions, each ending with flag 165
  for (const el of doc.documentElement.children) {
    if (el.localName.toLowerCase() !== 'missionitem') continue;
    const a = {};
    for (const at of el.attributes) a[at.name.toLowerCase()] = at.value;
    const mine = n === missionNo;
    if (parseFloat(a.flag) === 165) n++;
    if (!mine) continue;
    const act = ({ 1: 'WAYPOINT', 3: 'POSHOLD_TIME', 8: 'LAND' })[Number(a.action)]   // numeric actions, as the server reads them
      ?? (a.action ?? 'WAYPOINT').trim().toUpperCase();
    if (!(act in WP_TYPES)) continue;
    out.push({ action: act, p1: Math.round(parseFloat(a.parameter1) || 0), p2: Math.round(parseFloat(a.parameter2) || 0) });
  }
  return out;
}
let wpMarkers = [];
function drawWps(wps) {
  wpMarkers = [];
  const det = wpDetails();
  wps.forEach((w, i) => {
    if (det.length === wps.length && det[i].action === 'POSHOLD_TIME')   // loiter: dashed ring
      L.circleMarker([w.lat, w.lon], { radius: 16, color: '#26c6a6', weight: 1.5, dashArray: '4 4', fill: false, interactive: false }).addTo(routeLayer);
    // above the home marker (800): with home on WP1, WP1 must still be draggable
    const mk = L.marker([w.lat, w.lon], { icon: WP_ICON, draggable: true, keyboard: false, zIndexOffset: 850 })
      .bindTooltip('WP' + (i + 1) + (w.at_home ? ' (flown to home)' : ''), { direction: 'top', offset: [0, -8] }).addTo(routeLayer);
    mk.on('dragstart', () => {
      wpDragging = true; lastDragEvent = performance.now();
      trace('drag_start', { wp: i + 1 });
      map.closePopup();
      if (dragLine) dragLine.remove();
      dragLine = L.polyline([], UNCHECKED).addTo(map);
    });
    mk.on('drag', e => {
      lastDragEvent = performance.now();
      const p = [];
      if (i > 0) p.push([wps[i - 1].lat, wps[i - 1].lon]);
      p.push(e.latlng);
      if (i < wps.length - 1) p.push([wps[i + 1].lat, wps[i + 1].lon]);
      if (dragLine) dragLine.setLatLngs(p);
    });
    mk.on('dragend', e => {
      dragFinished();   // and its line
      trace('drag_end', { wp: i + 1, px: Math.round(e.distance) });
      const ll = mk.getLatLng();
      if (e.distance < 4) mk.setLatLng([w.lat, w.lon]);   // a click, not a move
      else { holdIfFlying(i, ll); editOp({ op: 'move', index: i, lat: ll.lat, lon: ll.lng }); }
      if (renderAfterDrag) { renderAfterDrag = false; render(); }
    });
    mk.on('click', e => { L.DomEvent.stopPropagation(e); wpPopup(wps, i, mk); });
    wpMarkers[i] = mk;
  });
}
// moving a waypoint near the UAV in flight: the card and scope hold on it (dropped on the UAV it
// would otherwise count as passed at once, and the card would jump to the next waypoint)
function holdIfFlying(i, ll) {
  if (!M || !uav || problem(uav) || target || !autoNext) return;   // manual: the card stays where it is
  const shown = scopeIdx !== null ? scopeIdx : pinIdx !== null ? pinIdx : nextIdx;
  const k = visitOf(i, shown);
  if (k === null) return;
  if (k === shown || map.distance([uav.lat, uav.lon], [ll.lat, ll.lng]) <= 2 * SCOPE_ON_M) { pinWp(k, true); live(); }
}
// INAV flies fly-by-home waypoints to home: the map shows them there until the new check is in
function putAtHome(wps) {
  const h = M?.homePt?.src === 'WP1' ? wps[0] : M?.homePt;
  if (h && !h.at_home) wps.filter(w => w.at_home).forEach(w => { w.lat = h.lat; w.lon = h.lon; });
  return wps;
}
function editOp(op, done, refused) {
  const id = documentId, segment = missionNo;
  // only typed values: after any other refused edit the map shows the mission as it is
  const field = ['alt', 'set'].includes(op.op) ? op.op + '/' + op.index : null;
  busy = false;
  clearTimeout(editTimer);
  const renumber = ['insert', 'delete', 'add'].includes(op.op);
  if (renumber) { scopeIdx = null; scopeDone = null; }   // numbers change (the chosen one: shiftPin)
  ticket++;   // a route check still running is for the mission before this edit
  TRACE.editsPending++;
  const what = { op: op.op, wp: op.index != null ? op.index + 1 : null, where: op.where, type: op.type };
  trace('edit_queued', what);
  editChain = editChain.then(async () => {
    const t0 = performance.now();
    try {
      if (id !== documentId) return;
      const r = await postJson('/api/mission_edit', { mission: $('text').value, mission_no: segment, ...op });
      if (id !== documentId) return;
      editErrors.delete(field);
      if (op.op === 'delete') {
        editErrors.delete('alt/' + op.index);
        editErrors.delete('set/' + op.index);
      }
      trace('edit_done', { ...what, took_ms: Math.round(performance.now() - t0), wps: r.wps.length });
      $('text').value = r.mission;
      ticket++;
      unsaved = true;
      if (NEW && M && r.wps.length < 2) {   // a new mission back to one waypoint: no route, so no check of it either
        const home = M.homePt, ground = M.home;
        clearView();
        NEW = { key: placeKey(home), ground };
      }
      if (renumber) shiftPin(op, r.wps.length);
      EDIT = { wps: putAtHome(r.wps) };
      render();
      if (!M) say('banner', r.wps.length < 2 ? 'New mission. Double-click the map to add WP2.' : `New mission, ${r.wps.length} waypoints. The route is checked in a moment…`);
      if (done) done(r);
      checkSoon();
    } catch (e) {
      if (id !== documentId) return;
      if (field) editErrors.set(field, String(e.message || 'edit failed').replace(/[.]?$/, '.'));
      if (refused) refused();
      trace('edit_failed', { ...what, took_ms: Math.round(performance.now() - t0), error: String(e.message).slice(0, 300) });
      say('banner', 'Edit not applied: ' + e.message, '#b71c1c');
      if (M) { const keep = $('banner').textContent; render(); say('banner', keep, '#b71c1c'); }
      if (EDIT) checkSoon();   // earlier edits still need their check (this one cancelled the running one)
    } finally { TRACE.editsPending--; }
  });
  return editChain;
}
function tooShort() { return !!NEW && !!EDIT && EDIT.wps.length < 2; }   // one waypoint is no route yet
function checkSoon() {
  clearTimeout(editTimer);
  if (!tooShort()) editTimer = setTimeout(() => analyze(true, 'edit'), recheckDelayMs);
}
// building clearance at waypoint i for the popup: the lowest clearance of the route samples within
// WP_CLR_WINDOW_M of it (GPS / position error), for altitude v m ASL (as typed, maybe not sent
// yet: the plan line near the waypoint moves by the change × how close the sample is to it).
// undefined = route not checked for these positions yet, null = no building / ground data there.
const WP_CLR_WINDOW_M = 25;
function wpClearance(wps, i, v) {
  const checked = M && (M.edit_wps || M.wps);
  if (!M?.pts || checked?.length !== wps.length || !isFinite(checked[i].asl)) return undefined;
  const same = (a, b) => Math.abs(a.lat - b.lat) < 1e-6 && Math.abs(a.lon - b.lon) < 1e-6;
  if (!wps.every((w, k) => same(w, checked[k]))) return undefined;
  const dAlt = v - checked[i].asl;
  let worst = null, gap = false;
  const lengths = new Map();
  for (const p of M.pts) {
    const a = M.wps[p.leg], b = M.wps[p.leg + 1];
    const from = (a.wp_index ?? p.leg) === i, to = (b.wp_index ?? (p.leg + 1)) === i;
    if (!from && !to) continue;
    if (!lengths.has(p.leg)) lengths.set(p.leg, map.distance([a.lat, a.lon], [b.lat, b.lon]));
    const len = lengths.get(p.leg);
    if (!(from && p.t * len <= WP_CLR_WINDOW_M || to && (1 - p.t) * len <= WP_CLR_WINDOW_M)) continue;
    if (p.clr == null) { gap = true; continue; }
    const c = p.clr + dAlt * ((from ? 1 - p.t : 0) + (to ? p.t : 0));
    worst = worst === null ? c : Math.min(worst, c);
  }
  return gap ? null : worst;
}
function editorWps() { return EDIT ? EDIT.wps : M ? M.edit_wps || M.wps : []; }   // file order, as drawWps() got them
function wpPopup(wps, i, mk, jumped = false) {
  const id = documentId;
  trace('popup', { wp: i + 1 });
  const w = wps[i], g = homeGround();
  // no ground height known at home (a new mission before its first check, no internet): the altitude
  // is shown as it is in the file, above home
  const overHome = !absAlt(w) && g === null;
  const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text) e.textContent = text; return e; };
  const box = el('div', 'wppop');
  const inp = el('input');
  inp.type = 'number'; inp.step = '1'; inp.setAttribute('aria-label', overHome ? 'Altitude, m above home' : 'Altitude, m above sea level');
  const a0 = overHome ? w.alt : aslOf(w);
  inp.value = a0 === null ? '' : Math.round(a0);
  const ud = el('span', 'ud'), up = el('button', '', '▲'), dn = el('button', '', '▼');
  up.title = 'Up 5 m'; dn.title = 'Down 5 m'; ud.append(up, dn);
  const rel = el('span', 'rel');
  rel.title = `Building clearance: lowest within ±${WP_CLR_WINDOW_M} m of this waypoint along the route (updates as you type)`;
  const more = el('button', 'more', '▾'), del = el('button', 'del');
  more.title = 'Settings (click to close)'; more.setAttribute('aria-expanded', 'true');
  more.classList.add('on');
  del.title = 'Delete this waypoint';
  del.setAttribute('aria-label', del.title);
  del.innerHTML = '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4.5 5.5h15M9.3 5.5V3h5.4v2.5M6.2 5.5l1 15.5h9.6l1-15.5"/></svg>';   // a trashcan (an X looked like "close")
  box.append(el('b', '', String(i + 1)), inp, ud, el('span', '', overHome ? 'm above home' : 'm ASL'), rel, more, del);
  // second line: leg speed (INAV: multirotors only; empty = flight controller default), type, loiter time
  const d = wpDetails()[i] || { action: 'WAYPOINT', p1: 0, p2: 0 };
  const row2 = el('div', 'wprow2');
  const spd = el('input', 'spd');
  spd.type = 'number'; spd.min = '0'; spd.step = '0.5'; spd.placeholder = 'auto';
  spd.setAttribute('aria-label', 'Speed, m/s');
  spd.title = 'Speed to this waypoint, m/s (INAV: multirotors only). Empty = flight controller default speed';
  const cms = d.action === 'POSHOLD_TIME' ? d.p2 : d.p1;
  spd.value = cms >= 50 ? cms / 100 : '';
  const typ = el('select', 'typ');
  typ.setAttribute('aria-label', 'Waypoint type');
  Object.entries(WP_TYPES).forEach(([v, t]) => typ.append(new Option(t, v)));
  typ.value = d.action;
  const hold = el('input', 'hold'), holdU = el('span', '', 's');
  hold.type = 'number'; hold.min = '1'; hold.step = '1';
  hold.setAttribute('aria-label', 'Loiter time, seconds');
  hold.value = d.action === 'POSHOLD_TIME' ? d.p1 : 30;
  row2.append(spd, el('span', '', 'm/s'), typ, hold, holdU);
  const ins = el('div', 'wpins');
  const addBefore = el('button', 'ins'), addAfter = el('button', 'ins');
  addBefore.title = `Add a waypoint before ${i + 1}`; addAfter.title = `Add a waypoint after ${i + 1}`;
  addBefore.setAttribute('aria-label', addBefore.title); addAfter.setAttribute('aria-label', addAfter.title);
  addBefore.innerHTML = '<svg width="30" height="14" viewBox="0 0 30 14" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><path d="M2 7h6M5 4v6"/><path d="M12 7h10" stroke-dasharray="2 2"/><circle cx="25" cy="7" r="3.2" fill="currentColor" stroke="none"/></svg>';
  addAfter.innerHTML = '<svg width="30" height="14" viewBox="0 0 30 14" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><circle cx="5" cy="7" r="3.2" fill="currentColor" stroke="none"/><path d="M8 7h10" stroke-dasharray="2 2"/><path d="M22 7h6M25 4v6"/></svg>';
  // ‹ › at both ends: the popup of the waypoint before / after
  const arrow = (n, d) => {
    const b = el('button', 'go');
    b.title = n < 0 || n >= wps.length ? (n < 0 ? 'This is the first waypoint' : 'This is the last waypoint') : `Go to waypoint ${n + 1}`;
    b.setAttribute('aria-label', b.title);
    b.disabled = n < 0 || n >= wps.length;
    b.innerHTML = `<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${d}"/></svg>`;
    b.onclick = () => jump(n);
    return b;
  };
  ins.append(arrow(i - 1, 'M15 5l-7 7 7 7'), addBefore, addAfter, arrow(i + 1, 'M9 5l7 7-7 7'));
  // everything you can set sits under ▾: open when the popup opens, ▾ closes it
  const menu = el('div', 'wpmenu');
  menu.append(row2, ins);
  const wrap = el('div', 'wpwrap');
  wrap.append(box, menu);
  let timer = null, lastRaw = w.alt, dirtyAlt = false;
  const showRel = () => {
    const v = parseFloat(inp.value), c = isFinite(v) && !overHome ? wpClearance(wps, i, v) : undefined;
    rel.textContent = c === undefined ? '…' : c === null ? '?' : (c >= 0 ? '+' : '') + Math.round(c);
    rel.style.color = c === undefined || c === null ? '' : clrCol(c);
  };
  const send = () => {
    clearTimeout(timer);
    if (id !== documentId || !dirtyAlt) return;
    const v = parseFloat(inp.value);
    if (!isFinite(v) || (overHome ? absAlt(w) : !absAlt(w) && g === null)) {
      const error = 'enter a valid altitude and home elevation.';
      editErrors.set('alt/' + i, error);
      say('banner', `WP${i + 1}: ${error}`, '#b71c1c');
      return;
    }
    const raw = Math.round(overHome ? v : rawAlt(w, v)), was = lastRaw;
    dirtyAlt = false;
    editErrors.delete('alt/' + i);   // this value is the one that counts now
    if (raw === was) return;
    lastRaw = raw;
    editOp({ op: 'alt', index: i, alt: raw, alt_mode: $('mode').value }, null,
      () => { if (lastRaw === raw) { lastRaw = was; dirtyAlt = true; } });   // refused: still to be corrected
  };
  const soon = () => { dirtyAlt = true; showRel(); clearTimeout(timer); timer = setTimeout(send, 700); };
  const step = d => { inp.value = (parseFloat(inp.value) || 0) + d; soon(); };
  inp.addEventListener('input', soon);
  inp.addEventListener('keydown', e => { if (e.key === 'Enter') send(); });
  inp.addEventListener('wheel', e => { e.preventDefault(); step(e.deltaY < 0 ? 1 : -1); }, { passive: false });
  up.onclick = () => step(5);
  dn.onclick = () => step(-5);
  const setBody = () => ({ op: 'set', index: i, type: typ.value, speed: spd.value.trim(),
    hold: typ.value === 'POSHOLD_TIME' ? hold.value.trim() : '' });
  let lastSet = JSON.stringify(setBody()), t2 = null;
  const sendSet = () => {
    clearTimeout(t2);
    if (id !== documentId) return;
    const b = setBody(), key = JSON.stringify(b), was = lastSet;
    if (key === was) return;
    editErrors.delete('set/' + i);
    lastSet = key;
    editOp(b, null, () => { if (lastSet === key) lastSet = was; });   // refused: tried again when the box closes
  };
  const setSoon = () => { clearTimeout(t2); t2 = setTimeout(sendSet, 700); };
  [spd, hold].forEach(f => {
    f.addEventListener('input', setSoon);
    f.addEventListener('keydown', e => { if (e.key === 'Enter') sendSet(); });
  });
  spd.addEventListener('wheel', e => {
    e.preventDefault();
    spd.value = Math.max(0, (parseFloat(spd.value) || 0) + (e.deltaY < 0 ? 1 : -1)) || '';
    setSoon();
  }, { passive: false });
  hold.addEventListener('wheel', e => {
    e.preventDefault();
    hold.value = Math.max(1, (parseInt(hold.value) || 0) + (e.deltaY < 0 ? 5 : -5));
    setSoon();
  }, { passive: false });
  let pop = null;
  const showHold = () => { hold.hidden = holdU.hidden = typ.value !== 'POSHOLD_TIME'; if (pop) pop.update(); };
  typ.onchange = () => { showHold(); sendSet(); };
  showHold();
  del.onclick = () => {
    map.closePopup();
    if (NEW && editorWps().length < 2) { beginDocument(); mapEmpty = true; say('banner', ''); homeInfo(); updateEstimate(); return; }   // its only waypoint
    editOp({ op: 'delete', index: i, to_one: !!NEW });
  };
  // the new waypoint goes halfway along the leg (before the first: towards home;
  // after the last: a bit further on), same altitude; its popup opens to adjust it
  const insert = where => {
    const mid = (a, b) => ({ lat: (a.lat + b.lat) / 2, lon: (a.lon + b.lon) / 2 });
    const prev = i > 0 ? wps[i - 1] : M ? M.homePt : homeOverride, next = wps[i + 1];
    const far = (a, b) => a && map.distance([a.lat, a.lon], [b.lat, b.lon]) > 5;
    let p;
    if (where === 'before') p = far(prev, w) ? mid(prev, w) : null;
    else if (next) p = mid(w, next);
    else if (far(prev, w)) {
      const k = Math.min(0.5, 300 / map.distance([prev.lat, prev.lon], [w.lat, w.lon]));
      p = { lat: w.lat + (w.lat - prev.lat) * k, lon: w.lon + (w.lon - prev.lon) * k };
    }
    if (!p) p = { lat: w.lat + (where === 'before' ? -0.0005 : 0.0005), lon: w.lon };   // ~55 m
    send(); sendSet();   // typed values go in first
    map.closePopup();
    const n = where === 'before' ? i : i + 1;
    editOp({ op: 'insert', index: i, where, lat: p.lat, lon: p.lon },
      r => { if (wpMarkers[n]) wpPopup(r.wps, n, wpMarkers[n]); });
  };
  // The map slides so that the popup stays where it is on the screen: ‹ or › can be pressed again
  // without moving the mouse. Typed values go in first, so coming back shows them.
  const jump = async n => {
    const at = map.latLngToContainerPoint(mk.getLatLng());
    map.closePopup();
    await editChain;
    const now = editorWps(), to = wpMarkers[n];
    if (id !== documentId || !now[n] || !to) return;
    const by = map.latLngToContainerPoint(to.getLatLng()).subtract(at), size = map.getSize();
    wpPopup(now, n, to, true);
    map.panBy(by, { animate: Math.abs(by.x) < size.x && Math.abs(by.y) < size.y, duration: 0.25 });
  };
  addBefore.onclick = () => insert('before');
  addAfter.onclick = () => insert('after');
  showRel();
  // the route check comes back while the popup is open: new clearance. The ground at home is known
  // now (or the altitude mode changed): the same popup in the other unit, unless it is being used
  const refresh = () => {
    if ((!absAlt(w) && homeGround() === null) === overHome || wrap.contains(document.activeElement)) return showRel();
    map.closePopup();
    if (wpMarkers[i]) wpPopup(editorWps(), i, wpMarkers[i], true);
  };
  L.DomEvent.disableClickPropagation(wrap);
  L.DomEvent.disableScrollPropagation(wrap);
  pop = L.popup({ closeButton: false, className: 'wppopup', offset: [0, -6], autoPanPadding: [20, 20], autoPan: !jumped })
    .setLatLng(mk.getLatLng()).setContent(wrap).openOn(map);
  pop.options.autoPan = true;   // only not while the map slides there (jump)
  more.onclick = () => {
    menu.hidden = !menu.hidden;
    more.setAttribute('aria-expanded', String(!menu.hidden));
    more.classList.toggle('on', !menu.hidden);
    more.title = menu.hidden ? 'Settings' : 'Settings (click to close)';
    pop.update();
  };
  // set once it is open: opening it closed the one before, whose end clears them
  const flush = () => { send(); sendSet(); };
  wpPopupRefresh = refresh;
  flushPopup = flush;
  pop.once('remove', () => {   // this popup only: a roof popup closed meanwhile is another one
    if (flushPopup === flush) { wpPopupRefresh = null; flushPopup = null; }
    flush();
  });   // closing the popup keeps typed values
}
// ---- a mission from nothing: WP1 where the empty map is double-clicked (or right click > New
// mission here), NEW_ALT_M above the ground there. Its altitude in the file is above home, as usual:
// home is WP1, unless you set one on the map or the UAV reported where it armed.
const NEW_ALT_M = 100;
const placeKey = p => p.lat.toFixed(7) + ',' + p.lon.toFixed(7);
async function groundAt(p) {   // m ASL or null: city data or a downloaded area at once, else Earth Engine
  try { return (await request(`/api/ground_at?lat=${p.lat}&lon=${p.lon}`)).ground; } catch (e) { return null; }
}
async function newGround(home) {   // the ground at home of a mission not checked yet
  const mine = NEW, key = placeKey(home);
  if (mine.key === key) return;
  mine.key = key; mine.ground = null;
  const g = await groundAt(home);
  if (NEW !== mine || mine.key !== key) return;
  mine.ground = g;
  if (M) return;
  $('home').placeholder = g === null ? '?' : Math.round(g);
  if (wpPopupRefresh) wpPopupRefresh();
}
function newMission(ll) {
  const id = beginDocument(), at = { lat: ll.lat, lon: ll.lng };
  $('file').value = ''; $('saved').value = '';
  missionMenu(null);
  homeOverride = homeOverride || uavHome();
  say('banner', 'New mission…');
  updateEstimate();
  NEW = { key: null, ground: null };
  const mine = NEW, asl = $('mode').value === 'asl', home = homeOverride, away = home && map.distance([at.lat, at.lon], [home.lat, home.lon]) > 1;
  return mine.placed = (async () => {
    const ground = newGround(home || at);
    let alt = NEW_ALT_M;
    if (asl || away) {   // the number in the file depends on the ground: wait for it
      const [g] = await Promise.all([groundAt(at), ground]);
      if (id !== documentId) return;
      if (asl && g === null) {
        NEW = null; mapEmpty = true; homeInfo();
        return say('banner', 'The ground height here is not known, so WP1 cannot get an altitude above sea level. Choose "Relative to home" in the panel and try again.', '#b71c1c');
      }
      if (asl) alt += g;
      else if (g !== null && mine.ground !== null) alt += g - mine.ground;
    } else await Promise.race([ground, new Promise(r => setTimeout(r, 300))]);   // known at once where the data is on this computer
    if (id !== documentId) return;
    await editOp({ op: 'new', lat: at.lat, lon: at.lon, alt: Math.round(alt), alt_mode: asl ? 'asl' : 'rel' },
      () => wpPopup(EDIT.wps, 0, wpMarkers[0]), () => { NEW = null; mapEmpty = true; });
  })();
}
// its waypoints and the line between them, until the first route check is in
function drawDraft() {
  if (!NEW || !EDIT) return;
  if (wpDragging) { renderAfterDrag = true; return; }
  const line = EDIT.wps.map(w => [w.lat, w.lon]), home = homeOverride || EDIT.wps[0];
  routeLayer.clearLayers();
  if (line.length > 1) {
    L.polyline(line, { color: '#000', weight: 4, opacity: .6, interactive: false }).addTo(routeLayer);
    L.polyline(line, UNCHECKED).addTo(routeLayer);
  }
  drawWps(EDIT.wps);
  homeMark(home).addTo(routeLayer);
  homeInfo();
  newGround(home);
  if (wpPopupRefresh) wpPopupRefresh();
}
// the next waypoint goes here; on the empty map: the first one of a new mission
async function addHere(ll) {
  ll = ll.wrap();
  if (mapEmpty) return newMission(ll);
  const id = documentId;
  if (NEW && !M && !EDIT) await NEW.placed;   // WP1 is still on its way
  if (id === documentId && (M || EDIT)) return editOp({ op: 'add', lat: ll.lat, lon: ll.lng });
}
map.on('dblclick', e => {
  lastMapClick = performance.now();   // the clicks of this double click make no roof popup
  if (!picking && !chosen) addHere(e.latlng);
  chosen = false;
});
// the second click of a double click on a line of the menu lands on the map: it must not add one more waypoint
let chosen = false;
map.on('click', e => { if (e.originalEvent.detail < 2) chosen = false; });
// ---- right click on the map: a small menu at that point; middle click: the target goes there ----
// (the other way round until 0.588; the left button only drags, shows the roof height and adds by double click)
map.on('contextmenu', e => {
  if (e.originalEvent) e.originalEvent.preventDefault();   // not the browser's own menu
  if (!areaDrawing) openMapMenu(e.containerPoint.x, e.containerPoint.y);
});
const MENU_ICON = {
  wp: '<circle cx="9" cy="14" r="5" fill="currentColor" stroke="none"/><path d="M18 3v8M14 7h8"/>',
  home: '<path d="M3 12l9-8 9 8M6 10v10h12V10"/>',
  target: '<circle cx="12" cy="12" r="6"/><path d="M12 2v7M12 15v7M2 12h7M15 12h7"/>',
};
function closeMapMenu() { $('mapmenu').hidden = $('mapspot').hidden = true; }
function openMapMenu(x, y) {   // pixels in the map
  const ll = map.containerPointToLatLng([x, y]).wrap(), open = !!(M || EDIT || NEW), box = $('mapmenu'), spot = $('mapspot');
  const fresh = () => {
    if (flushPopup) flushPopup();   // a value still being typed is a change too
    if ((unsaved || TRACE.editsPending) && !confirm('Start a new mission here? The open one has changes that are not saved.')) return;
    newMission(ll);
  };
  const rows = [open ? ['wp', `Add waypoint ${editorWps().length + 1} here`, () => addHere(ll)] : ['wp', 'New mission here', fresh],
    ['home', 'Home here', () => setHomeAt(ll)], ['target', 'Target here', () => setTarget({ lat: ll.lat, lon: ll.lng })]];
  if (open) rows.push(['wp', 'New mission here', fresh]);
  box.replaceChildren(...rows.map(([icon, text, act], k) => {
    const b = document.createElement('button');
    b.setAttribute('role', 'menuitem');
    b.className = icon + (k === 3 ? ' apart' : '');
    b.innerHTML = `<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${MENU_ICON[icon]}</svg>`;
    b.append(text);
    b.onclick = () => { closeMapMenu(); chosen = true; act(); };
    return b;
  }));
  stopMapTip();
  box.hidden = spot.hidden = false;
  spot.style.left = x + 'px'; spot.style.top = y + 'px';
  const size = map.getSize(), w = box.offsetWidth, h = box.offsetHeight;
  box.style.left = Math.max(4, x + 10 + w > size.x - 4 ? x - 10 - w : x + 10) + 'px';
  box.style.top = Math.max(4, Math.min(y - 8, size.y - h - 4)) + 'px';
  box.firstChild.focus({ preventScroll: true });
}
$('mapmenu').onkeydown = e => {
  const all = [...$('mapmenu').children], step = { ArrowDown: 1, ArrowUp: -1 }[e.key];
  if (step) { e.preventDefault(); all[(all.indexOf(document.activeElement) + step + all.length) % all.length].focus(); }
};
document.addEventListener('keydown', e => {
  if (e.key === 'Escape' && !$('mapmenu').hidden) { e.stopPropagation(); closeMapMenu(); }
}, true);
document.addEventListener('pointerdown', e => {
  if ($('mapmenu').hidden || $('mapmenu').contains(e.target)) return;
  closeMapMenu();
  pickedAt = performance.now();   // this click only closes the menu: no roof popup
}, true);
map.on('movestart zoomstart resize', closeMapMenu);
window.addEventListener('blur', closeMapMenu);
// middle button: on release, and only where it was pressed: dragging with it still moves the map
let middleAt = null;
$('map').addEventListener('mousedown', e => {
  if (e.button !== 1) return;
  const other = e.target.closest('.leaflet-control, .leaflet-popup');   // zoom bar, links, the waypoint popup
  middleAt = other || areaDrawing ? null : { x: e.clientX, y: e.clientY };
  if (!other) e.preventDefault();   // no scrolling with the mouse (Windows)
}, true);
$('map').addEventListener('mouseup', e => {
  if (e.button !== 1) return;
  const p = middleAt;
  middleAt = null;
  if (!p || Math.hypot(e.clientX - p.x, e.clientY - p.y) > 3) return;
  const r = $('map').getBoundingClientRect();
  const ll = map.containerPointToLatLng([e.clientX - r.left, e.clientY - r.top]);
  setTarget({ lat: ll.lat, lon: ll.lng });
}, true);
$('map').addEventListener('auxclick', e => {   // no paste (Linux)
  if (e.button === 1 && !e.target.closest('.leaflet-control, .leaflet-popup')) e.preventDefault();
}, true);
$('savemission').onclick = async () => {
  const text = $('text').value;
  if (!text.trim()) return say('banner', 'Nothing to save: load a mission first', '#b71c1c');
  if (tooShort()) return say('banner', 'Not saved: a route needs at least 2 waypoints. Double-click the map to add WP2.', '#b71c1c');
  trace('save_start', { edits_pending: TRACE.editsPending });
  const id = documentId;
  if (!await finishEdits(id, 'press Save')) return;
  const revision = editChain, mode = $('mode').value;
  try {
    const r = await postJson('/api/mission_export', { mission: $('text').value, mission_no: missionNo, alt_mode: mode,
      home_ground: M || NEW ? homeGround() : null, home: M ? M.homePt : NEW ? homeOverride : null });
    if (id !== documentId) return;
    if (revision !== editChain || mode !== $('mode').value) return say('banner', 'Mission changed during export. Save again.', '#b71c1c');
    unsaved = false;
    let name = (missionName || 'mission.mission').replace(/\.(xml|txt)$/i, '');
    if (!/\.mission$/i.test(name)) name += '.mission';
    const a = document.createElement('a');
    a.href = URL.createObjectURL(new Blob([r.mission], { type: 'application/xml' }));
    a.download = name;
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 10000);
    trace('save_done', { name, mode: r.mode, problems: r.problems.length });
    const how = { asl: 'm ASL', relative: 'relative to home', keep: 'as in the file' }[r.mode] || r.mode;
    say('banner', `Saved ${name} · altitudes ${how}` + (r.problems.length ? ' · check: ' + r.problems.join('; ') : ''),
      r.problems.length ? '#e65100' : '#1b5e20');
  } catch (e) {
    const how = NEW && !M && homeGround() === null ? '. Type it in "Home m ASL" and save again.' : '';   // not checked yet
    if (id === documentId) say('banner', 'Not saved: ' + e.message + how, '#b71c1c');
  }
};

// Poll the local overlay. Provider requests are scheduled by the server.
// The aircraft button (above the theme button) switches it on and off for every tab:
// the server saves config.ini [adsb] enabled and stops asking adsb.fi while it is off.
let adsbTimer = null, adsbRound = 0, adsbActive = false;
function adsbButton(data) {
    const btn = $('adsbbtn');
    if (!data) { btn.hidden = true; return; }
    adsbActive = !!data.active;
    btn.hidden = false;
    btn.classList.toggle('on', adsbActive);
    const where = data.airport && data.airport.code ? ` around ${data.airport.code}` : '';
    btn.title = adsbActive ? `Aircraft${where} (ADS-B): on. Click to hide them.`
                           : `Aircraft${where} (ADS-B): off. Click to show them.`;
}
async function adsbOverlayLoop() {
    clearTimeout(adsbTimer);
    const round = ++adsbRound;   // a newer call (button click) replaces this one
    let delay = 1000;
    const requestedAt = performance.now();
    try {
        const response = await fetch("/api/adsb", {
            cache: "no-store",
            signal: AbortSignal.timeout(3000)
        });
        if (!response.ok) throw new Error(`HTTP ${response.status}`);

        const data = await response.json();
        if (round !== adsbRound) return;
        const live = data.live === true || data.source === "adsb.fi";
        if (!live && !(data.source === "simulation" && data.demo)) {
            ADSB.clear();
            adsbButton(null);
            return;
        }
        adsbButton(data);
        ADSB.init(map);
        // Local request time bounds when the server measured the remaining lifetime.
        ADSB.render(data, requestedAt);
        const refresh = Number(data.settings.refresh_ms);
        if (Number.isFinite(refresh) && refresh > 0) {
            delay = Math.max(adsbActive ? 250 : 2000, Math.min(refresh, 60000));   // off: only to see another tab switch it on
        }
    } catch (error) {
        if (round !== adsbRound) return;
        ADSB.clear();
    }
    adsbTimer = setTimeout(adsbOverlayLoop, delay);
}
$('adsbbtn').onclick = async () => {
    const btn = $('adsbbtn');
    btn.disabled = true;
    try {
        const response = await fetch("/api/adsb", {
            method: "POST", headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ enabled: !adsbActive })
        });
        const r = await response.json();
        if (!response.ok) throw new Error(r.error || `HTTP ${response.status}`);
    } catch (e) {
        say('banner', 'Aircraft on/off not saved: ' + e.message, '#b71c1c');
    } finally {
        btn.disabled = false;
    }
    adsbOverlayLoop();
};

if (window.ADSB) adsbOverlayLoop();

// config.ini at the bottom of the panel: see and edit the settings; most are used at once
let cfgMtime = null, cfgWas = null;   // cfgWas: the text as loaded or saved
async function cfgLoad() {
  try {
    const r = await request('/api/config');
    $('cfgtext').value = r.text; cfgWas = $('cfgtext').value; cfgMtime = r.mtime;
    $('cfgstat').textContent = '';
  } catch (e) { $('cfgstat').textContent = 'not loaded: ' + e.message; }
}
$('cfgreload').onclick = cfgLoad;
$('cfgsave').onclick = async () => {
  const text = $('cfgtext').value;
  $('cfgstat').textContent = 'saving…';
  try {
    const r = await postJson('/api/config', { text, mtime: cfgMtime });
    cfgMtime = r.mtime; cfgWas = text;
    $('cfgstat').textContent = 'saved';
  } catch (e) { $('cfgstat').textContent = 'not saved: ' + e.message; }
};
// opened: the file as it is now (other settings are saved in it too), unless something typed is not saved yet
$('cfgbox').addEventListener('toggle', () => { if ($('cfgbox').open && $('cfgtext').value === cfgWas) cfgLoad(); });
cfgLoad();

// ---- the standalone window (lib/window_app.py, 0.602): the mission on this page and its settings are sent to uavmap
// when they change, so the window shows them a moment later. Its "Plan in browser" opens this page with #window:
// what it shows is opened here.
function shareView() { clearTimeout(viewTimer); viewTimer = setTimeout(sendView, 400); }
function viewNow() {
  const v = {}, h = M?.homePt, alt = parseFloat($('home').value);
  if (target || targetSet) v.target = target;
  if (!M || !$('text').value.trim()) return v;
  const own = h && !['WP1', 'mission file'].includes(h.src);
  v.mission = { mission: $('text').value, name: missionName || '', preset: $('presetSel').value, home: own ? { lat: h.lat, lon: h.lon, src: h.src } : null,
    mission_no: missionNo, mine: !!mapHome && homeOverride === mapHome, draft: viewDraft };
  return { ...v, margin: parseFloat($('clr').value) || 0, radio: $('radio').selectedIndex, source: source(), alt_mode: $('mode').value, home_alt: isFinite(alt) ? alt : null };
}
async function sendView() {
  const v = viewNow(), text = JSON.stringify(v);
  if (text === viewSent || !Object.keys(v).length) return;
  viewSent = text;
  try { await postJson('/api/view', v); } catch (e) { viewSent = ''; }   // uavmap is away: with the next change
}
async function openView() {
  const v = (await request('/api/window?rev=-1')).view, m = v?.mission;
  if (!m?.mission) return;
  beginDocument();
  $('text').value = m.mission; missionName = m.name || null; missionNo = m.mission_no || 1;
  if (isFinite(v.margin)) $('clr').value = v.margin;
  if (RADIOS[v.radio]) $('radio').selectedIndex = v.radio;
  if (['city', 'ob', 'max'].includes(v.source)) $('src').value = v.source;
  if (['auto', 'rel', 'asl'].includes(v.alt_mode)) $('mode').value = v.alt_mode;
  if (m.home) { homeOverride = { ...m.home, alt: v.home_alt ?? null }; if (m.mine) mapHome = homeOverride; }
  if (v.target) setTarget(v.target);
  checkHint();
  analyze(false);
}
if (location.hash === '#window') {
  history.replaceState(null, '', location.pathname);
  openView().catch(e => say('banner', 'The mission of the window could not be opened: ' + e.message, '#b71c1c'));
}
