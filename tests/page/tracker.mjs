// The Tracker add-on's page (addons/tracker/ui) on GD Quiet's, in jsdom, used the way a player does: every
// state it can be in, its buttons, the same in Spanish, and the note that the old tab is an add-on now.
//
//   node tracker.mjs <a page folder with the add-on in it>/index.html <data.json>
//
// data.json (made by tests/test_page_smoke.py, from the real app and add-on): {"state": get_state(),
// "addons": get_addons(), "trackers": {name: the add-on's state()}, "spanish": GD Quiet's and the
// add-on's words}. Prints {"errors": [...], and what was on the page} as JSON.

import { readFileSync } from "node:fs";
import { errors, note, openPage, quiet, wait } from "./page.mjs";

const [indexPath, dataPath] = process.argv.slice(2);
const data = JSON.parse(readFileSync(dataPath, "utf8"));
const state = data.state;
const asked = [], set = [];
let tracker = data.trackers.not_connected;
const saw = {};

const window = await openPage(indexPath, (name, args) => {
  if (name === "get_addons") return data.addons;
  if (name === "addon_call") {
    if (args[1] !== "state") asked.push([args[1], ...args[2]]);
    return tracker;
  }
  if (name === "set_setting") { set.push(args); state.cfg[args[0]] = args[1]; }
  if (name === "get_language_pack" && state.cfg.language === "es") return { code: "es", version: "1", strings: data.spanish };
  return quiet[name] ? quiet[name]() : state;
});
const doc = window.document;
const id = (x) => doc.getElementById(x);
const refresh = async () => { window.applyState(JSON.parse(JSON.stringify(state))); await wait(60); };
const on = (page) => id(`view-${page}`).classList.contains("on");
for (let i = 0; i < 100 && !id("view-tracker"); i++) await wait(50);
await wait(100);

const view = id("view-tracker");
const text = (x) => id(x).textContent;
const button = (words, box = view) => [...box.querySelectorAll("button")].find((b) => b.textContent === words);
// (Synced 11 minutes ago each time it's shown, however long the test takes: on a busy PC it had become 12.)
const show = async (name) => {
  tracker = data.trackers[name];
  if (tracker.last_sync) tracker.last_sync = Date.now() / 1000 - 670;
  await window.trkLoad();
  await wait(60);
};
const press = async (words, box) => {
  const before = asked.length;
  button(words, box).click();
  await wait(60);
  return asked.slice(before);
};
const type = (label, words) => { view.querySelector(`input[aria-label="${label}"]`).value = words; };
const look = () => ({
  hero: text("trk-hero-big"), look: id("trk-hero").className.replace("trk-hero ", ""), over: text("trk-hero-k"),
  steps: ["trk-google", "trk-sheet", "trk-sync"].map((x) => [id(x).textContent, id(x).classList.contains("off")]),
  done: [...view.querySelectorAll("#trk-rail .trk-node")].filter((n) => n.classList.contains("done")).length,
  sync: [...id("trk-sync").querySelectorAll("button")].map((b) => !b.disabled),
  status: text("trk-status"), bars: view.querySelectorAll(".trk-bar").length, ghosts: view.querySelectorAll(".trk-bar.ghost").length,
  stats: ["levels", "rows", "beaten", "sync"].map((x) => text(`trk-stat-${x}`)), changes: text("trk-changes"),
});
// Everything the view says, apart from names (they're never translated).
const words = () => {
  const out = [], walk = (el) => {
    if (el.hasAttribute("data-no-i18n") || ["STYLE", "SCRIPT", "SVG", "svg"].includes(el.tagName)) return;
    for (const a of ["title", "placeholder", "aria-label"]) if (el.getAttribute(a)) out.push(el.getAttribute(a));
    for (const c of el.childNodes) c.nodeType === 3 ? c.data.trim() && out.push(c.data.trim()) : c.nodeType === 1 && walk(c);
  };
  walk(view);
  return [...new Set(out)];
};
const point = async (n) => {
  view.querySelectorAll(".trk-bar")[n].dispatchEvent(new window.Event("pointerenter"));
  await wait(30);
  return text("trk-pick");
};

try {
  // ---- the note, for who had the old tab connected ----
  window.showPage("overview");
  const banner = id("tracker-banner");
  saw.note = [banner.classList.contains("show")];
  state.cfg.tracker_note = true;
  await refresh();
  saw.note.push(banner.classList.contains("show"));
  id("tracker-banner-open").click();
  await wait(60);
  saw.opened = on("addons");
  id("tracker-banner-hide").click();
  await wait(60);
  saw.note.push(banner.classList.contains("show"));
  saw.got_it = set.splice(0);

  // ---- every state it can be in ----
  window.showPage("tracker");
  await wait(60);
  saw.tab = [on("tracker"), doc.querySelector('nav button[data-page="tracker"]').textContent.trim()];
  saw.looks = {};
  for (const name of Object.keys(data.trackers)) {
    await show(name);
    saw.looks[name] = look();
  }

  // ---- its buttons ----
  saw.pressed = {};
  await show("not_connected");
  saw.pressed.connect = await press("Connect Google");
  await show("signing_in");
  saw.pressed.cancel = await press("Cancel");
  await show("no_sheet");
  saw.pressed.make = await press("Make sheet");
  type("New sheet's name", "My 2027 levels");
  await window.trkLoad();   // (it looks again every 3 seconds)
  saw.pressed.make_named = await press("Make sheet");
  type("Link to your sheet", "https://docs.google.com/spreadsheets/d/abc/edit");
  saw.pressed.use = await press("Connect", id("trk-sheet"));
  await show("ok");
  for (const words_ of ["Open", "Use a different sheet", "Sync now", "Check what would change", "Disconnect"]) saw.pressed[words_] = await press(words_);
  const tabs = view.querySelector('select[aria-label="Tab of the sheet"]');
  saw.tabs = [...tabs.options].map((o) => [o.value, o.selected]);
  tabs.value = "Notes";
  tabs.dispatchEvent(new window.Event("change"));
  await wait(60);
  saw.pressed.tab = asked.slice(-1);
  view.querySelector('[data-bool-key="tracker_fill_best"]').click();
  await wait(60);
  for (const [x, value] of [["trk-add", "demons"], ["trk-when", "every_10"]]) {
    id(x).value = value;
    id(x).dispatchEvent(new window.Event("change"));
    await wait(60);
  }
  saw.set = set.splice(0);
  saw.points = [await point(0), await point(1)];
  view.querySelectorAll(".trk-bar")[1].dispatchEvent(new window.Event("pointerleave"));
  saw.points.push(text("trk-pick"));
  saw.pictures = view.querySelectorAll("img").length;

  // ---- in Spanish ----
  state.cfg.language = "es";
  state.language_pack = { ...(state.language_pack || {}), status: "ready", version: "1" };
  await refresh();
  await wait(300);
  saw.es = {};
  for (const name of Object.keys(data.trackers)) {
    await show(name);
    saw.es[name] = { words: words(), look: look() };
  }
  await show("no_sheet");
  type("Nombre de la hoja nueva", "");
  saw.es_made = (await press("Crear hoja"))[0];
  await show("ok");
  saw.es_points = [await point(0), await point(1)];
  state.cfg.tracker_note = true;
  await refresh();
  saw.es_note = banner.textContent.replace(/\s+/g, " ").trim();
} catch (err) {
  note("the Tracker", err);
}
window.close();
process.stdout.write(JSON.stringify({ errors, saw }));
process.exit(0);
