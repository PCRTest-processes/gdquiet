// GD Quiet's two consoles (app/ui/app-console.js) in jsdom, used the way a player does: turned on in
// Settings, typed in, with its keys and its buttons.
//
//   node console.mjs <path to app/ui/index.html> <data.json>
//
// data.json (made by tests/test_page_smoke.py, from the real app): {"state": get_state(), "console":
// get_console(), "answers": {line: console_run(line)}, "staff": get_staff_console(), "staff_answers":
// {line: staff_console(line)}, "spanish": languages/es.json}. Prints {"errors": [...], and what was on
// the page} as JSON.

import { readFileSync } from "node:fs";
import { errors, note, openPage, quiet, wait } from "./page.mjs";

const [indexPath, dataPath] = process.argv.slice(2);
const data = JSON.parse(readFileSync(dataPath, "utf8"));
const saw = {};

// ---- what's made ready while GD Quiet opens, with each "preload" ----
saw.preload = {};
await Promise.all(["all", "tabs", "off"].map(async (much) => {
  const before = [], addons = [];
  let ready = false;
  const page = await openPage(indexPath, (name) => {
    if (name === "ui_ready") ready = true;
    if (!ready) before.push(name);
    return quiet[name] ? quiet[name]() : { ...data.state, cfg: { ...data.state.cfg, preload: much } };
  }, (win) => {
    win.addonsList = () => [{ id: "phone", name: "Phone" }];
    win.addonPreloadOne = async (addon) => { addons.push(addon.name); };
  });
  for (let i = 0; i < 200 && !ready; i++) await wait(50);
  saw.preload[much] = { ready, before: [...new Set(before)].sort(), addons };
  page.close();
}));

// ---- the consoles ----
const state = data.state;
const asked = [];
const live = { go: null, at: null, sent: [] };
const window = await openPage(indexPath, (name, args) => {
  if (name === "set_setting") state.cfg[args[0]] = args[1];
  if (name === "console_run" || name === "staff_console") asked.push(args[0]);
  if (name === "get_console") return state.cfg.console_on ? data.console : { on: false };
  if (name === "get_staff_console") return state.staff.developer ? data.staff : { on: false };
  if (name === "console_run") return data.answers[args[0]] || null;   // (null: it didn't answer)
  if (name === "staff_console" && args[0] === "slow") return { run: 7, out: "one\n", tail: "", at: 4, done: false, ok: false };
  if (name === "staff_console_more") return new Promise((go) => { live.go = go; live.at = args; });
  if (name === "staff_console_type" || name === "staff_console_stop") { live.sent.push([name, ...args]); return true; }
  if (name === "staff_console_complete") return ['type "a b.txt"', "type c.txt"];
  if (name === "staff_console") return data.staff_answers[args[0]] || { ok: false, out: `Unknown command: ${args[0]}` };
  if (name === "get_language_pack" && state.cfg.language === "es") return { code: "es", version: "1", strings: data.spanish };
  return quiet[name] ? quiet[name]() : state;
});
const doc = window.document;
const id = (x) => doc.getElementById(x);
const refresh = async () => { window.applyState(JSON.parse(JSON.stringify(state))); await wait(60); };
const on = (page) => id(`view-${page}`).classList.contains("on");
const key = async (el, k, more = {}) => {
  el.dispatchEvent(new window.KeyboardEvent("keydown", { key: k, bubbles: true, cancelable: true, ...more }));
  await wait(20);
};
const backquote = () => key(doc.body, "`", { ctrlKey: true, code: "Backquote" });

// One console's parts, and what a player does with them.
const console_ = (page) => {
  const view = id(`view-${page}`);
  const get = (cls) => view.querySelector(`.${cls}`);
  const box = get("con-in");
  const type = async (text) => { box.value = text; box.dispatchEvent(new window.Event("input", { bubbles: true })); await wait(10); };
  const last = () => [...view.querySelectorAll(".con-entry")].pop();
  return { view, get, box, type, last, hints: () => [...view.querySelectorAll(".con-hint")].map((h) => h.textContent),
    entries: () => view.querySelectorAll(".con-entry").length,
    said: () => (last().querySelector(".con-ans") || { textContent: "" }).textContent,
    run: async (line) => { await type(line); await key(box, "Enter"); await wait(30); } };
};

try {
  // Off: no tab, and its keys do nothing.
  await refresh();
  await backquote();
  saw.off = { tab: !id("nav-console").hidden, open: on("console"), row: !id("console-open-row").hidden };
  // Turned on in Settings.
  window.showPage("settings");
  doc.querySelector('[data-bool-key="console_on"]').click();
  await wait(100);
  await refresh();
  saw.on = { tab: !id("nav-console").hidden, row: !id("console-open-row").hidden };
  id("console-open-btn").click();
  await wait(100);
  saw.opened = on("console");

  const con = console_("console");
  saw.hello = con.get("con-hello").textContent;
  // It finishes what you type: Tab takes the first one, the arrows pick another.
  await con.type("prel");
  saw.hints = con.hints();
  saw.ghost = con.get("con-ghost").textContent;
  await key(con.box, "Tab");
  saw.finished = con.box.value;
  saw.choices = con.hints();
  for (let i = 0; i < 4; i++) await key(con.box, "ArrowDown");
  await key(con.box, "Enter");   // (takes the picked one: run by the next Enter)
  saw.picked = [con.box.value, con.entries()];
  await key(con.box, "Enter");
  await wait(50);
  saw.preload_off = { asked: asked[asked.length - 1], said: con.said(), good: Boolean(con.last().querySelector(".con-ans.good")) };
  con.view.querySelector('[data-con-side="settings"]').click();
  saw.listed = [...con.view.querySelectorAll(".con-item")].map((i) => i.textContent).find((t) => t.startsWith("preload"));

  // Every kind of answer.
  saw.answers = {};
  for (const line of Object.keys(data.answers)) {
    await con.run(line);
    saw.answers[line] = { said: con.said(), rows: con.last().querySelectorAll("tbody tr:not(.con-group)").length,
      buttons: [...con.last().querySelectorAll(".con-ans button")].map((b) => b.textContent) };
  }
  saw.pictures = con.view.querySelectorAll("img, script, iframe").length;   // (a level called "<img …>" is only its name)
  await con.run("not answered");
  saw.no_answer = con.said();
  // A command named in an answer goes in the box; a button that says what it does runs.
  await con.run("preload off");
  const before = asked.length;
  con.last().querySelector(".con-cmd").click();
  saw.clicked = [con.box.value, asked.length - before];
  await con.run("apps");
  [...con.last().querySelectorAll(".con-do")].pop().click();
  await wait(50);
  saw.did = asked[asked.length - 1];
  // Back through what was typed; Esc and Ctrl+L empty.
  await con.type("");
  await key(con.box, "ArrowUp");
  await key(con.box, "ArrowUp");
  saw.back = con.box.value;
  await key(con.box, "Escape");
  saw.escaped = con.box.value;
  await key(con.box, "l", { ctrlKey: true });
  saw.emptied = [con.entries(), Boolean(con.get("con-hello"))];
  // Its tabs, by the name on them.
  await con.run("open heart rate");
  saw.went = on("heart");
  await backquote();
  saw.key_there = on("console");
  await backquote();
  saw.key_back = on("heart");
  await backquote();

  // In Spanish: its words, never your names.
  await con.run("levels");
  state.cfg.language = "es";
  state.language_pack = { ...(state.language_pack || {}), status: "ready", version: "1" };
  await refresh();
  for (let i = 0; i < 60 && doc.documentElement.lang !== "es"; i++) await wait(50);
  await refresh();
  saw.es_redrawn = con.last().querySelector("thead").textContent;
  saw.es_names = [...con.last().querySelectorAll("tbody tr")].map((r) => r.cells[1].textContent);
  await con.run("preload off");
  saw.es_said = con.said();
  await con.run("levels");
  saw.es_new_names = [...con.last().querySelectorAll("tbody tr")].map((r) => r.cells[1].textContent);
  saw.es_times = {};
  for (const line of ["why", "errors"]) {
    await con.run(line);
    saw.es_times[line] = [...con.last().querySelectorAll("tbody time")].map((at) => at.textContent);
  }
  saw.es_box = con.box.placeholder;
  await con.type("open ");
  saw.es_tabs = con.hints();
  await con.run("open levels");   // (the English name works too)
  saw.es_went = on("levels") || con.said();

  // The Staff console: only for its role, in English, and nothing of it in the other one.
  saw.staff_hidden = id("nav-staffconsole").hidden;
  state.staff = { ...(state.staff || {}), staff: true, developer: true };
  await refresh();
  saw.staff_tab = [id("nav-staffconsole").hidden, id("nav-staffconsole").textContent.trim()];
  window.showPage("staffconsole");
  await wait(100);
  const staff = console_("staffconsole");
  saw.staff_answers = {};
  for (const line of Object.keys(data.staff_answers)) {
    await staff.run(line);
    saw.staff_answers[line] = { said: staff.said(), painted: staff.last().querySelectorAll(".con-pre span").length };
  }
  saw.staff_lines = asked.slice(-Object.keys(data.staff_answers).length);
  // A line that takes a while: what it says as it says it, typing goes to it, Ctrl+C stops it.
  await staff.run("slow");
  const said = () => staff.said();
  saw.live = [said(), staff.get("con-run").textContent, staff.get("con-mark").textContent, live.at];
  live.go({ run: 7, out: "two\n", tail: "50%", at: 8, done: false, ok: false });
  await wait(30);
  saw.live_more = [said(), live.at];
  await staff.run("hello");
  await key(staff.box, "c", { ctrlKey: true });
  saw.live_sent = live.sent;
  live.go({ run: 7, out: "^C\n", tail: "", at: 11, done: true, ok: false, prompt: "C:\\Users\\someone\\OneDrive\\Documents\\GitHub\\there>", do: "" });
  await wait(30);
  saw.live_over = [said(), staff.get("con-run").textContent, staff.get("con-mark").textContent, staff.last().querySelector(".con-ans").classList.contains("bad"), staff.get("con-mark").title];
  // Tab goes through the files, round and round.
  await staff.type("type x");
  saw.files = [];
  for (const more of [{}, {}, {}, { shiftKey: true }]) {
    await key(staff.box, "Tab", more);
    saw.files.push(staff.box.value);
  }
  // Turned off again: gone, and off its page.
  window.showPage("console");
  state.cfg.console_on = false;
  await refresh();
  saw.off_again = [id("nav-console").hidden, on("console")];
} catch (err) {
  note("the consoles", err);
}
await wait(200);
window.close();
process.stdout.write(JSON.stringify({ errors, saw }));
process.exit(0);
