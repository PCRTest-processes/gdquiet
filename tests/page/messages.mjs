// Settings > Messages on GD Quiet's page, in jsdom: there only while messages are on, and what each thing
// on it saves. The screens are made up: two next to each other, Geometry Dash on the first.
//
//   node messages.mjs <a page folder>/index.html <data.json>
//
// data.json (made by tests/test_popup.py, from the real app): {"state": get_state(), "view": get_popup_place()}.
// Prints {"errors": [...], "saw": {...}} as JSON.

import { readFileSync } from "node:fs";
import { errors, openPage, quiet, wait } from "./page.mjs";

const [indexPath, dataPath] = process.argv.slice(2);
const { state, view } = JSON.parse(readFileSync(dataPath, "utf8"));
const saved = [], saw = {};
let answer = null;   // (what changes about the answer to a save)

const window = await openPage(indexPath, (name, args) => {
  if (name === "get_popup_place") return view;
  if (name === "set_popup_place") {
    saved.push(args);
    Object.assign(view, { picked: args[0], at: args[1].length ? args[1] : null, size: args[2] });
    if (answer) answer();
    return view;
  }
  return quiet[name] ? quiet[name]() : state;
});
const id = (x) => window.document.getElementById(x);
const refresh = async () => { window.applyState(JSON.parse(JSON.stringify(state))); await wait(80); };
window.HTMLElement.prototype.setPointerCapture = () => {};
const mouse = (what, el, x, y) => el.dispatchEvent(new window.MouseEvent(what, { bubbles: true, button: 0, clientX: x, clientY: y }));

state.cfg.popup_on = false;
await refresh();
saw.off = [id("nav-messages").hidden, id("msg-open-btn").hidden];
state.cfg.popup_on = true;
await refresh();
saw.on = [id("nav-messages").hidden, id("msg-open-btn").hidden];
id("msg-open-btn").click();
await wait(150);
const screens = () => [...window.document.querySelectorAll(".msg-mon")];
saw.screens = screens().map((el) => [el.getAttribute("aria-label"), el.classList.contains("on")]);
saw.name = id("msg-name").textContent;
saw.message = [id("msg-note").textContent, id("msg-card").textContent];
saw.follow = id("msg-follow").classList.contains("on");
screens()[1].click();
await wait(80);
saw.big = id("msg-name").textContent;
saw.picked = [screens().map((el) => el.classList.contains("on")), id("msg-follow").classList.contains("on"), id("msg-when-other").hidden];
screens()[0].click();
await wait(80);
// Dragged to near its top left: it goes right into the corner, with a line each way while it's held.
const by = 640 / 1920, note = id("msg-note");
mouse("pointerdown", note, 30 * by, 1000 * by);
mouse("pointermove", note, 400 * by, 300 * by);
saw.lines = [[id("msg-guide-x").hidden, id("msg-guide-y").hidden]];
mouse("pointermove", note, 40 * by, 60 * by);
saw.lines.push([id("msg-guide-x").hidden, id("msg-guide-y").hidden]);
mouse("pointerup", note, 40 * by, 60 * by);
await wait(80);
saw.lines.push([id("msg-guide-x").hidden, id("msg-guide-y").hidden]);
id("msg-size").value = "150";
id("msg-size").dispatchEvent(new window.Event("input"));
id("msg-size").dispatchEvent(new window.Event("change"));
await wait(80);
saw.size = id("msg-pct").textContent;
id("msg-follow").click();
await wait(80);
const press = () => id("msg-note").dispatchEvent(new window.KeyboardEvent("keydown", { key: "ArrowRight", bubbles: true }));
press();
await wait(350);
id("msg-reset").click();
await wait(80);
saw.saved = saved.splice(0);
// Four quick presses: four steps, saved once.
press(); press(); press(); press();
await wait(350);
saw.presses = saved.splice(0);
// The slider away and back where it started: the browser sends no "change" then, and the tab goes on.
const slide = (to) => { id("msg-size").value = String(to); id("msg-size").dispatchEvent(new window.Event("input")); };
slide(130);
slide(100);
mouse("pointerup", window.document.body, 0, 0);
await wait(50);
screens()[1].click();
await wait(80);
saw.back = [id("msg-pct").textContent, id("msg-name").textContent, saved.splice(0)];
// The picked screen unplugged: another size and another spot don't forget it, following the game does.
const real = Object.assign({}, view);
const unplug = () => Object.assign(view, { picked: "", gone: "s1" });
answer = unplug;
screens()[1].click();
await wait(80);
saved.length = 0;
saw.gone = [id("msg-gone").hidden, id("msg-follow").classList.contains("on")];
slide(120);
id("msg-size").dispatchEvent(new window.Event("change"));
await wait(80);
press();
await wait(350);
id("msg-follow").click();
await wait(80);
saw.kept = saved.splice(0).map((args) => args[0]);
// What it says about when they come up: on the game's screen, on another one, and while the game is closed.
const says = () => ["game", "other", "any"].filter((one) => !id(`msg-when-${one}`).hidden).join();
saw.says = [];
for (const [picked, game] of [["", "s0"], ["s0", "s0"], ["s1", "s0"], ["s1", ""], ["", ""]]) {
  answer = () => Object.assign(view, real, { picked, game, gone: "" });
  id("msg-reset").click();
  await wait(80);
  saw.says.push(says());
}
state.cfg.popup_on = false;
await refresh();
saw.after = [id("nav-messages").hidden, window.document.querySelector("section.view.on").id.slice(5)];

process.stdout.write(JSON.stringify({ errors, saw }), () => process.exit(0));
