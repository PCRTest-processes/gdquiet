// The additional terms on GD Quiet's page, in jsdom, used the way a player does: the note at the top, the
// dialog, "Not now", "I agree", the links to the website, and the same in Spanish.
//
//   node terms.mjs <a page folder>/index.html <data.json>
//
// data.json (made by tests/test_terms.py, from the real app): {"state": get_state(), "terms": get_terms(),
// "spanish": GD Quiet's words}. Prints {"errors": [...], "saw": {...}} as JSON.

import { readFileSync } from "node:fs";
import { errors, openPage, quiet, wait } from "./page.mjs";

const [indexPath, dataPath] = process.argv.slice(2);
const data = JSON.parse(readFileSync(dataPath, "utf8"));
const state = data.state, opened = [], agreed = [], saw = {};

const window = await openPage(indexPath, (name, args) => {
  if (name === "get_terms") return data.terms;
  if (name === "accept_terms") { agreed.push(args[0]); state.terms_new = []; }
  if (name === "open_url") { opened.push(args[0]); return true; }
  if (name === "get_language_pack" && state.cfg.language === "es") return { code: "es", version: "1", strings: data.spanish };
  return quiet[name] ? quiet[name]() : state;
});
const id = (x) => window.document.getElementById(x);
const refresh = async () => { window.applyState(JSON.parse(JSON.stringify(state))); await wait(60); };
const press = async (x) => { id(x).click(); await wait(60); };
const note = () => [id("terms-banner").classList.contains("show"), id("terms-banner-what").textContent];
const list = () => [...id("terms-list").children].map((e) => `${e.tagName}: ${e.textContent}`);

const titles = state.terms_new;
state.terms_new = [];
await refresh();
saw.nothing_new = note();
state.terms_new = titles;
await refresh();
saw.note = note();
await press("terms-banner-read");
saw.open = !id("terms-modal").hidden;
saw.list = list();
saw.pictures = id("terms-list").querySelectorAll("img").length;
await press("terms-all");
await press("terms-later");
saw.later = [id("terms-modal").hidden, note()[0], agreed.length];
await press("terms-banner-read");
id("terms-list").dispatchEvent(new window.KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
saw.escape = id("terms-modal").hidden;
await press("terms-banner-read");
await press("terms-ok");
await refresh();
saw.agreed = [id("terms-modal").hidden, note()[0], agreed];
await press("trouble-terms-btn");
saw.opened = opened;
state.cfg.language = "es";
state.terms_new = titles;
await refresh();
await wait(200);
await press("terms-banner-read");
saw.spanish = [id("terms-title").textContent, id("terms-ok").textContent, list()];
window.close();
process.stdout.write(JSON.stringify({ errors, saw }));
process.exit(0);
