// Settings > Preloading on "Every tab and sub-tab" (app/ui/app-preload.js) in jsdom: GD Quiet's page with every add-on
// on it, opened behind its window; then every tab opened the way a player does, to see that nothing on
// it had to be asked for only then.
//
//   node preload.mjs <path to app/ui/index.html> <state.json> <addon.json>
//
// Prints {"errors": [...], "opened": [...], "said": [[step, done, total, label], ...], "late": {page: [calls]},
// "at": the tab it ends on, "watched": was GD Replay marked as watched, "picked": [which one of Settings >
// Preloading's four is on, and once another is picked], "saved": what that saves}.

import { readFileSync } from "node:fs";
import { errors, openPage, quiet, wait } from "./page.mjs";

const [indexPath, statePath, addonPath] = process.argv.slice(2);
const state = JSON.parse(readFileSync(statePath, "utf8"));
const addonFake = JSON.parse(readFileSync(addonPath, "utf8"));
const asked = new Set(), said = [], saved = [], opened = [];
let ready = false, late = null;

const window = await openPage(indexPath, (name, args) => {
  const call = name === "addon_call" ? `${args[0]}.${args[1]}` : name;
  if (name === "ui_ready") ready = true;
  if (name === "preload_progress") said.push(args);
  if (name === "set_setting") saved.push(args);
  if (late) late.add(call); else asked.add(call);
  if (name === "addon_call") return addonFake.calls[call] || {};
  if (name === "get_addons") return addonFake.addons;
  if (name === "get_addon_store") return addonFake.store;
  if (name === "get_snapshots") return { snapshots: [] };
  if (name === "get_replay") return { available: true, year: 2026, stats: { year: 2026, empty: true } };
  return quiet[name] ? quiet[name]() : state;
}, (win) => {
  const show = win.showPage;
  win.showPage = (page) => { if (!ready) opened.push(page); show(page); };
  // jsdom is slow at what folds the sidebar's tabs (0.2 s for each one opened): without it, and with time enough.
  win.navRender = () => {};
  win.eval("PRELOAD_EVERY_MAX_MS = 120000; PRELOAD_TAB_MAX_MS = 5000");
});
for (let i = 0; i < 1200 && !ready; i++) await wait(50);
await wait(300);   // (the page's own refresh is going)
const at = window.document.querySelector("nav button[data-page].on").dataset.page;
const watched = window.prefGet("gdq-replay-seen-2026") === "1";

// What a tab asks for the first time it's opened, that it hadn't been asked for behind the window.
const found = {};
for (const b of window.document.querySelectorAll("nav button[data-page]")) {
  const page = b.dataset.page;
  if (!window.navAvailable(page) || page === "replay") continue;   // (it draws on a canvas, which jsdom hasn't got)
  late = new Set();
  window.showPage(page);
  await wait(60);
  const first = [...late].filter((call) => !asked.has(call));
  if (first.length) found[page] = first;
}
window.showPage("preload");
const picks = [...window.document.querySelectorAll("#preload-modes input")];
const picked = () => picks.filter((p) => p.checked).map((p) => p.value).join();
const was = picked();
picks[3].click();
await wait(50);
process.stdout.write(JSON.stringify({ replay_until: window.document.getElementById("nav-replay-until").textContent, errors, ready, opened, said, at, watched, late: found, picked: [was, picks.map((p) => p.value)], saved,
  there: [...window.document.querySelectorAll("nav button[data-page]")].map((b) => b.dataset.page).filter((p) => window.navAvailable(p)) }));
process.exit(0);
