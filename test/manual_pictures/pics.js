const { chromium } = require('/opt/npm-tools/node_modules/playwright'); const { spawn } = require('child_process');
const OUT = process.argv[2];
const badge = `window.badge = (n, el, dx, dy, c) => { const r = el.getBoundingClientRect(), b = document.createElement('div'); b.className = 'mybadge'; b.textContent = n;
  b.style.cssText = 'position:fixed;z-index:9999;display:flex;align-items:center;justify-content:center;border-radius:50%;box-sizing:border-box;' + (c === 'o' ? 'width:26px;height:26px;background:#ea580c;color:#fff;border:2px solid #fff;font:bold 13px system-ui' : 'width:32px;height:32px;background:#ffeb3b;color:#000;border:2px solid #000;font:bold 16px system-ui');
  b.style.left = (dx < 0 ? r.right + dx : r.left + dx) + 'px'; b.style.top = r.top + dy + 'px'; document.body.appendChild(b); };`;
(async () => {
  const b = await chromium.launch(), big = await b.newPage({ viewport: { width: 1440, height: 880 } });
  const prep = async p => { await p.addInitScript(() => localStorage.setItem('uavmap-bg', 'black')); await p.goto('http://127.0.0.1:8773/'); await p.addStyleTag({ content: '#fake{display:none!important}' }); await p.waitForTimeout(1200); await p.setInputFiles('#file', 'example.mission'); await p.waitForTimeout(2500); await p.evaluate(badge); };
  await prep(big); await big.evaluate(() => map.setView([-34.6143, -58.4545], 15, { animate: false }));
  const fly = spawn('/home/claude/venv/bin/python', ['/home/claude/uavmap/test/fake_flight.py', '--mission', 'example.mission', '--port', '14561', '--arm-away', '0', '--fast', '4', '--ground', '20', '--cruise', '60', '--max', '60'], { stdio: 'ignore' });
  await big.waitForTimeout(40000); await big.waitForTimeout(3000);
  for (let i = 0; i < 60; i++) { const t = await big.evaluate(() => document.querySelector('#nextwp .wp')?.textContent || ''); if (/WP3/.test(t)) break; await big.waitForTimeout(500); }
  await big.waitForTimeout(2500);
  await big.evaluate(() => { const q = s => document.querySelector(s); document.querySelector('aside').scrollTop = 0;
    badge(1, q('#file'), -42, -4); badge(2, q('#banner'), -40, 2); badge(3, q('#map'), 560, 260); badge(4, q('#chart'), 46, 170); badge(5, q('#nextwp'), 262, 22); badge(6, q('#tpanel'), -330, 24); badge(8, q('#savemission'), -40, 0);
    const t = q('#telbox > summary'); t.scrollIntoView({ block: 'nearest' }); });
  console.log('telemetry box visible at', await big.evaluate(() => Math.round(document.querySelector('#telbox').getBoundingClientRect().top)));
  await big.screenshot({ path: OUT + '/screen_try.png' }); 
  const p = await b.newPage({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 2 }); fly.kill(); await prep(p);
  await p.evaluate(() => { document.querySelectorAll('aside details').forEach(d => { d.open = true; }); document.querySelector('#cfgtext').style.height = '130px'; document.getElementById('savebar').style.position = 'static'; });
  await p.waitForTimeout(400); const H = await p.evaluate(() => document.querySelector('aside').scrollHeight); await p.setViewportSize({ width: 1440, height: H + 10 }); await p.waitForTimeout(800);
  const cut = await p.evaluate(() => Math.round(document.querySelector('#telbox').getBoundingClientRect().top - 4));
  await p.evaluate(() => { const q = s => document.querySelector(s), o = (n, s, dy = -1) => badge(n, q(s), -22, dy, 'o'); const row = id => '#' + id;
    o(1, '#file'); o(2, '#banner', 3); badge(3, q('#sethome').parentNode, -22, 0, 'o'); badge(4, q('#home').closest('.row'), -22, -1, 'o'); o(5, '#mode'); badge(6, q('#clr').closest('.row'), -22, -1, 'o'); o(7, '#src'); o(8, '#radio'); o(9, '#presetSel');
    o(10, '#telsrc'); o(11, '#homerule'); badge(12, q('#vidbtn').parentNode, -22, 0, 'o'); o(13, '#maplayers'); badge(14, q('#bldimp').parentNode, -22, 0, 'o'); badge(15, q('#areamission').parentNode, -22, 0, 'o'); o(16, '#cfgtext', 4); o(17, '#savemission', 3); badge(18, q('#hide'), -62, 2, 'o'); });
  await p.screenshot({ path: OUT + '/panel-1.png', clip: { x: 0, y: 0, width: 320, height: cut } }); await p.screenshot({ path: OUT + '/panel-2.png', clip: { x: 0, y: cut, width: 320, height: H - cut } });
  console.log('cut', cut, 'of', H); await b.close();
})();
