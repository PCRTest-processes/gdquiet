// The inbox (the envelope at the top, app-inbox.js) on GD Quiet's page, in jsdom.
//
//   node inbox.mjs <a page folder>/index.html <data.json>
//
// data.json (made by tests/test_friends.py, from the real app): {"state": get_state(), "inbox": get_inbox()}.
// Prints {"errors": [...], "saw": {...}} as JSON.

import { readFileSync } from "node:fs";
import { errors, openPage, quiet, wait } from "./page.mjs";

const [indexPath, dataPath] = process.argv.slice(2);
const { state, inbox } = JSON.parse(readFileSync(dataPath, "utf8"));
const calls = [], saw = {};

const window = await openPage(indexPath, (name, args) => {
  if (name === "get_inbox") {
    calls.push([name, ...args]);
    const said = JSON.parse(JSON.stringify(inbox));
    inbox.items.forEach((m) => { m.new = false; });
    state.inbox[0] = inbox.requests.length;
    return said;
  }
  if (name === "clear_inbox") { calls.push([name]); inbox.items = []; return inbox; }
  if (name === "friend_act") { calls.push([name, ...args]); inbox.requests = []; state.inbox = [0, "x"]; }
  return quiet[name] ? quiet[name]() : state;
});
const id = (x) => window.document.getElementById(x), refresh = async () => { window.applyState(JSON.parse(JSON.stringify(state))); await wait(60); };
const rows = () => [...id("inbox-list").children].map((r) => [r.querySelector("b").textContent, r.querySelector("p").textContent, r.classList.contains("new")]);
const badge = () => (id("inbox-n").hidden ? "" : id("inbox-n").textContent);
const open = () => id("inbox-btn").getAttribute("aria-expanded") === "true" && !id("inbox").hidden;

await refresh();
saw.closed = [open(), badge(), id("inbox-btn").getAttribute("aria-label"), calls.length];
id("inbox-btn").click();
await wait(60);
saw.opened = [open(), rows(), id("inbox-more").textContent, calls[0]];
saw.markup = id("inbox-list").querySelectorAll("i").length;
await refresh();
saw.badge = badge();
id("inbox-more").click();
saw.all = [rows().length, id("inbox-more").textContent];
// One comes in while it's open: marked, and what was new still is.
inbox.items.unshift({ kind: "message", name: "Friend two", text: "hi", at: 1798000500, new: true });
state.inbox = [2, "more"];
await refresh();
saw.live = rows().filter((r) => r[2]).map((r) => r[1]);
[...id("inbox-list").querySelectorAll(".inbox-acts button")][0].click();
await wait(80);
saw.answered = [calls.find((c) => c[0] === "friend_act"), rows()[0][0]];
await refresh();
// Closed by Escape or a click elsewhere; nothing is marked the next time.
window.document.dispatchEvent(new window.KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
saw.escape = open();
id("inbox-btn").click();
await wait(60);
saw.again = [rows().filter((r) => r[2]).length, badge()];
id("inbox").dispatchEvent(new window.Event("pointerdown", { bubbles: true }));
const inside = open();
window.document.querySelector("main, .view").dispatchEvent(new window.Event("pointerdown", { bubbles: true }));
saw.click = [inside, open()];
id("inbox-btn").click();
await wait(60);
id("inbox-clear").click();
await wait(60);
saw.cleared = [rows().length, id("inbox-none").hidden, id("inbox-clear").hidden, id("inbox-more").textContent];
id("inbox-more").click();
saw.friends = [open(), id("view-settings").classList.contains("on")];

console.log(JSON.stringify({ errors, saw }));
process.exit(0);
