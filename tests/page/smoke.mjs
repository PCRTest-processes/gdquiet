// GD Quiet's page (app/ui/index.html and its app-*.js) in jsdom, with a fake app behind it,
// opening every tab: any script error fails tests/test_page_smoke.py. Python's own tests
// can't see the page's JavaScript at all, so a typo there (a missing element, a function
// that isn't defined) used to reach players.
//
//   node smoke.mjs <path to app/ui/index.html> <state.json> [<state2.json> ...]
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
  get_beta_updates: () => ({ releases: [] }),
  get_backup_state: () => current.backup || {},
  copy_text: () => true,
  test_sound: () => true,
  owner_open: () => false,
  open_snapshot_folder: () => false,
  ui_ready: () => true,
};
const fakeApi = new Proxy({}, {
  get(_target, name) {
    if (typeof name !== "string") return undefined;
    return (..._args) => {
      calls.add(name);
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
await wait(300);
window.close();
process.stdout.write(JSON.stringify({ errors, pages: pages.length, calls: [...calls].sort() }));
process.exit(0);
