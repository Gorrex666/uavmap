// How late the FPV video is, all of it: the page's square turns light and dark at uneven times, the camera films it, and
// what is sought is the delay at which the brightness of the pictures follows the square best (delay.html).
'use strict';
const VideoDelay = (() => {
  const MOST_MS = 1500, STEP_MS = 2, SURE = 0.7, CLEAR = 0.2, NEAR_MS = 150;
  // flips: [ms, 0 or 1] = the square from then on, in order. seen: [ms, brightness] of each picture as it was drawn.
  // -> {ms, fit, other}: fit = the correlation there (1 = follows it exactly), other = the best one at another delay,
  // or null: too little seen yet
  function find(flips, seen) {
    const from = flips.length ? flips[0][0] + MOST_MS : Infinity, s = seen.filter(p => p[0] >= from);
    if (s.length < 40 || flips.length < 6) return null;
    const mean = s.reduce((a, p) => a + p[1], 0) / s.length, v = s.map(p => p[1] - mean), vv = v.reduce((a, x) => a + x * x, 0);
    if (vv / s.length < 0.05) return { ms: 0, fit: 0, other: 0 };   // the pictures do not change at all
    const fits = [];
    for (let lag = 0; lag <= MOST_MS; lag += STEP_MS) {
      let k = 0, n1 = 0, sum = 0;
      for (let i = 0; i < s.length; i++) {
        while (k + 1 < flips.length && flips[k + 1][0] <= s[i][0] - lag) k++;
        if (flips[k][1]) { n1++; sum += v[i]; }
      }
      const spread = n1 * (s.length - n1) / s.length;
      fits.push(spread ? sum / Math.sqrt(spread * vv) : 0);
    }
    const fit = Math.max(...fits), near = fits.map((f, i) => [f, i]).filter(p => p[0] > fit - 0.004);
    const ms = near[near.length >> 1][1] * STEP_MS;   // (the middle of a flat top: pictures come 20 or 40 ms apart)
    return { ms, fit, other: Math.max(0, ...fits.filter((f, i) => Math.abs(i * STEP_MS - ms) > NEAR_MS)) };
  }
  // A hand before the camera, or one that sees little of the square: some delay always fits best, by chance
  const sure = r => !!r && r.fit >= SURE && r.fit - r.other >= CLEAR;
  const wait = () => 350 + Math.random() * 550;   // uneven, and at most 1.5 flashes a second (3 and more are bad for some people)
  return { find, sure, wait };
})();
if (typeof module !== 'undefined') module.exports = VideoDelay;
