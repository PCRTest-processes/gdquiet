// "While GD Quiet was closed" on GD Quiet's page, in jsdom: the window with everything GD Quiet Watcher noted,
// as GD Quiet opens and from Settings, and the Overview's card for whoever turned that window off.
//
//   node away.mjs <a page folder>/index.html <data.json>
//
// data.json (made by tests/test_background.py, from the real app): {"state": get_state(), "details":
// get_background_details(), "view": get_background()}. Prints {"errors": [...], "saw": {...}} as JSON.

import { readFileSync } from "node:fs";
import { errors, openPage, quiet, wait } from "./page.mjs";

const [indexPath, dataPath] = process.argv.slice(2);
const data = JSON.parse(readFileSync(dataPath, "utf8"));
const state = data.state, last = state.background, settings = [], paused = [], saw = {};
let asked = 0, seen = 0;

// Another window of GD Quiet's is up as it opens (here the additional terms'): this one waits for it.
const window = await openPage(indexPath, (name, args) => {
  if (name === "get_background_details") { asked += 1; return data.details; }
  if (name === "get_background") return data.view;
  if (name === "seen_background_summary") { seen += 1; state.background = null; }
  if (name === "pause_background") paused.push(args[0]);
  if (name === "set_setting") { settings.push(args); state.cfg[args[0]] = args[1]; }
  return quiet[name] ? quiet[name]() : state;
}, (win) => { win.document.getElementById("terms-modal").hidden = false; });
const id = (x) => window.document.getElementById(x);
const refresh = async () => { window.applyState(JSON.parse(JSON.stringify(state))); await wait(80); };
const text = (el) => (el ? el.textContent : null);

await refresh();
saw.waits = [id("away-modal").hidden, asked];
id("terms-modal").hidden = true;
await refresh();
saw.opens = [id("away-modal").hidden, asked];
saw.stats = [...id("away-stats").children].map((c) => `${text(c.children[0])}: ${text(c.children[1])}`);
const levels = [...id("away-levels").querySelectorAll(".away-lv")];
saw.levels = levels.map((lv) => [lv.tagName, text(lv.querySelector(".away-name b")), ...[...lv.querySelectorAll(".away-lv-head > .away-n, .away-lv-head > .away-best")].map(text)]);
saw.coins = levels.map((lv) => text(lv.querySelector(".away-coins")) || "");
saw.pictures = id("away-levels").querySelectorAll("i:not(.away-track i, .away-face i)").length;
saw.faces = levels.map((lv) => (lv.querySelector(".away-face i") || {}).className || "");   // (none has come in from Geometry Dash here)
const runs = (lv) => [...lv.querySelectorAll(".away-run")];
saw.first = [levels[0].open, text(levels[0].querySelector(".away-gd")), runs(levels[0]).map((r) => text(r.querySelector(".away-pct"))), runs(levels[0]).map((r) => r.classList.contains("done"))];
const before = runs(levels[1]).length;
levels[1].open = true;
await wait(80);
saw.second = [before, runs(levels[1]).map((r) => text(r.querySelector(".away-pct")))];
saw.times_open = id("away-open").children.length;
saw.again = id("away-again").checked;
await refresh();
saw.still_one = asked;
id("away-ok").click();
await wait(80);
await refresh();
saw.closed = [id("away-modal").hidden, seen, id("ov-away").hidden];

// From Settings > GD Quiet Watcher, any time; and turned off there.
id("view-settings").classList.add("on");
await window.bgdLoop();
await wait(80);
id("bgd-last-show").click();
await wait(80);
saw.from_settings = [id("away-modal").hidden, asked];
id("away-again").click();
await wait(80);
saw.turned_off = settings.filter(([key]) => key.startsWith("background"));
id("away-body").dispatchEvent(new window.KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
await wait(80);
saw.escape = [id("away-modal").hidden, seen];

// Something new, with the window turned off: the card on the Overview has it.
state.background = { ...last, to: last.to + 60, popup: false };
await refresh();
saw.card_instead = [id("away-modal").hidden, id("ov-away").hidden, asked];

// Settings > Watcher: there while it's on.
settings.length = 0;
state.background = null;
await refresh();
const tab = { there: !id("nav-watcher").hidden };
id("nav-watcher").click();
await refresh();
const pause = async (until) => {   // [its buttons, what the tab says]
  data.view.paused_until = until;
  window.document.querySelector('[data-bgd-pause="' + (until ? "hour" : "") + '"]').click();
  await wait(80);
  return [[...window.document.querySelectorAll("[data-bgd-pause]")].filter((b) => !b.hidden).map(text), text(id("bgw-state")), text(id("bgd-pause-txt")) === text(id("bgw-state"))];
};
tab.paused = [await pause(Math.floor(Date.now() / 1000) + 60), await pause(0), paused];
const notes = () => [id("bgw-memory").hidden, id("bgw-no-memory").hidden];
tab.model = !id("bgw-3d").hidden;
tab.memory = notes();
window.document.querySelector('#view-watcher [data-bool-key="background_time"]').click();
await wait(80);
tab.pressed = settings.filter(([key]) => key.startsWith("background"));
Object.assign(state.cfg, { background_runs: false, background_numbers: false, background_time: false, read_coins: false });
await refresh();
tab.none = notes();
tab.coins_off = id("bgw-coins-off").hidden;
state.cfg.background_on = false;   // turned off: gone, and back in Settings
await refresh();
tab.after = [id("nav-watcher").hidden, window.document.querySelector("section.view.on").id.slice(5)];
saw.tab = tab;
window.close();
process.stdout.write(JSON.stringify({ errors, saw }));
process.exit(0);
