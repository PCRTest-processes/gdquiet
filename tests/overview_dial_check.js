// The Overview's dial (app-state.js) and the Processing tab's FPS speedometer (app-processing.js),
// run in Node with stand-in page elements: run by test_overview_dial.py.
const fs = require("fs"), vm = require("vm"), path = require("path");
const ui = path.join(process.argv[2], "app", "ui");
const els = {};
const el = (id) => els[id] || (els[id] = {
  id, textContent: "", dataset: {}, style: {}, children: [],
  classList: { set: new Set(), toggle(c, on) { if (on === undefined ? !this.set.has(c) : on) this.set.add(c); else this.set.delete(c); }, contains(c) { return this.set.has(c); } },
  replaceChildren(...k) { this.children = k; }, closest() { return el("gauge-cell"); },
});
const sandbox = {
  $: el, Math, Number, String, JSON, Boolean, Date, console,
  addonText: (id, t) => { el(id).textContent = t; },
  shortPct: (v) => String(Math.round(Number(v) * 100) / 100),
  document: { createElement: () => ({ className: "", textContent: "" }) },
  liveAt: 0, liveLast: { pct: null, platformer: "" },
};
vm.createContext(sandbox);
const state = fs.readFileSync(path.join(ui, "app-state.js"), "utf8");
vm.runInContext(state.slice(state.indexOf("// ---- Overview's dial")), sandbox);
const proc = fs.readFileSync(path.join(ui, "app-processing.js"), "utf8");
vm.runInContext(proc.slice(proc.indexOf("// The FPS speedometer")), sandbox);
let ok = true;
const check = (what, cond, got) => { ok = ok && cond; console.log((cond ? "OK   " : "FAIL ") + what + (cond ? "" : `  (got ${JSON.stringify(got)})`)); };

// 1. Live readings: a platformer level shows its time, never a made-up %, and 0% is 0%.
const ovState = (status, extra = {}) => ({ status, mute_zone: { from: 50, to: 100 }, cfg: {}, level_label: {}, reading: {}, ...extra });
sandbox.liveAt = Date.now();
sandbox.liveLast = { pct: null, platformer: "1:23.45" };
vm.runInContext("ovDial(" + JSON.stringify(ovState({ code: "watching", sub: "In a level" })) + ", " + JSON.stringify({ code: "watching", sub: "In a level" }) + ", 'mute', 1)", sandbox);
check("a platformer level shows its time on the dial", el("ov-dial-pct").textContent === "1:23.45", el("ov-dial-pct").textContent);
check("...with no fill (not 100%)", el("ov-dial-fill").style.opacity === "0", el("ov-dial-fill").style.opacity);
vm.runInContext("ovDialPct(0, '')", sandbox);
check("0% shows 0.00%, not --", el("ov-dial-pct").textContent === "0.00%", el("ov-dial-pct").textContent);
vm.runInContext("ovDialPct(62.37, '')", sandbox);
check("62.37% shows 62.4%, hot in the zone", el("ov-dial-pct").textContent === "62.4%" && el("ov-dial-fill").classList.contains("hot"), el("ov-dial-pct").textContent);

// 3. "muted" is apps or Discord: the words say which.
const say = (status, mode = "mute") => {
  vm.runInContext(`ovDial(${JSON.stringify(ovState(status))}, ${JSON.stringify(status)}, ${JSON.stringify(mode)}, 0)`, sandbox);
  return [el("ov-hero-big").textContent, el("ov-dial-state").textContent];
};
let w = say({ code: "muted", sub: "Discord: Deafened", deafened_by_us: true, apps_muted: false, apps_ducked: false });
check("only Discord deafened: says Discord, not apps", w[0] === "Discord is deafened" && w[1] === "Deafened", w);
w = say({ code: "muted", sub: "Discord: Deafened", deafened_by_us: true, apps_muted: false, apps_ducked: false }, "duck");
check("...in duck mode too (nothing was turned down)", w[0] === "Discord is deafened" && w[1] === "Deafened", w);
w = say({ code: "muted", sub: "Apps: Muted", apps_muted: true });
check("apps muted", w[0] === "Your apps are muted" && w[1] === "Muted", w);
w = say({ code: "muted", sub: "Apps & Discord: Muted", apps_muted: true, deafened_by_us: true });
check("both", w[0] === "Your apps are muted, and Discord is deafened", w);
w = say({ code: "ducking", sub: "Apps: Ducked", apps_ducked: true }, "duck");
check("ducked", w[0] === "Your apps are turned down" && w[1] === "Turned down", w);

// 4. Watching, but this run won't mute: the % still shows, the dial says "Not muting" and why.
const notMuting = (extra, nApps) => {
  sandbox.liveAt = Date.now();
  sandbox.liveLast = { pct: 47.3, platformer: "" };
  const st = { code: "watching", sub: "In a level" };
  vm.runInContext(`ovDial(${JSON.stringify(ovState(st, extra))}, ${JSON.stringify(st)}, "mute", ${nApps})`, sandbox);
  return [el("ov-dial-state").textContent, el("ov-hero-big").textContent, el("ov-hero-sub").textContent, el("ov-dial-pct").textContent, el("ov-hero").dataset.state];
};
w = notMuting({ level_label: { mute_gate: "Not muting: Bloodbath isn't switched on" } }, 2);
check("a level that isn't switched on: Not muting, and why", w[0] === "Not muting" && w[1] === "Not muting: Bloodbath isn't switched on" && w[4] === "notmuting", w);
check("...with your % still on the dial", w[3] === "47.3%", w);
check("...and no promise that apps go quiet", w[2] === "Your % still shows here. Nothing mutes on this run.", w);
w = notMuting({}, 0);
check("no apps picked: Not muting, pick some", w[0] === "Not muting" && w[1] === "Not muting: no apps picked to mute" && w[2] === "Your % still shows here. Pick some apps on Apps to mute first.", w);
w = notMuting({ cfg: { auto_deafen: true } }, 0);
check("no apps but Discord deafens: still watching to mute", w[0] === "Watching" && w[4] === "watching", w);
w = notMuting({}, 3);
check("apps picked, a level with a %: Watching", w[0] === "Watching" && w[4] === "watching", w);

// 2. The FPS scale holds steady at 60 through the usual wobble above it.
const scales = [];
for (const fps of [59.8, 61.5, 60.2, 61.4, 62.0, 59.9]) {
  vm.runInContext(`perfGauge(${fps}, 60.4)`, sandbox);
  scales.push(el("perf-gauge-scale").textContent);
}
check("60 FPS stays 'of 60'", scales.every((s) => s === "of 60"), scales);
vm.runInContext("perfGauge(141, 140)", sandbox);
check("a 144 Hz game moves to 'of 144'", el("perf-gauge-scale").textContent === "of 144", el("perf-gauge-scale").textContent);
process.exit(ok ? 0 : 1);
