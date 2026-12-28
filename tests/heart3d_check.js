// The Heart rate tab's 3D heart (app-heart.js), run in Node with a stand-in canvas: run by test_heart3d.py.
const fs = require("fs"), vm = require("vm");
const src = fs.readFileSync(process.argv[2], "utf8");
const start = src.indexOf("// ---- the top: a 3D heart");
let fills = 0;
const ctx = new Proxy({}, { get: (t, k) => k === "fillRect" ? () => { fills++; } : (k in t ? t[k] : (typeof k === "string" && /^(create)/.test(k) ? () => ({ addColorStop() {} }) : () => {})), set: (t, k, v) => { t[k] = v; return true; } });
const canvas = { clientWidth: 300, clientHeight: 250, width: 0, height: 0, getContext: () => ctx };
const els = { "hr-3d": canvas };
const sandbox = { window: { devicePixelRatio: 1, matchMedia: () => ({ matches: false }) }, document: { documentElement: { dataset: { theme: "dark" } }, querySelectorAll: () => [] },
  $: (id) => els[id] || { classList: { toggle() {}, contains: () => true }, style: { setProperty() {} }, textContent: "" }, pageHidden: () => false, addonText() {},
  chSize: (box) => [box.clientWidth, box.clientHeight], hrNum: (v) => String(v), requestAnimationFrame: () => 1, performance: { now: () => 0 }, Math, Number, Array, console };
vm.createContext(sandbox);
vm.runInContext(src.slice(start) + "\nthis.HR3D = HR3D; this.hr3dDraw = hr3dDraw; this.hr3dHero = hr3dHero; this.hr3dFrame = hr3dFrame; this.hr3dStart = hr3dStart; this.hrAway = hrAway;", sandbox);
const { HR3D, hr3dDraw, hr3dHero, hr3dFrame, hr3dStart, hrAway } = sandbox;
let ok = true; const check = (w, c) => { ok = ok && c; console.log((c ? "OK   " : "FAIL ") + w); };
// 1. Live at 120, away 10 minutes, back: no pile of rings, no freeze.
HR3D.live = true; HR3D.bpm = 120;
hr3dDraw(1000);
hr3dDraw(1000 + 600000);
check(`back after 10 minutes: ${HR3D.rings.length} ring(s), not hundreds`, HR3D.rings.length <= 1);
fills = 0; hr3dDraw(1000 + 600016);
check(`a frame after that draws ${fills} ring dots (under 600)`, fills < 600);
// Switching from idle (4.2 s beats) to live: at most one ring.
HR3D.live = false; HR3D.rings = []; hr3dDraw(700000); HR3D.live = true; HR3D.bpm = 150; hr3dDraw(704100);
check(`turning live on: ${HR3D.rings.length} ring(s)`, HR3D.rings.length <= 1);
// 2. At 150 BPM, every beat's spike shows on the line (frames 16.7 ms apart for 6 s).
HR3D.live = true; HR3D.bpm = 150; HR3D.rings = []; HR3D.ecg = [];
let t0 = 800000; for (let n = 0; n < 360; n++) hr3dDraw(t0 + n * 16.7);
const line = HR3D.ecg, last = line;   // (the whole line: 150 columns, 2.5 s)
let spikes = 0; for (let i = 1; i < last.length; i++) if (last[i] === 1 && last[i - 1] !== 1) spikes++;
const want = last.length / 60 / 0.4;
check(`150 BPM, ${(last.length / 60).toFixed(1)} s of line: ${spikes} spikes (${want.toFixed(1)} beats in it)`, Math.abs(spikes - want) <= 1);
// 3. A bad reading doesn't throw.
let threw = null;
for (const bpm of [-1, 0, NaN, "x"]) { try { hr3dHero({ enabled: true, bpm, session: {} }, true); } catch (e) { threw = e; } }
check("bad readings (-1, 0, NaN, text) don't throw" + (threw ? ": " + threw : ""), !threw);
check("and don't count as live", HR3D.live === false);
// 4. How often it's drawn: every frame of a normal screen, not all of a fast one's, and none scrolled away.
let asked = 0; sandbox.requestAnimationFrame = () => ++asked;
const second = (hz, from) => { let drawn = 0; HR3D.last = 0; for (let n = 1; n <= hz; n++) { const was = HR3D.last; HR3D.raf = 1; hr3dFrame(from + n * 1000 / hz); if (HR3D.last !== was) drawn++; } return drawn; };
const drawn = [60, 75, 100, 144, 240, 360].map((hz, i) => second(hz, 900000 + i * 10000));
check(`frames drawn in a second at 60, 75, 100, 144, 240 and 360 Hz: ${drawn.join(", ")}`, drawn.slice(0, 3).join() === "60,75,100" && drawn.slice(3).every((n) => n >= 60 && n <= 100));
hrAway.add("hr-3d"); HR3D.raf = 1; HR3D.last = 1; asked = 0; hr3dFrame(990000);
check("scrolled away: not drawn, and no other frame asked for", HR3D.last === 1 && asked === 0 && HR3D.raf === 0);
hrAway.delete("hr-3d"); hr3dStart();
check("back on screen: drawn again", asked === 1 && HR3D.raf === 1 && HR3D.last === 0);
HR3D.last = 5; hr3dStart();
check("starting it while it's going changes nothing", asked === 1 && HR3D.last === 5);
process.exit(ok ? 0 : 1);
