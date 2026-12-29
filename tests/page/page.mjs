// GD Quiet's page (app/ui/index.html and its app-*.js) in jsdom, with a fake app behind it: shared by
// smoke.mjs (every tab) and console.mjs (the consoles). Any script error lands in `errors`.

import { readFileSync } from "node:fs";
import { pathToFileURL } from "node:url";
import { JSDOM, VirtualConsole } from "jsdom";

export const wait = (ms) => new Promise((r) => setTimeout(r, ms));

export const errors = [];
export const note = (where, err) => {
  const text = err && err.stack ? String(err.stack).split("\n").slice(0, 3).join(" | ") : String(err);
  errors.push(`${where}: ${text}`);
};
process.on("unhandledRejection", (err) => note("unhandled promise", err));

// The page, loaded and started. `answer(name, args)` is what the app says to each call it makes;
// `before(window)` runs with its scripts loaded, before it starts.
export async function openPage(indexPath, answer, before) {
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
  const api = new Proxy({}, {
    get(_target, name) {
      if (typeof name !== "string") return undefined;
      return (...args) => Promise.resolve(answer(name, args)).then((said) => JSON.parse(JSON.stringify(said ?? null)));
    },
  });
  const { window } = new JSDOM(readFileSync(indexPath, "utf8"), {
    url: pathToFileURL(indexPath).href,
    runScripts: "dangerously",
    resources: "usable",
    pretendToBeVisual: true,
    virtualConsole,
    beforeParse(win) {
      win.pywebview = { api };
      win.matchMedia = () => ({ matches: false, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {} });
      win.ResizeObserver = class { observe() {} unobserve() {} disconnect() {} };
      win.IntersectionObserver = class { observe() {} unobserve() {} disconnect() {} };
      win.CSS = { escape: (s) => String(s).replace(/[^\w-]/g, "\\$&") };   // (jsdom has none)
      win.scrollTo = () => {};
      win.HTMLElement.prototype.scrollIntoView = function () {};
      win.addEventListener("error", (e) => note("page error", e.error || e.message));
      win.addEventListener("unhandledrejection", (e) => note("page promise", e.reason));
    },
  });
  await new Promise((resolve) => window.addEventListener("load", resolve));
  if (before) before(window);
  window.dispatchEvent(new window.Event("pywebviewready"));
  await wait(800);
  return window;
}

// Answers for the calls that don't return the state.
export const quiet = {
  get_live: () => ({ percent: null, hidden: false }),
  get_page_prefs: () => ({}),
  get_language_pack: () => ({ code: "", version: "", strings: null }),
  get_owner_info: () => ({ owner: false }),
  get_friends: () => ({ signed_in: true, friends: [{ id: "11", name: "Friend one" }], requests: [{ id: "12", name: "Friend two" }], sent: [], blocked: [],
    messages: [{ from: "11", name: "Friend one", text: "gg on that run", at: 1798400000 }], error: "" }),
  get_inbox: () => ({ signed_in: true, requests: [], items: [{ kind: "message", name: "Friend one", text: "gg on that run", at: 1798400000, new: true }] }),
  get_rules: () => ({ rules: [], enabled: true, triggers: [], actions: [], variables: [], ops: [] }),
  get_notifications: () => ({ items: [] }),
  get_performance: () => ({}),
  get_play_time: () => ({ days: Array.from({ length: 30 }, (_, i) => [new Date(Date.UTC(2026, 10, 28 + i)).toISOString().slice(0, 10), [0, 1800, 9000, 0, 420][i % 5]]),
    longest: 7500, since: "2026-12-15", watcher: false }),
  get_difficulty_icons: () => ({}),
  get_addon_store: () => ({ addons: [], busy: "", message: "", restart: false, loading: false }),
  get_addons: () => ({ addons: [], problem: "" }),
  copy_text: () => true,
  test_sound: () => true,
  owner_open: () => false,
  open_snapshot_folder: () => false,
  ui_ready: () => true,
  get_remote_qr: () => ({ link: "", svg: "" }),
};
