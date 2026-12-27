// The manual's pictures: manuals/img/screen.png, panel-1.png, panel-2.png, waypoint.png. How (folder names are examples):
//   1. made-up city and mission: see make_city.py (city.geojson imported into the data folder /tmp/pics/data)
//   2. in that data folder's config.ini: [telemetry] udp_port = 14561, [adsb] enabled = no
//   3. the app, in its own data folder, radio over WiFi, no Earth Engine:
//        UAVMAP_DATA=/tmp/pics/data ~/uavmap/.venv/bin/python ~/uavmap/app.py --fake-obstacles --source udp --port 8773
//   4. cd /tmp/pics && node ~/uavmap/test/manual_pictures/pics.js [OUT folder, default manuals/img] [example.mission]
// It starts test/fake_flight.py itself (to UDP port 14561), with the Python of .venv if there is one, else python3 (or $PYTHON).
let chromium; try { ({ chromium } = require('playwright')); } catch (e) { ({ chromium } = require('/opt/npm-tools/node_modules/playwright')); }
const { spawn } = require('child_process'), fs = require('fs'), path = require('path');
const REPO = path.resolve(__dirname, '..', '..'), OUT = path.resolve(process.argv[2] || path.join(REPO, 'manuals', 'img'));
const MISSION = path.resolve(process.argv[3] || 'example.mission'), URL = 'http://127.0.0.1:' + (process.env.PORT || 8773) + '/';
const PY = process.env.PYTHON || (fs.existsSync(path.join(REPO, '.venv/bin/python')) ? path.join(REPO, '.venv/bin/python') : 'python3');
const badge = `window.badge = (n, el, dx, dy, c) => { const r = el.getBoundingClientRect(), b = document.createElement('div'); b.className = 'mybadge'; b.textContent = n;
  b.style.cssText = 'position:fixed;z-index:9999;display:flex;align-items:center;justify-content:center;border-radius:50%;box-sizing:border-box;' + (c === 'o' ? 'width:26px;height:26px;background:#ea580c;color:#fff;border:2px solid #fff;font:bold 13px system-ui' : 'width:32px;height:32px;background:#ffeb3b;color:#000;border:2px solid #000;font:bold 16px system-ui');
  b.style.left = (dx < 0 ? r.right + dx : r.left + dx) + 'px'; b.style.top = r.top + dy + 'px'; document.body.appendChild(b); };`;
(async () => {
  const b = await chromium.launch(), big = await b.newPage({ viewport: { width: 1440, height: 880 } });
  const prep = async p => { await p.addInitScript(() => localStorage.setItem('uavmap-bg', 'black')); await p.goto(URL); await p.addStyleTag({ content: '#fake{display:none!important}' }); await p.waitForTimeout(1200); await p.setInputFiles('#file', MISSION); await p.waitForTimeout(2500); await p.evaluate(badge); };
  await prep(big); await big.evaluate(() => map.setView([34.9857, -39.9645], 15, { animate: false }));
  const fly = spawn(PY, [path.join(REPO, 'test', 'fake_flight.py'), '--mission', MISSION, '--port', '14561', '--arm-away', '0', '--fast', '4', '--ground', '20', '--cruise', '60', '--max', '60'], { stdio: 'ignore' });
  await big.waitForTimeout(43000);
  for (let i = 0; i < 60; i++) { const t = await big.evaluate(() => document.querySelector('#nextwp .wp')?.textContent || ''); if (/WP3/.test(t)) break; await big.waitForTimeout(500); }
  await big.waitForTimeout(2500);
  // fold the sections between the result and Telemetry, so that badge 7 shows (a folded section shows its main value)
  await big.evaluate(() => { for (const id of ['sec-report', 'sec-home', 'sec-check']) document.getElementById(id).open = false; document.querySelector('aside').scrollTop = 0; });
  await big.waitForTimeout(400);
  await big.evaluate(() => { const q = s => document.querySelector(s);
    badge(1, q('#file'), -42, -4); badge(2, q('#banner'), -40, 2); badge(3, q('#map'), 560, 260); badge(4, q('#chart'), 89, 78); badge(5, q('#nextwp'), 262, 22); badge(6, q('#tpanel'), -330, 24);
    badge(7, q('#telbox > summary'), -40, -4); badge(8, q('#savemission'), -40, 0); });
  console.log('telemetry box at', await big.evaluate(() => Math.round(document.querySelector('#telbox').getBoundingClientRect().top)));
  await big.screenshot({ path: OUT + '/screen.png' }); fly.kill();
  const p = await b.newPage({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 2 }); await prep(p);
  await p.evaluate(() => { document.querySelectorAll('aside details').forEach(d => { d.open = true; }); document.querySelector('#cfgtext').style.height = '130px'; document.getElementById('savebar').style.position = 'static'; });
  await p.waitForTimeout(400); const H = await p.evaluate(() => document.querySelector('aside').scrollHeight); await p.setViewportSize({ width: 1440, height: H + 10 }); await p.waitForTimeout(800);
  const cut = await p.evaluate(() => Math.round(document.querySelector('#telbox').getBoundingClientRect().top - 4));
  await p.evaluate(() => { const q = s => document.querySelector(s), o = (n, s, dy = -1) => badge(n, q(s), -22, dy, 'o');
    o(1, '#file'); o(2, '#banner', 3); badge(3, q('#sethome').parentNode, -22, 0, 'o'); badge(4, q('#home').closest('.row'), -22, -1, 'o'); o(5, '#mode'); badge(6, q('#clr').closest('.row'), -22, -1, 'o'); o(7, '#src'); o(8, '#radio'); o(9, '#presetSel');
    o(10, '#telsrc'); o(11, '#homerule'); badge(12, q('#vidbtn').parentNode, -22, 0, 'o'); o(13, '#maplayers'); badge(14, q('#bldimp').parentNode, -22, 0, 'o'); badge(15, q('#areamission').parentNode, -22, 0, 'o'); o(16, '#cfgtext', 4); o(17, '#savemission', 3); badge(18, q('#hide'), -62, 2, 'o'); });
  await p.screenshot({ path: OUT + '/panel-1.png', clip: { x: 0, y: 0, width: 320, height: cut } }); await p.screenshot({ path: OUT + '/panel-2.png', clip: { x: 0, y: cut, width: 320, height: H - cut } });
  const w = await b.newPage({ viewport: { width: 1440, height: 880 }, deviceScaleFactor: 2 }); await prep(w);   // the waypoint box, on waypoint 2
  await w.evaluate(() => { for (const id of ['nextwp', 'osd', 'tpanel']) document.getElementById(id).style.visibility = 'hidden'; map.setView([M.wps[1].lat, M.wps[1].lon], 16, { animate: false }); }); await w.waitForTimeout(1500);
  const m = await w.evaluate(() => { const r = map.getContainer().getBoundingClientRect(), q = map.latLngToContainerPoint([M.wps[1].lat, M.wps[1].lon]); return [r.left + q.x, r.top + q.y]; });
  await w.mouse.click(...m); await w.waitForSelector('.leaflet-popup-content-wrapper'); await w.mouse.move(m[0], m[1] + 150); await w.waitForTimeout(900);
  const c = await w.evaluate(() => { const r = document.querySelector('.leaflet-popup-content-wrapper').getBoundingClientRect(); return { x: r.left - 30, y: r.top - 14, width: 305, height: 146 }; });
  await w.screenshot({ path: OUT + '/waypoint.png', clip: c });
  console.log('cut', cut, 'of', H); await b.close();
})();
