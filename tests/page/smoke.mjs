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
// With GDQ_LANGUAGE_FILE (languages/es.json), Settings > Language is picked the way a player
// does at the end: Spanish, its full texts, its shorter ones, and English again ("long_texts").
//
// Each state file is a whole get_state() from the real app (made by the Python test); the
// page gets them one after the other, like its refresh does. Prints {"errors": [...],
// "pages": n, "calls": [...]} as JSON.

import { readFileSync } from "node:fs";
import { errors, note, openPage, quiet, wait } from "./page.mjs";

const [indexPath, ...statePaths] = process.argv.slice(2);
const states = statePaths.map((p) => JSON.parse(readFileSync(p, "utf8")));
const calls = new Set();

let current = states[0];
const addonFake = process.env.GDQ_ADDON_FILE ? JSON.parse(readFileSync(process.env.GDQ_ADDON_FILE, "utf8")) : null;
const spanish = process.env.GDQ_LANGUAGE_FILE ? JSON.parse(readFileSync(process.env.GDQ_LANGUAGE_FILE, "utf8")) : null;
// Answers for the calls that don't return the state.
const special = {
  ...quiet,
  get_language_pack: () => (spanish && current.cfg.language === "es" ? { code: "es", version: "1", strings: spanish } : quiet.get_language_pack()),
  get_snapshots: () => ({ snapshots: [], ...(current.snapshots || {}) }),
  get_addon_store: () => (addonFake && addonFake.store ? addonFake.store : quiet.get_addon_store()),
  addon_install: () => (addonFake && addonFake.store ? addonFake.store : { addons: [] }),
  addon_remove: () => (addonFake && addonFake.store ? addonFake.store : { addons: [] }),
  get_backup_state: () => current.backup || {},
  get_addons: () => (addonFake ? addonFake.addons : quiet.get_addons()),
  get_mute_log: () => ({ entries: [
    { at: 1766260000, muted: true, what: "Muted", why: "Passed the mute % (50%)", percent: 51.5, source: "game memory",
      level: "Bloodbath", apps: ["spotify.exe"] },
    { at: 1766259990, muted: false, what: "Unmuted", why: "Died", percent: null, source: "", level: "", apps: [] },
  ] }),
};
const window = await openPage(indexPath, (name, args) => {
  calls.add(name);
  if (name === "addon_call") {   // (an add-on's own calls: its fake answers)
    calls.add(`addon_call:${args[0]}.${args[1]}`);
    return (addonFake && addonFake.calls ? addonFake.calls[`${args[0]}.${args[1]}`] : null) || {};
  }
  if (name === "set_setting" && spanish) current.cfg[args[0]] = args[1];
  return special[name] ? special[name]() : current;
});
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
// Each add-on's tab: its name, and its Beta tag beside it (inside it, a long name left "..." there).
const addonTabs = Object.fromEntries([...window.document.querySelectorAll("nav button[data-addon]")].map((b) =>
  [b.dataset.addon, [b.querySelector("span").textContent, [...b.children].filter((x) => x.className === "beta-tag").map((x) => x.textContent)]]));
// The Overview's "Time in Geometry Dash" (with the answer in page.mjs), and with nothing played yet.
let playTime = null;
{
  const el = (id) => window.document.getElementById(id);
  window.showPage("overview");
  await wait(100);
  const bars = [...window.document.querySelectorAll("#ovp-chart g > *")].map((b) => b.getAttribute("fill"));
  playTime = { shown: !el("ovp-group").hidden, tiles: [...window.document.querySelectorAll(".ovp-stats b")].map((b) => b.textContent),
    bars: bars.length, grey: bars.filter((fill) => fill === window.eval("CH_TEXT")).length, axis: [...window.document.querySelectorAll("#ovp-chart text")].map((x) => x.textContent),
    notes: ["ovp-before", "ovp-watcher"].map((id) => !el(id).hidden) };
  window.eval(`ptRender({ ...ptData, days: ptData.days.map(([day]) => [day, 0]) })`);
  playTime.empty = !el("ovp-group").hidden;
}
// A refresh with nothing new sets no text again, and Heart rate's lists are only made again when they're others.
const refresh = {};
{
  const el = (id) => window.document.getElementById(id);
  window.showPage("overview");
  const again = () => window.applyState(JSON.parse(JSON.stringify(states[states.length - 1])));
  again();
  await wait(50);
  const seen = new window.MutationObserver(() => {});
  seen.observe(window.document.querySelector(".app"), { subtree: true, childList: true, characterData: true });
  again();
  refresh.set_again = [...new Set(seen.takeRecords().map((m) => m.target.id || m.target.className || m.target.nodeName))];
  seen.disconnect();
  const attempt = { ended: 1790000000, completed: false, peak_pct: 61.5, avg_bpm: 120, max_bpm: 140 };
  const heart = { accepted: true, enabled: false, session: { avg: 110, max: 150, playing_avg: 120, menus_avg: 90 }, recent: [],
    levels: [{ key: "id:1", name: "Clubstep" }], level: { key: "id:1", by_pct: [{ from: 10, avg: 120, max: 130 }], attempts: [attempt] } };
  const parts = () => ["hr-session", "hr-bars", "hr-attempts"].map((id) => el(id).firstElementChild);
  const show = (change) => { change(heart); window.renderHeart(JSON.parse(JSON.stringify(heart))); return parts(); };
  const first = show(() => {}), kept = show(() => {}), next = show((h) => { h.level.by_pct[0].avg = 125; }), last = show((h) => { h.level.attempts.unshift({ ...attempt, peak_pct: 70 }); });
  const same = (a, b) => a.map((x, i) => Boolean(x) && x === b[i]);
  refresh.heart = [same(first, kept), same(kept, next), same(next, last)];
  // The Levels list: only the row that says something else is made again, or the one you clicked in.
  const rowsOf = () => Object.fromEntries([...el("lvl-list").querySelectorAll(".lvl-row")].map((r) => [r.dataset.key, r]));
  window.showPage("levels");
  const levels = ["a", "b", "c"].map((k) => ({ key: "id:" + k, name: "Level " + k, level_id: k, enabled: true, best: 10, attempts: 5 }));
  const list = () => { window.renderLevels(JSON.parse(JSON.stringify(levels))); return rowsOf(); };
  const kept3 = (a, b) => levels.map((l) => Boolean(a[l.key]) && a[l.key] === b[l.key]);
  const one = list(); levels[1].best = 20; const two = list(), first3 = kept3(one, two);
  two["id:c"].querySelector("[data-level-fav]").dispatchEvent(new window.Event("pointerdown", { bubbles: true }));
  levels[0].best = 30; const three = list(), then3 = kept3(two, three);
  levels.reverse(); levels.pop(); const four = list();
  refresh.levels = [first3, then3, Object.keys(four), four["id:b"] === three["id:b"]];
  // Tabs that fill the workspace: said on the box around everything.
  refresh.views = ["replay", "levels"].map((p) => { window.showView(p); return window.document.querySelector(".app").dataset.view; });
  again();
}
// Settings > Language, and its Long texts.
const longTexts = [];
if (spanish) {
  const el = (id) => window.document.getElementById(id);
  const root = window.document.documentElement;
  const look = () => longTexts.push({ button: el("sidebar-restore-btn").textContent, tab: el("nav-apps-label").textContent,
    offered: !el("long-texts-row").hidden, picked: el("set-long-texts").value, two_lines: root.classList.contains("full-texts") });
  const pick = async (id, value, done) => {
    el(id).value = value;
    el(id).dispatchEvent(new window.Event("change"));
    for (let i = 0; i < 100 && !done(); i++) await wait(50);
    await wait(50);
    look();
  };
  window.showPage("settings");
  look();
  await pick("set-language", "es", () => !el("long-texts-row").hidden);
  await pick("set-long-texts", "full", () => root.classList.contains("full-texts"));
  await pick("set-long-texts", "short", () => !root.classList.contains("full-texts"));
  await pick("set-language", "en", () => el("long-texts-row").hidden);
}
await wait(300);
window.close();
process.stdout.write(JSON.stringify({ errors, refresh, play_time: playTime, pages: pages.length, page_names: pages, store_rows: storeRows, calls: [...calls].sort(), mute_rows: muteRows, levels_text: levelsText, features_shown: featuresShown, plat_now: platNow, side_acct: sideAcct, long_texts: longTexts, addon_tabs: addonTabs }));
process.exit(0);
