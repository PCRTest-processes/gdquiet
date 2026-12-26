// The Audio mixer's looks (app-mixer.js), run in Node: run by test_mixer_looks.py.
const fs = require("fs"), vm = require("vm");
const src = fs.readFileSync(process.argv[2], "utf8");
const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
let pref = null;
const sandbox = { escapeHtml: esc, tileMeta: (k, n) => ({ cls: "", svg: esc(n[0]) }), prefGet: () => pref, CSS: { escape: (s) => s },
  Math, Number, String, JSON, Array, Object, console };
vm.createContext(sandbox);
vm.runInContext(src + "\nthis.mix = { MIX_LOOKS, MIX_DEFAULT, mixLook, mixLevelAt, mixConsoleHtml, mixWavePath };", sandbox);
const M = sandbox.mix;
let ok = true;
const check = (what, good) => { ok = ok && good; console.log((good ? "OK   " : "FAIL ") + what); };
const near = (a, b) => Math.abs(a - b) < 0.01;

// 1. Sliders: the level under the pointer, whichever way they move.
const fader = (axis, pad, r) => ({ dataset: axis ? { axis, pad: String(pad) } : {}, getBoundingClientRect: () => r });
const box = { left: 100, top: 200, width: 200, height: 220, right: 300, bottom: 420 };
const y = (py) => M.mixLevelAt(fader("y", 10, box), 0, py), x = (px) => M.mixLevelAt(fader("x", 8, box), px, 0);
check("up and down: the bottom is 0, the middle 50, the top 100", near(y(410), 0) && near(y(310), 50) && near(y(210), 100));
check("sideways: the left is 0, the middle 50, the right 100", near(x(108), 0) && near(x(200), 50) && near(x(292), 100));
check("past the ends: 0 and 100, never further", x(20) === 0 && x(400) === 100 && y(500) === 0 && y(100) === 100);
check("Classic's faders (no data-pad): 10 px at each end, as before", near(M.mixLevelAt(fader("", 0, box), 0, 410), 0) && near(M.mixLevelAt(fader("", 0, box), 0, 210), 100));
const sq = { left: 0, top: 0, width: 200, height: 200, right: 200, bottom: 200 };
const arc = (deg) => { const a = (deg * Math.PI) / 180; return M.mixLevelAt(fader("arc", 0, sq), 100 + 80 * Math.sin(a), 100 - 80 * Math.cos(a)); };
check("round: 0 at the bottom left, 50 at the top, 100 at the bottom right", near(arc(-135), 0) && near(arc(0), 50) && near(arc(135), 100));
check("round: in the gap at the bottom, the nearer end", arc(-170) === 0 && arc(170) === 100);

// 2. Every look: each app shown, a slider that says which way it moves, its number and M button, names escaped.
const chans = [
  { key: M.MIX_DEFAULT, isDefault: true, name: "Default", exe: "Other apps", level: 20, custom: false, open: true, icon: null, locked: false },
  { key: "Spotify.exe", isDefault: false, name: "Spotify", exe: "Spotify.exe", level: 0, custom: true, pause: false, open: true, icon: null, locked: false },
  { key: 'we"ird<app>.exe', isDefault: false, name: 'We"ird <b>name</b>', exe: 'we"ird<app>.exe', level: 55, custom: true, pause: true, open: false, icon: null, locked: false },
];
for (const [id] of M.MIX_LOOKS) {
  const html = M.mixConsoleHtml(chans, id, "Spotify.exe");
  check(`${id}: every app is shown`, chans.every((c) => html.includes(`data-ch="${esc(c.key)}"`)));
  const sliders = (html.match(/class="fader[ "]/g) || []).length;
  const axes = (html.match(/data-axis="(x|y|arc)"/g) || []).length;
  check(`${id}: a slider for each (${sliders}), saying which way it moves`, id === "closeup" ? sliders === 1 && axes === 1 : sliders === 3 && (id === "classic" || axes === 3));
  check(`${id}: its number and M button`, html.includes('class="ch-val"') && html.includes("data-mix-mute"));
  check(`${id}: app names are escaped`, !html.includes("<b>name") && !html.includes('we"ird'));
}

// 3. The look picked: anything but one of the nine is Classic.
pref = null; check("nothing picked yet: Classic", M.mixLook() === "classic");
pref = "orbs"; check("a picked look is kept", M.mixLook() === "orbs");
pref = "<script>"; check("anything else: Classic", M.mixLook() === "classic");
check("nine looks", M.MIX_LOOKS.length === 9);

// 4. Sound waves: the same made-up wave for an app every time, a different one for another app.
check("the same wave for the same app", M.mixWavePath("Discord.exe") === M.mixWavePath("Discord.exe") && M.mixWavePath("Discord.exe") !== M.mixWavePath("chrome.exe"));
process.exit(ok ? 0 : 1);
