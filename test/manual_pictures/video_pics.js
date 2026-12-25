// The manual's pictures of the FPV video: manuals/img/video-panel.png and video-settings.png. How (folder names are examples):
//   1. a data folder of its own, /tmp/pics/video, with this config.ini:
//        [telemetry]
//        udp_port = 14562
//        [adsb]
//        enabled = no
//        [video]
//        program = /home/YOU/uavmap/test/fake_video.py
//   2. the app:  UAVMAP_DATA=/tmp/pics/video ~/uavmap/.venv/bin/python ~/uavmap/app.py --fake-obstacles --source udp --port 8774
//   3. cd /tmp/pics && node ~/uavmap/test/manual_pictures/video_pics.js [OUT folder, default manuals/img] [example.mission]
// It starts test/fake_flight.py itself, with the Python of .venv if there is one, else python3 (or $PYTHON).
let chromium; try { ({ chromium } = require('playwright')); } catch (e) { ({ chromium } = require('/opt/npm-tools/node_modules/playwright')); }
const { spawn } = require('child_process'), fs = require('fs'), path = require('path');
const REPO = path.resolve(__dirname, '..', '..'), OUT = path.resolve(process.argv[2] || path.join(REPO, 'manuals', 'img'));
const MISSION = path.resolve(process.argv[3] || 'example.mission'), URL = 'http://127.0.0.1:' + (process.env.PORT || 8774) + '/';
const PY = process.env.PYTHON || (fs.existsSync(path.join(REPO, '.venv/bin/python')) ? path.join(REPO, '.venv/bin/python') : 'python3');
(async () => {
  const b = await chromium.launch(), p = await b.newPage({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 2 });
  await p.addInitScript(() => localStorage.setItem('uavmap-bg', 'black'));
  await p.goto(URL); await p.waitForTimeout(1500);
  const fly = spawn(PY, [path.join(REPO, 'test', 'fake_flight.py'), '--mission', MISSION, '--port', '14562', '--arm-away', '0', '--fast', '4', '--ground', '20', '--cruise', '60', '--max', '60'], { stdio: 'ignore' });
  await p.waitForTimeout(18000);
  await p.click('#tpanel button.vid'); await p.waitForTimeout(3500);   // the made-up picture is strong in its first seconds
  await p.locator('#tpanel').screenshot({ path: OUT + '/video-panel.png' });
  await p.click('#vidbtn'); await p.waitForTimeout(1500);
  await p.evaluate(() => { document.getElementById('vp_program').value = 'build/desktop/kp_live'; });   // not the made-up one's path
  await p.locator('#vidpop').screenshot({ path: OUT + '/video-settings.png' });
  await p.click('#tpanel button.vid'); await p.waitForTimeout(500);
  fly.kill(); await b.close();
})();
