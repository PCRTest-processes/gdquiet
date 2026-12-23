// GD Quiet's page (app/ui/index.html and its app-*.js) in jsdom, with a fake app behind it,
// opening every tab: any script error fails tests/test_page_smoke.py. Python's own tests
// can't see the page's JavaScript at all, so a typo there (a missing element, a function
// that isn't defined) used to reach players.
//
//   node smoke.mjs <path to app/ui/index.html> <state.json> [<state2.json> ...]
//
// With GDQ_ADDON_FILE (a JSON file: {"addons": get_addons(), "store": get_addon_store(),
// "calls": {"id.method": answer}}), the page gets add-ons too (their tabs are put on the page
// under Add-ons and opened like the others).
//
// Each state file is a whole get_state() from the real app (made by the Python test); the
// page gets them one after the other, like its refresh does. Prints {"errors": [...],
// "pages": n, "calls": [...]} as JSON.

import { readFileSync } from "node:fs";
import { pathToFileURL } from "node:url";
import { JSDOM, VirtualConsole } from "jsdom";

const [indexPath, ...statePaths] = process.argv.slice(2);
const states = statePaths.map((p) => JSON.parse(readFileSync(p, "utf8")));
const errors = [];
const calls = new Set();
const note = (where, err) => {
  const text = err && err.stack ? String(err.stack).split("\n").slice(0, 3).join(" | ") : String(err);
  errors.push(`${where}: ${text}`);
};

const virtualConsole = new VirtualConsole();
virtualConsole.on("jsdomError", (err) => {
  const text = String(err && err.message || err);
  // jsdom has no canvas, WebGL or layout: the page copes with those (the 3D headphones say so).
  if (/Not implemented|getContext|HTMLCanvasElement/.test(text)) return;
  note("jsdom", err);
});
virtualConsole.on("error", (...args) => {
  const text = args.map(String).join(" ");
  if (/WebGL/.test(text)) return;   // (three.js saying there's no WebGL here: the page shows its 2D note)
  note("console.error", text);
});
process.on("unhandledRejection", (err) => note("unhandled promise", err));

let current = states[0];
const addonFake = process.env.GDQ_ADDON_FILE ? JSON.parse(readFileSync(process.env.GDQ_ADDON_FILE, "utf8")) : null;
// Answers for the calls that don't return the state.
const special = {
  get_live: () => ({ percent: null, hidden: false }),
  get_page_prefs: () => ({}),
  get_language_pack: () => ({ code: "", version: "", strings: null }),
  get_snapshots: () => ({ snapshots: [], ...(current.snapshots || {}) }),
  get_owner_info: () => ({ owner: false }),
  get_rules: () => ({ rules: [], enabled: true, triggers: [], actions: [], variables: [], ops: [] }),
  get_notifications: () => ({ items: [] }),
  get_performance: () => ({}),
  get_difficulty_icons: () => ({}),
  get_addon_store: () => (addonFake && addonFake.store ? addonFake.store : { addons: [], busy: "", message: "", restart: false, loading: false }),
  addon_install: () => (addonFake && addonFake.store ? addonFake.store : { addons: [] }),
  addon_remove: () => (addonFake && addonFake.store ? addonFake.store : { addons: [] }),
  get_backup_state: () => current.backup || {},
  copy_text: () => true,
  test_sound: () => true,
  owner_open: () => false,
  open_snapshot_folder: () => false,
  ui_ready: () => true,
  get_remote_qr: () => ({ link: "", svg: "" }),
  get_addons: () => (addonFake ? addonFake.addons : { addons: [], problem: "" }),
  get_mute_log: () => ({ entries: [
    { at: 1766260000, muted: true, what: "Muted", why: "Passed the mute % (50%)", percent: 51.5, source: "game memory",
      level: "Bloodbath", apps: ["spotify.exe"] },
    { at: 1766259990, muted: false, what: "Unmuted", why: "Died", percent: null, source: "", level: "", apps: [] },
  ] }),
};
const fakeApi = new Proxy({}, {
  get(_target, name) {
    if (typeof name !== "string") return undefined;
    return (...args) => {
      calls.add(name);
      if (name === "addon_call") {   // (an add-on's own calls: its fake answers)
        calls.add(`addon_call:${args[0]}.${args[1]}`);
        const answer = addonFake && addonFake.calls ? addonFake.calls[`${args[0]}.${args[1]}`] : null;
        return Promise.resolve(JSON.parse(JSON.stringify(answer || {})));
      }
      const answer = special[name] ? special[name]() : current;
      return Promise.resolve(JSON.parse(JSON.stringify(answer)));
    };
  },
});

const dom = new JSDOM(readFileSync(indexPath, "utf8"), {
  url: pathToFileURL(indexPath).href,
  runScripts: "dangerously",
  resources: "usable",
  pretendToBeVisual: true,
  virtualConsole,
  beforeParse(window) {
    window.pywebview = { api: fakeApi };
    window.matchMedia = () => ({ matches: false, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {} });
    window.ResizeObserver = class { observe() {} unobserve() {} disconnect() {} };
    window.IntersectionObserver = class { observe() {} unobserve() {} disconnect() {} };
    window.scrollTo = () => {};
    window.HTMLElement.prototype.scrollIntoView = function () {};
    window.addEventListener("error", (e) => note("page error", e.error || e.message));
    window.addEventListener("unhandledrejection", (e) => note("page promise", e.reason));
  },
});

const wait = (ms) => new Promise((r) => setTimeout(r, ms));
const { window } = dom;
await new Promise((resolve) => window.addEventListener("load", resolve));
window.dispatchEvent(new window.Event("pywebviewready"));
await wait(800);
if (addonFake) {
  // An add-on's scripts load one after the other: wait until the tabs stop coming (20 s at most),
  // not a fixed time, which ran out once there were 20 add-ons.
  const tabs = () => window.document.querySelectorAll("nav button[data-page]").length;
  let last = -1, still = 0;
  for (let i = 0; i < 100 && still < 5; i++) {
    const now = tabs();
    still = now === last ? still + 1 : 0;
    last = now;
    await wait(200);
  }
}

// Every tab (and sub-tab), with every state.
const pages = [...window.document.querySelectorAll("nav button[data-page]")].map((b) => b.dataset.page);
for (const state of states) {
  current = state;
  for (const page of pages) {
    try {
      window.showPage(page);
      window.applyState(JSON.parse(JSON.stringify(state)));
    } catch (err) {
      note(`showing ${page}`, err);
    }
    await wait(30);
  }
}
// Add-ons' buttons (their bind() ran), and Install on the Add-ons tab.
if (addonFake) {
  window.showPage("addons");
  await wait(100);
  const install = window.document.querySelector('#ad-list-body [data-ad-act="install"]');
  if (install) install.click();
  for (const id of ["hp-scan", "lab-focus-test", "lab-mic-test", "lab-lights-scan"]) {
    try {
      const btn = window.document.getElementById(id);
      if (btn) btn.click();
    } catch (err) {
      note(`clicking ${id}`, err);
    }
  }
  await wait(200);
}
// Make GD Quiet yours: answered the way a player would.
let featuresShown = false;
try {
  featuresShown = !window.document.getElementById("feat-modal").hidden;
  for (const sel of ['[data-feat-layout="custom"]', '#feat-sections input[value="levels"]', '[data-feat-theme="light"]', '[data-feat-beta="no"]']) {
    window.document.querySelector(sel).click();
  }
  window.document.getElementById("feat-done").click();
  await wait(100);
} catch (err) {
  note("Make GD Quiet yours", err);
}
// Settings > Troubleshooting > Why it muted (a dialog, not a tab).
let muteRows = 0;
try {
  window.showPage("settings");
  window.document.getElementById("trouble-mutes-btn").click();
  await wait(100);
  muteRows = window.document.querySelectorAll("#mutes-list .mute-row").length;
  window.document.getElementById("mutes-close").click();
} catch (err) {
  note("Why it muted", err);
}
window.showPage("levels");
window.applyState(JSON.parse(JSON.stringify(states[states.length - 1])));
await wait(100);
const levelsText = window.document.getElementById("lvl-list").textContent;
const platNow = window.document.getElementById("plat-now").textContent;
const sideAcct = window.document.getElementById("side-acct").hidden ? "" : window.document.querySelector("#side-acct .side-acct-text").textContent;
const storeRows = window.document.querySelectorAll("#ad-list-body .trow").length;
await wait(300);
window.close();
process.stdout.write(JSON.stringify({ errors, pages: pages.length, page_names: pages, store_rows: storeRows, calls: [...calls].sort(), mute_rows: muteRows, levels_text: levelsText, features_shown: featuresShown, plat_now: platNow, side_acct: sideAcct }));
process.exit(0);
