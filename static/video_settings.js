// FPV video receiver settings (config.ini [video], video_feed.py): a popup beside the left panel, opened with
// "Video receiver…" in the Telemetry box. Saved at once; the receiver uses them at its next start
// ("Save and restart" when it runs). Start / Stop here does what the panel's camera button does.
(() => {
  const btn = document.getElementById('vidbtn'), pop = document.getElementById('vidpop');
  if (!btn || !pop) return;
  const $v = id => pop.querySelector('#' + id);
  // [key, label, kind, extra]: kinds num (min, max, step), yesno, choice (options), text
  const FIELDS = [
    ['h', 'Receiver'],
    ['channel_mhz', 'Channel (MHz)', 'num', [4900, 6100, 1], 'Of the video transmitter: 5865 = band A channel 1'],
    ['quality', 'Quality', 'choice', [['full', 'full (20 MS/s)'], ['low', 'low (10 MS/s)'], ['lowest', 'lowest (5 MS/s)']],
      'Samples a second the card takes in (KP_RATE). full: sharpest, the most work. low: half the work, softer. lowest: black and white only, may not lock'],
    ['colour', 'Colour', 'yesno', null, 'Off = black and white: less work for kp_live, a quarter of the data to the page'],
    ['comb_filter', 'Comb filter', 'yesno', null, 'Removes colour stripes (useful with quality low); some processor time'],
    ['light_decoder', 'Light decoder', 'yesno', null, 'Less work, but the picture breaks up sooner with weak signal (KP_LITE)'],
    ['dc_repair', 'DC repair', 'yesno', null, 'Off = kp_live --no-undc: less work, a slightly worse picture'],
    ['antennas', 'Antennas', 'choice', [['1', '1'], ['2', '2 combined']], 'Both antennas of the card combined: more processor time'],
    ['h', 'Picture'],
    ['picture_size', 'Picture size', 'size', null, 'PAL 720x576, NTSC 720x484. Pictures of another size are left out'],
    ['picture_every', 'Every Nth picture', 'num', [1, 10, 1], '2 = every other picture (25 a second for PAL): less work'],
    ['max_fps', 'Most a second', 'num', [1, 60, 1], 'Pictures a second sent to the page, at most'],
    ['page_size', 'Size in the page', 'choice', [['half', 'half (lighter)'], ['full', 'full (sharper)']], 'half: a quarter of the data and of the browser\'s work, enough for the panel. full: sharper in a big window'],
    ['h', 'Program'],
    ['enabled', 'Video button', 'choice', [['auto', 'when kp_live is found'], ['yes', 'always'], ['no', 'never']], 'The camera button at the top of the flight panel'],
    ['kepyur_folder', 'Kepyur folder', 'text', null, 'kp_live runs in this folder'],
    ['program', 'kp_live', 'text', null, 'Inside the Kepyur folder, or a full path. Windows: the kp_live that comes with uavmap is used when this one is not there'],
    ['extra_options', 'More options', 'text', null, 'More kp_live options, as in a terminal (like --gain 15)'],
    ['switch_usb3', 'Switch to USB 3', 'yesno', null, 'Before starting, if the card came up on USB 2 (Linux; on Windows kp_live does it)'],
    ['raw_io', 'WinUSB RAW_IO', 'yesno', null, 'Windows: kp_live.exe reads the card with RAW_IO (may take less processor time; not yet tried with the card)'],
  ];
  const esc = t => String(t).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  function form() {
    let h = '<div class="vphead"><b>Video receiver</b><button type="button" id="vpx" title="Close (Esc)">✕</button></div>'
      + '<div id="vpstate" class="vpstate"></div><div class="vpgrid">';
    for (const [key, label, kind, extra, tip] of FIELDS) {
      if (key === 'h') { h += `<div class="vph">${label}</div>`; continue; }
      const t = tip ? ` title="${esc(tip)}"` : '';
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
      + '<div class="vpnote">Saved in config.ini [video]. The receiver uses them at its next start.</div>';
    pop.innerHTML = h;
    $v('vpx').onclick = close;
    $v('vpsave').onclick = () => save(false);
    $v('vprestart').onclick = () => save(true);
    $v('vprun').onclick = () => send({ on: !state.running });
  }
  let state = {}, timer = null, filled = false;
  const fieldOf = key => FIELDS.find(f => f[0] === key);
  function fill(s) {   // the values as saved (only when the popup opens, so typing is never overwritten)
    for (const [key, , kind] of FIELDS) {
      if (key === 'h' || !(key in s)) continue;
      const el = $v('vp_' + key);
      if (kind === 'yesno') el.checked = !!s[key];
      else el.value = kind === 'choice' && key === 'antennas' ? String(Math.round(s[key])) : s[key];
    }
    filled = true;
  }
  function values() {
    const out = {};
    for (const [key, , kind] of FIELDS) {
      if (key === 'h') continue;
      const el = $v('vp_' + key);
      if (kind === 'yesno') out[key] = el.checked;
      else if (kind === 'num' || key === 'antennas') out[key] = Number(el.value);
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
    st.textContent = s.running ? `Running: ${s.fps ?? 0} pictures a second` + (s.watchers ? '' : ' (no panel showing it)')
      : s.error ? s.error : s.found ? 'Stopped' : `kp_live not found: ${s.program}`;
    st.className = 'vpstate ' + (s.running ? 'on' : s.error || !s.found ? 'bad' : '');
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
  const poll = () => fetch('/api/video').then(r => r.json()).then(show).catch(() => {});
  function place() {   // beside the left panel, level with the button, kept on the screen
    const aside = btn.closest('aside'), r = btn.getBoundingClientRect();
    pop.style.left = (aside ? aside.getBoundingClientRect().right : r.right) + 6 + 'px';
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
    pop.hidden = true; clearInterval(timer); timer = null;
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
