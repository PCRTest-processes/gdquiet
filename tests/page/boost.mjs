// Settings > Boost perks on GD Quiet's page, in jsdom: opened and closed, and what it says and its button
// does for someone signed out, signed in, in the GD Quiet Discord, and with the perks.
//
//   node boost.mjs <a page folder>/index.html <data.json>
//
// data.json (made by tests/test_boost_perks.py, from the real app): {"state": get_state(), "who": [[a name,
// what changes in the state], ...]}. Prints {"errors": [...], "saw": {...}} as JSON.

import { readFileSync } from "node:fs";
import { errors, openPage, quiet, wait } from "./page.mjs";

const [indexPath, dataPath] = process.argv.slice(2);
const data = JSON.parse(readFileSync(dataPath, "utf8"));
const did = [], saw = { who: {} };
let state = data.state;

const window = await openPage(indexPath, (name, args) => {
  if (name === "discord_sign_in") did.push("sign in");
  if (name === "open_url") { did.push(args[0]); return true; }
  return quiet[name] ? quiet[name]() : state;
});
const id = (x) => window.document.getElementById(x);
const shown = (x) => !id(x).hidden;

saw.last_in_settings = [...id("view-settings").querySelectorAll(".panel")].at(-1).contains(id("boost-open"));
for (const [who, more] of data.who) {
  state = { ...data.state, ...more };
  window.applyState(JSON.parse(JSON.stringify(state)));
  await wait(60);
  id("boost-open").click();
  did.length = 0;
  const button = shown("boost-go") ? id("boost-go").textContent : "";
  if (button) id("boost-go").click();
  await wait(60);
  saw.who[who] = { open: shown("boost-modal"), mine: [shown("boost-mine-free"), shown("boost-mine-boost")], button, did: [...did],
    how: shown("boost-how"), done: [...id("boost-steps").children].map((li) => li.classList.contains("done")), thanks: shown("boost-thanks") ? id("boost-thanks").textContent : "" };
  id("boost-x").click();
}
saw.closed = [!shown("boost-modal")];
id("boost-open").click();
id("boost-body").dispatchEvent(new window.KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
saw.closed.push(!shown("boost-modal"));
id("boost-open").click();
id("boost-table").click();   // (inside it: stays)
saw.closed.push(!shown("boost-modal"));
id("boost-modal").click();   // (beside it)
saw.closed.push(!shown("boost-modal"));
window.close();
process.stdout.write(JSON.stringify({ errors, saw }));
process.exit(0);
