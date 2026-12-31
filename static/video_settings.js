// FPV video receiver settings (config.ini [video], video_feed.py): a popup beside the left panel, opened with
// "Video receiver…" in the Telemetry section. Saved with Save; the receiver uses them at its next start
// ("Save and restart" when it runs). The Stats box is saved and shown or hidden as soon as it is ticked (stats()). Start / Stop here does what the panel's camera button does.
(() => {
  const btn = document.getElementById('vidbtn'), pop = document.getElementById('vidpop');
  if (!btn || !pop) return;
  const $v = id => pop.querySelector('#' + id);
  // [key, label, kind, extra]: kinds num (min, max, step), yesno, choice (options), text
  const FIELDS = [
    ['h', 'Receiver'],
    ['channel_mhz', 'Channel (MHz)', 'num', [4900, 6100, 1], 'The frequency of the drone\'s video transmitter: 5865 = band A channel 1'],
    ['quality', 'Quality', 'choice', [['max', '40 MS/s (sharpest, USB 3)'], ['full', '20 MS/s'], ['low', '10 MS/s (half the CPU)'], ['lowest', '5 MS/s (black and white, least CPU)'], ['sound', 'Sound only (no picture)']],
      'MS/s = million samples a second: how finely the card samples the signal. More = a sharper picture and more CPU. 40: only on USB 3, kp_live goes back to 20 if it cannot keep up. 5: black and white only, may give a black screen. Sound only: the sound of the drone\'s video transmitter and no picture at all, for about the CPU of 10 MS/s'],
    ['colour', 'Colour', 'yesno', null, 'Off = black and white: less CPU, a quarter of the data to the page'],
    ['comb_filter', 'Colour stripe filter', 'yesno', null, 'Removes false colours on small text and crawling dots on edges (comb filter). In colour: a lot of CPU'],
    ['light_decoder', 'Fast decoder', 'yesno', null, 'Less CPU, but the picture breaks up sooner when the signal is weak (KP_LITE)'],
    ['dc_repair', 'Level fix', 'yesno', null, 'Keeps the picture brightness steady (DC repair). Off = less CPU, a slightly worse picture'],
    ['antennas', 'Antennas', 'choice', [['1', '1'], ['2', '2 combined']], 'Both antennas of the card combined: a steadier picture, more CPU'],
    ['sound', 'Sound', 'yesno', null, 'Plays the sound of the drone\'s video transmitter (one with a microphone) on this computer\'s speakers. Only at 20 or 40 MS/s (Quality), a little more CPU. The terminal says whether the transmitter sends any. Louder or quieter: the computer\'s own volume'],
    ['h', 'Picture'],
    ['picture_size', 'Resolution', 'size', null, 'PAL 720x576, NTSC 720x484 (as the camera sends it)'],
    ['picture_every', 'Receiver FPS', 'choice', [1, 2, 3, 4, 5, 6, 7, 8, 9, 10].map(n => [String(n), '']),
      'Pictures a second kp_live sends to uavmap. kp_live still decodes them all; the ones left out are never copied, sent or drawn, so fewer = less CPU for uavmap and the browser. Shown for the camera (PAL 50, NTSC 60 a second)'],
    ['max_fps', 'Panel FPS limit', 'num', [1, 60, 1], 'The most pictures a second uavmap passes on to the panel (a newer one replaces one not yet shown). Less work for the browser only. Above the Receiver FPS it changes nothing'],
    ['page_size', 'Size', 'choice', [['half', 'half (less CPU)'], ['full', 'full (sharper)']], 'Size of the picture in the panel. half: a quarter of the data and of the browser\'s work, enough for the panel. full: sharper in a big window'],
    ['stats', 'Stats box', 'yesno', null, 'In the video window, top left: FPS (pictures a second), LAT (delay in the receiver), CPU (how busy the demodulator is) and DROP (data thrown away since the start: USB / decoder)'],
    ['h', 'Program'],
    ['enabled', 'Camera button', 'choice', [['auto', 'when kp_live is found'], ['yes', 'always'], ['no', 'never']], 'The camera button at the top of the flight panel'],
    ['kepyur_folder', 'Kepyur folder', 'text', null, 'kp_live runs in this folder'],
    ['program', 'Program', 'text', null, 'kp_live, inside the Kepyur folder or a full path. Windows: the kp_live that comes with uavmap is used when this one is not there'],
    ['extra_options', 'Extra options', 'text', null, 'More kp_live options, as in a terminal (like --gain 15)'],
    ['switch_usb3', 'Force USB 3', 'yesno', null, 'Before starting, switch the card to USB 3 if it came up on USB 2 (Linux; on Windows kp_live does it)'],
    ['raw_io', 'Fast USB reads', 'yesno', null, 'Windows: kp_live.exe reads the card with WinUSB RAW_IO (may take less CPU; not yet tried with the card)'],
  ];
  // with Quality = Sound only these do not count: not shown
  const PICTURE = ['colour', 'comb_filter', 'light_decoder', 'dc_repair', 'sound', 'Picture', 'picture_size', 'picture_every', 'max_fps', 'page_size', 'stats'];
  const esc = t => String(t).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  function form() {
    let h = '<div class="vphead"><b>Video receiver</b><button type="button" id="vpx" title="Close (Esc)">✕</button></div>'
      + '<div id="vpstate" class="vpstate"></div><div class="vpgrid">';
    for (const [key, label, kind, extra, tip] of FIELDS) {
      if (key === 'h') { h += `<div class="vph" id="vph_${label}">${label}</div>`; continue; }
      const t = tip ? ` data-tip="${key}"` : '';
      let input;
      if (kind === 'num') input = `<input type="number" id="vp_${key}" min="${extra[0]}" max="${extra[1]}" step="${extra[2]}">`;
      else if (kind === 'yesno') input = `<input type="checkbox" id="vp_${key}">`;
      else if (kind === 'choice') input = `<select id="vp_${key}">${extra.map(([v, l]) => `<option value="${v}">${esc(l)}</option>`).join('')}</select>`;
      else if (kind === 'size') input = `<input id="vp_${key}" list="vpsizes" size="9"><datalist id="vpsizes"><option value="720x576">PAL</option><option value="720x484">NTSC</option></datalist>`;
      else input = `<input id="vp_${key}" spellcheck="false">`;
      h += `<label for="vp_${key}" id="vpl_${key}"${t}>${label}</label><div id="vpc_${key}"${t}>${input}</div>`;
    }
    h += '</div><div id="vpmsg" class="vpmsg"></div><div class="vpbtns"><button type="button" id="vpsave">Save</button>'
      + '<button type="button" id="vprestart">Save and restart</button><button type="button" id="vprun"></button></div>'
      + '<div class="vpnote">Saved in config.ini [video]. The receiver uses them at its next start; the Stats box changes at once.</div>';
    pop.innerHTML = h;
    for (const el of pop.querySelectorAll('[data-tip]')) {
      el.addEventListener('mouseenter', () => tipShow(el.dataset.tip, el));
      el.addEventListener('mouseleave', tipHide);
      el.addEventListener('focusin', () => tipShow(el.dataset.tip, el));
      el.addEventListener('focusout', tipHide);
    }
    $v('vp_picture_size').addEventListener('input', () => { rates(); tipFlow(); });
    $v('vp_picture_every').addEventListener('change', tipFlow);
    $v('vp_max_fps').addEventListener('input', tipFlow);
    $v('vp_stats').addEventListener('change', stats);
    $v('vp_quality').addEventListener('change', soundOnly);
    rates();
    $v('vpx').onclick = close;
    $v('vpsave').onclick = () => save(false);
    $v('vprestart').onclick = () => save(true);
    $v('vprun').onclick = () => send({ on: !state.running });
  }
  // the explainer beside the popup when the mouse is over a setting (or it has the keyboard)
  const tip = document.createElement('div');
  tip.id = 'vptip'; tip.hidden = true; document.body.appendChild(tip);
  let tipKey = null;
  const camFps = () => (/x\s*484\b|x\s*480\b/.test($v('vp_picture_size').value) ? 60 : 50);
  const fmt = n => String(Math.round(n * 10) / 10);
  function rates() {   // Receiver FPS options in frames a second for the camera's rate
    const cam = camFps();
    for (const o of $v('vp_picture_every').options) {
      const n = Number(o.value);
      o.textContent = n === 1 ? `${cam} (every frame)` : `${fmt(cam / n)} (1 of ${n})`;
    }
  }
  function soundOnly() {
    const off = $v('vp_quality').value === 'sound';
    for (const k of PICTURE) for (const id of ['vph_', 'vpl_', 'vpc_']) { const el = $v(id + k); if (el) el.style.display = off ? 'none' : ''; }
  }
  function flow() {   // camera -> receiver -> panel, with the values in the form now
    const cam = camFps(), kept = cam / (Number($v('vp_picture_every').value) || 1);
    const lim = Number($v('vp_max_fps').value) || kept, shown = Math.min(kept, lim);
    return `<div class="vtflow"><span>Camera<b>${cam}</b></span>→<span>kp_live sends<b>${fmt(kept)}</b></span>→<span>Panel shows<b>${fmt(shown)}</b></span></div>`
      + `<div class="vtnote">frames a second${lim < kept ? `: the panel limit (${fmt(lim)}) leaves out the rest` : ''}</div>`;
  }
  function tipFlow() { if (tipKey === 'picture_every' || tipKey === 'max_fps') tipShow(tipKey, tip._at); }
  function tipShow(key, at) {
    const f = fieldOf(key);
    if (!f || !f[4] || pop.hidden) return;
    tipKey = key; tip._at = at;
    tip.innerHTML = `<b>${esc(f[1])}</b><div>${esc(f[4])}</div>` + (key === 'picture_every' || key === 'max_fps' ? flow() : '');
    tip.hidden = false;
    const p = pop.getBoundingClientRect(), r = at.getBoundingClientRect();
    const right = p.right + 8 + tip.offsetWidth <= innerWidth;
    tip.style.left = (right ? p.right + 8 : Math.max(8, p.left - 8 - tip.offsetWidth)) + 'px';
    tip.style.top = Math.max(8, Math.min(r.top + r.height / 2 - 18, innerHeight - tip.offsetHeight - 8)) + 'px';
    tip.classList.toggle('left', !right);
  }
  function tipHide() { tip.hidden = true; tipKey = null; }
  let state = {}, timer = null, filled = false;
  const fieldOf = key => FIELDS.find(f => f[0] === key);
  function fill(s) {   // the values as saved (only when the popup opens, so typing is never overwritten)
    for (const [key, , kind] of FIELDS) {
      if (key === 'h' || !(key in s)) continue;
      const el = $v('vp_' + key);
      if (kind === 'yesno') el.checked = !!s[key];
      else el.value = kind === 'choice' && (key === 'antennas' || key === 'picture_every') ? String(Math.round(s[key])) : s[key];
    }
    rates();
    soundOnly();
    filled = true;
  }
  function values() {
    const out = {};
    for (const [key, , kind] of FIELDS) {
      if (key === 'h') continue;
      const el = $v('vp_' + key);
      if (kind === 'yesno') out[key] = el.checked;
      else if (kind === 'num' || key === 'antennas' || key === 'picture_every') out[key] = Number(el.value);
      else out[key] = el.value.trim();
    }
    return out;
  }
  function show(s) {
    state = s;
    if (!filled && s.settings) fill(s.settings);
    $v('vpl_switch_usb3').style.display = $v('vpc_switch_usb3').style.display = s.windows ? 'none' : '';
    $v('vpl_raw_io').style.display = $v('vpc_raw_io').style.display = s.windows ? '' : 'none';
    const st = $v('vpstate');
    st.textContent = s.starting ? 'Starting…' : s.sound_only ? (s.sound ? `Running · ${s.sound}` : 'Running: only the sound')
      : s.running ? `Running: ${s.fps ?? 0} FPS` + (s.sound ? ` · ${s.sound}` : '') + (s.watchers ? '' : ' (no panel showing it)')
      : s.error ? s.error : s.found ? 'Stopped' : `kp_live not found: ${s.program}` + (s.setup ? `\nTo set it up, in the app folder: ${s.setup}` : '');
    if (s.old && s.found) st.textContent += '\n' + s.old;
    st.className = 'vpstate ' + (s.running && !s.old ? 'on' : s.error || !s.found || s.old ? 'bad' : '');
    $v('vprun').textContent = s.running ? 'Stop' : 'Start';
    $v('vprestart').style.display = s.running ? '' : 'none';
    if (s.warnings && s.warnings.length) say(s.warnings.join('\n'), true);
  }
  function say(t, bad) { const m = $v('vpmsg'); m.textContent = t || ''; m.className = 'vpmsg' + (bad ? ' bad' : ''); }
  const post = body => fetch('/api/video', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
    .then(async r => { const j = await r.json(); if (!r.ok) throw Object.assign(new Error(j.error || r.statusText), { state: j }); return j; });
  function send(body) {
    return post(body).then(show).catch(e => { if (e.state && e.state.available !== undefined) show(e.state); say(e.message, true); });
  }
  async function save(restart) {
    say('');
    try {
      let s = await post({ settings: values() });
      if (restart && s.running) { await post({ on: false }); s = await post({ on: true }); }
      show(s);
      say(restart ? 'Saved, receiver started again' : s.running ? 'Saved: used at the next start' : 'Saved');
    } catch (e) { say(e.message, true); }
  }
  // the Stats box needs no restart: saved alone, and the video windows told at once (panel.js VideoWindows)
  const videoCh = 'BroadcastChannel' in window ? new BroadcastChannel('uavmap-video') : null;
  async function stats() {
    const on = $v('vp_stats').checked;
    say('');
    try {
      show(await post({ settings: { stats: on } }));
      if (videoCh) videoCh.postMessage({ stats: on });
      say(on ? 'Stats box on' : 'Stats box off');
    } catch (e) { say(e.message, true); }
  }
  const poll = () => fetch('/api/video').then(r => r.json()).then(show).catch(() => {});
  function place() {   // beside the left panel, level with the button, kept on the screen
    const aside = btn.closest('aside'), r = btn.getBoundingClientRect();
    // a narrow window (the panel on top, the whole width): over the panel, at the right
    pop.style.left = Math.max(8, Math.min((aside ? aside.getBoundingClientRect().right : r.right) + 6, innerWidth - pop.offsetWidth - 8)) + 'px';
    pop.style.top = Math.max(8, Math.min(r.top - 40, innerHeight - pop.offsetHeight - 8)) + 'px';
  }
  function open() {
    form(); filled = false;
    pop.hidden = false;
    poll().then(place); place();
    timer = setInterval(poll, 2000);
    btn.setAttribute('aria-expanded', 'true');
  }
  function close() {
    pop.hidden = true; clearInterval(timer); timer = null; tipHide();
    btn.setAttribute('aria-expanded', 'false');
  }
  btn.onclick = () => (pop.hidden ? open() : close());
  // typing here must not reach the map (Leaflet zooms on + and -)
  for (const ev of ['keydown', 'keyup', 'keypress']) pop.addEventListener(ev, e => {
    e.stopPropagation();
    if (ev === 'keydown' && e.key === 'Escape') close();
  });
  addEventListener('resize', () => { if (!pop.hidden) place(); });
})();
