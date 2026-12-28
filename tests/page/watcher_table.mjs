// The window with GD Quiet open next to the Watcher, on GD Quiet's page, in jsdom: opened from Settings and from the
// Watcher's tab, and what the Watcher's side says with it off, on, paused, and with some of its switches off.
//
//   node watcher_table.mjs <a page folder>/index.html <data.json>
//
// data.json (made by tests/test_watcher_table.py, from the real app): {"state": get_state(), "background":
// get_background(), "who": [[a name, more of get_background(), more settings], ...]}. Prints {"errors", "saw"}.

import { readFileSync } from "node:fs";
import { errors, openPage, quiet, wait } from "./page.mjs";

const [indexPath, dataPath] = process.argv.slice(2);
const data = JSON.parse(readFileSync(dataPath, "utf8"));
const saw = { who: {} };
let state = data.state, background = data.background;

const window = await openPage(indexPath, (name) => (name === "get_background" ? background : quiet[name] ? quiet[name]() : state));
const id = (x) => window.document.getElementById(x);
const shown = (x) => !id(x).hidden;
const buttons = [...window.document.querySelectorAll("[data-bgc-open]")];
saw.buttons = buttons.map((b) => b.closest("section.view").id);
const says = (cell) => [...cell.children].filter((el) => !el.hidden).map((el) => el.textContent.trim() || "tick").join();

for (const [who, more, cfg] of data.who) {
  background = { ...data.background, ...more };
  state = { ...data.state, cfg: { ...data.state.cfg, ...cfg } };
  window.applyState(JSON.parse(JSON.stringify(state)));
  window.showPage("overview");
  window.showPage("settings");
  await wait(80);
  buttons[0].click();
  const cells = {};
  window.document.querySelectorAll("#bgc-table [data-bgc]").forEach((cell) => { cells[cell.dataset.bgc] = says(cell); });
  saw.who[who] = { open: shown("bgc-modal"), mine: shown("bgc-mine") ? id("bgc-mine").textContent : "", go: shown("bgc-go"), cells };
  id("bgc-x").click();
}
background = data.background;
window.showPage("overview");
window.showPage("settings");
await wait(80);
saw.closed = [!shown("bgc-modal"), window.document.activeElement === buttons[0]];
buttons[1].click();
id("bgc-body").dispatchEvent(new window.KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
saw.closed.push(!shown("bgc-modal"));
buttons[0].click();
id("bgc-table").click();   // (inside it: stays)
saw.closed.push(!shown("bgc-modal"));
id("bgc-go").click();   // (its terms, never just on)
saw.terms = [!shown("bgc-modal"), shown("bgd-modal"), id("bgd-ok").disabled];

process.stdout.write(JSON.stringify({ errors, saw }), () => process.exit(0));
