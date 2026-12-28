// GD Quiet page script: the console (Settings > Console, off until it's turned on there:
// app_console.py) and the Staff console (app_staff_console.py). They share this look and these
// keys; each has its own commands, and neither can run the other's.
//
// An answer comes in parts: a text with its blanks kept apart, rows, a table, a setting, all of
// them, the commands, or some to pick from. GD Quiet's own words are put in the player's language
// here; names, numbers and what's typed never are, so the answers are kept out of the page's own
// translating (data-no-i18n). The Staff console answers in plain text, in English, and works like a
// Command Prompt: it has a folder, a line that takes a while shows what it says as it says it, what's
// typed meanwhile goes to it, and Ctrl+C stops it.
//
// A command named in an answer or in the list goes in the box when it's clicked, for you to run.
// Only a button that says what it does (Add, Run now, a setting's choices) runs right away.

const CON_KEEP = 200;          // answers kept on the page
const CON_PAST = 100;          // lines the arrows go back through
const CON_HINTS = 8;           // how many it offers as you type
const CON_SLOW_MS = 300;       // "Working…" only when it takes longer than this
const CON_PAINT_MAX = 20000;   // a longer answer of the Staff console stays in one colour
const CON_TEXT_MAX = 300000;   // characters of one answer kept on the page (the start goes first)
const CON_PROMPT_MAX = 40;     // a longer folder is shown from its end

const CONSOLES = {
  console: { about: (a) => a.get_console(), ask: (a, line) => a.console_run(line),
    start: ["help", "settings", "status", "why", "apps"] },
  staffconsole: { staff: true, about: (a) => a.get_staff_console(), ask: (a, line) => a.staff_console(line),
    start: ["help", "status", "errors", "server", "dir"] },
};

// ---- words and values ----

// A text of GD Quiet's own in the player's language, its blanks still in it.
function conWords(con, english) {
  const table = con.staff || i18nLang === "en" ? null : i18nData(i18nLang);
  return (table && english && (table[english] || t(english))) || english || "";
}

// The same, on the page: each {n} is what `args` has for it.
function conFill(con, el, english, args) {
  conWords(con, english).split(/\{(\d+)\}/).forEach((bit, i) => {
    if (i % 2) el.append(conValue(con, (args || [])[Number(bit)]));
    else if (bit) el.append(bit);
  });
  return el;
}

function conSay(text, args, tone) {
  return { kind: "text", t: text, a: args || [], tone: tone || "" };
}

// What goes in a blank or a cell: a name or a number as it is; a command or a tab to click; a
// time; an on/off square; or a text of GD Quiet's own.
function conValue(con, v) {
  if (v === null || v === undefined || v === "") return document.createTextNode("");
  if (typeof v !== "object") return hrEl("span", typeof v === "number" ? v.toLocaleString(i18nLocale()) : v, "con-v");
  if (v.cmd) return v.t ? conButton("con-do", conWords(con, v.t), () => conRun(con, v.cmd)) : conButton("con-cmd", v.cmd.trim(), () => conType(con, v.cmd));
  if (v.page) return conButton("con-tab", searchPageName(v.page) || v.page, () => showPage(v.page));
  if (v.at) return conTime(new Date(v.at * 1000), v.day ? { month: "short", day: "numeric" } : { second: "2-digit" }, "con-v");
  if ("on" in v) {
    const lamp = hrEl("span", undefined, "con-lamp" + (v.on ? " on" : ""));
    lamp.append(document.createElement("i"));
    if (v.t.trim()) {
      lamp.append(conWords(con, v.t));
    } else {
      lamp.setAttribute("role", "img");
      lamp.setAttribute("aria-label", conWords(con, v.on ? "On" : "Off"));
    }
    return lamp;
  }
  return conFill(con, document.createElement("span"), v.t, v.a);
}

// A time the way the player's language writes it, with what `more` adds to the hour and minute.
function conTime(date, more, cls) {
  const el = hrEl("time", date.toLocaleString(i18nLocale(), { hour: "numeric", minute: "2-digit", ...more }), cls);
  el.dateTime = date.toISOString();
  return el;
}

function conButton(cls, text, click) {
  const b = hrEl("button", text, cls);
  b.type = "button";
  b.addEventListener("click", click);
  return b;
}

// How to type a command, its blanks ("<app>") apart from the rest.
function conUse(con, use) {
  const el = document.createElement("span");
  use.split(/(<[^>]*>|\[[^\]]*\])/).forEach((bit, i) => {
    if (i % 2) el.append(hrEl("span", conWords(con, bit), "con-blank"));
    else if (bit) el.append(bit);
  });
  return el;
}

// What of it goes in the box: all of it, up to its first blank.
function conStart(use) {
  return use.replace(/\s*[<[].*$/, " ");
}

// ---- the parts of an answer ----

function conTable(con, cls, columns, lines, right) {
  const table = hrEl("table", undefined, "con-table" + (cls ? ` ${cls}` : ""));
  if (columns) {
    const head = table.createTHead().insertRow();
    columns.forEach((c, i) => {
      const th = hrEl("th", conWords(con, c), right.includes(i) ? "n" : "");
      th.scope = "col";
      head.append(th);
    });
  }
  const body = table.createTBody();
  lines.forEach((line) => {
    const row = body.insertRow();
    if (line.group) {   // (a heading, over the lines after it)
      const th = hrEl("th", conWords(con, line.group));
      th.colSpan = line.span;
      th.scope = "rowgroup";
      row.className = "con-group";
      row.append(th);
      return;
    }
    line.forEach((cell, i) => {
      const td = row.insertCell();
      if (right.includes(i)) td.className = "n";
      td.append(cell instanceof Node ? cell : conValue(con, cell));
    });
  });
  return table;
}

// Commands or settings under the names of their groups, one table so they line up.
function conGrouped(con, groups) {
  return conTable(con, "con-list-table", null, groups.flatMap(([group, lines]) => (group ? [{ group, span: lines[0].length }, ...lines] : lines)), []);
}

const CON_PARTS = {
  text: (con, p) => conFill(con, hrEl("p", undefined, "con-text" + (p.tone ? ` ${p.tone}` : "")), p.t, p.a),
  rows: (con, p) => conTable(con, "con-rows", null, p.rows.map(([label, value]) => [hrEl("span", conWords(con, label), "con-k"), value]), []),
  table: (con, p) => conTable(con, "", p.columns, p.rows, p.right || []),
  try: (con, p) => {
    const box = hrEl("div", undefined, "con-try");
    if (p.t) box.append(hrEl("span", conWords(con, p.t)));
    p.cmds.forEach((line) => box.append(conButton("con-do", line, () => conRun(con, line))));
    return box;
  },
  commands: (con, p) => conGrouped(con, p.groups.map((g) => [g.group,
    conJoined(g.forms).map(([uses, what]) => [conUses(con, uses), hrEl("span", conWords(con, what), "con-why")])])),
  setting: (con, p) => conCard(con, p),
  settings: (con, p) => {
    const groups = p.groups.map((g) => [g.group, conFound(con, g.rows, p.find)]).filter(([, rows]) => rows.length);
    if (!groups.length) return CON_PARTS.text(con, conSay("No setting has {0} in its name or in what it does.", [p.find], "bad"));
    return conGrouped(con, groups.map(([name, rows]) => [name,
      rows.map((s) => [conButton("con-cmd", s.name, () => conType(con, `${s.name} `)), conNow(con, s.name), hrEl("span", conWords(con, s.what), "con-why")])]));
  },
  plain: (con, p) => conPaint(hrEl("pre", undefined, "con-pre"), p.text),
  live: (con, p) => p.el,
};

// The ways to type one command, on their own lines ("watch on", "watch off").
function conUses(con, uses) {
  const box = hrEl("span", undefined, "con-uses");
  uses.forEach((use) => {
    const b = conButton("con-cmd", "", () => conType(con, conStart(use)));
    b.append(conUse(con, use));
    box.append(b);
  });
  return box;
}

// Forms that do the same, together: [[["watch on", "watch off"], what]].
function conJoined(forms) {
  const out = [];
  forms.forEach(([use, what]) => {
    const last = out[out.length - 1];
    if (last && last[1] === what) last[0].push(use);
    else out.push([[use], what]);
  });
  return out;
}

// The settings with every word of `text` in their name or in what they do (as the player reads it).
function conFound(con, rows, text) {
  const words = searchFold(text).split(/\s+/).filter(Boolean);
  return rows.filter((s) => {
    const all = searchFold(`${s.name} ${conWords(con, s.what)}`);
    return words.every((w) => all.includes(w));
  });
}

// One setting (its name was just typed): what it does, what it's set to now, and its choices to click.
function conCard(con, s) {
  const card = hrEl("div", undefined, "con-card");
  card.append(hrEl("p", conWords(con, s.what), "con-why"));
  const row = hrEl("div", undefined, "con-set");
  if (s.choices.length) {
    const pick = hrEl("span", undefined, "con-pick");
    pick.setAttribute("role", "group");
    pick.setAttribute("aria-label", s.name);
    s.choices.forEach((choice) => {
      const b = conButton("", choice + s.unit, () => conRun(con, `${s.name} ${choice}`));
      b.dataset.conSet = s.name;
      b.dataset.conPick = choice;
      conShowNow(con, b);
      pick.append(b);
    });
    row.append(pick);
  } else {
    const now = conButton("con-num", "", () => conType(con, `${s.name} `));
    now.append(conNow(con, s.name));
    row.append(now, conFill(con, hrEl("span", undefined, "con-note"), "A number from {0} to {1}.", [`${s.low}`, `${s.high}${s.unit}`]));
  }
  row.append(conFill(con, hrEl("span", undefined, "con-note"), "Default: {0}", [s.start + s.unit]));
  card.append(row);
  return card;
}

// What a setting is set to: every one of these on the page follows it as it changes.
function conNow(con, name) {
  const el = hrEl("span", undefined, "con-now");
  el.dataset.conSet = name;
  conShowNow(con, el);
  return el;
}

function conShowNow(con, el) {
  const s = con.cards[el.dataset.conSet] || {};
  const now = con.values[el.dataset.conSet];
  if (el.dataset.conPick !== undefined) {
    el.classList.toggle("on", el.dataset.conPick === now);
    el.setAttribute("aria-pressed", String(el.dataset.conPick === now));
  } else {
    el.textContent = (now === undefined ? "" : now) + (s.unit || "");
    el.classList.toggle("changed", now !== s.start);
  }
}

// The Staff console's answers: JSON in a few plain colours, the log's warnings and errors marked.
function conPaint(pre, text) {
  if (text.length > CON_PAINT_MAX) {
    pre.textContent = text;
    return pre;
  }
  const json = /^\s*[[{"]/.test(text);
  const re = json ? /("(?:\\.|[^"\\])*")(\s*:)?|\b(?:true|false|null)\b|-?\b\d+(?:\.\d+)?(?:e[-+]?\d+)?\b/gi : /\b(?:ERROR|CRITICAL|WARNING)\b/g;
  let at = 0;
  for (const m of text.matchAll(re)) {
    if (m.index > at) pre.append(text.slice(at, m.index));
    const cls = !json ? (m[0] === "WARNING" ? "warn" : "bad") : m[2] ? "key" : m[1] ? "str" : "num";
    pre.append(hrEl("span", m[1] || m[0], cls));
    if (m[2]) pre.append(m[2]);
    at = m.index + m[0].length;
  }
  pre.append(text.slice(at));
  return pre;
}

// ---- what was typed, and its answer ----

function conDraw(con, entry) {
  const el = hrEl("div", undefined, "con-entry");
  const head = hrEl("div", undefined, "con-head");
  const typed = conButton("con-typed", "", () => conType(con, entry.line));
  if (con.staff) typed.dataset.prompt = conShort(entry.prompt);
  typed.title = conWords(con, "Put it back in the box");
  const cut = entry.line.search(/\s/);
  typed.append(hrEl("b", cut < 0 ? entry.line : entry.line.slice(0, cut)), cut < 0 ? "" : entry.line.slice(cut));
  const copy = conButton("con-copy", conWords(con, "Copy"), async () => conCopied(copy, await copyText(conText(entry)), (s) => conWords(con, s)));
  head.append(typed, copy, conTime(entry.at, {}, "con-at"));
  el.append(head);
  const res = entry.res;
  if (!res && entry.slow) {
    el.append(hrEl("div", conWords(con, "Working…"), "con-ans con-wait"));
  } else if (res && res.parts.length) {
    const good = res.parts.some((p) => p.tone === "good");
    const ans = hrEl("div", undefined, "con-ans" + (!res.ok ? " bad" : good ? " good" : ""));
    res.parts.forEach((p) => { if (CON_PARTS[p.kind]) ans.append(CON_PARTS[p.kind](con, p)); });
    el.append(ans);
  }
  if (entry.el && entry.el.isConnected) entry.el.replaceWith(el);
  entry.el = el;
  return el;
}

function conText(entry) {
  const ans = entry.el && entry.el.querySelector(".con-ans");
  return `${entry.prompt || "› "}${entry.line}\n${ans ? ans.innerText || ans.textContent : ""}`.trim();
}

function conCopied(btn, ok, words) {
  btn.textContent = words(ok ? "Copied" : "Couldn't copy");
  setTimeout(() => { btn.textContent = words("Copy"); }, 1500);
}

// Before anything is typed: a few to begin with, and the keys.
function conHello(con) {
  const box = hrEl("div", undefined, "con-hello");
  const first = con.staff ? conSay(con.owner ? "GD Quiet's commands, and everything Windows' Command Prompt runs. They go together: log 500 | findstr ERROR"
    : "GD Quiet's commands, and a look at its own folders. It asks before it changes something.")
    : conSay("Type what you want and press Enter. Click one of these to put it in the box:");
  const known = (name) => con.words.find((w) => w.name === name) || con.cards[name];
  const keys = hrEl("p", undefined, "con-keys");
  [[["Tab"], "finishes it"], [["↑", "↓"], "what you typed before"], [["Ctrl", "L"], "empties this"],
    ...(con.staff ? [[["Ctrl", "C"], "stops what's running"], [["Shift", "Enter"], "another line"]] : [])].forEach(([caps, what]) => {
    const one = document.createElement("span");
    caps.forEach((cap) => one.append(hrEl("kbd", cap)));
    one.append(conWords(con, what));
    keys.append(one);
  });
  box.append(CON_PARTS.text(con, first), conTable(con, "con-list-table", null, con.start.filter(known).map((name) =>
    [conButton("con-cmd", name, () => conType(con, name)), hrEl("span", conWords(con, known(name).what), "con-why")]), []), keys);
  return box;
}

function conRedraw(con) {
  con.out.setAttribute("aria-label", conWords(con, "Answers"));
  con.hintBox.setAttribute("aria-label", conWords(con, "Suggestions"));
  if (con.entries.length) con.out.replaceChildren(...con.entries.map((entry) => conDraw(con, entry)));
  else con.out.replaceChildren(conHello(con));
  con.out.scrollTop = con.out.scrollHeight;
  conSide(con);
  conTyped(con);
}

function conClear(con) {
  con.entries = [];
  con.out.replaceChildren(conHello(con));
}

async function conRun(con, typed) {
  const line = String(typed || "").trim();
  if (!line) return;
  if (con.past[con.past.length - 1] !== line) con.past.push(line);
  if (con.past.length > CON_PAST) con.past.shift();
  con.pastAt = -1;
  if (/^(clear|cls)$/i.test(line)) {
    conClear(con);
    return;
  }
  const entry = { line, prompt: con.prompt, at: new Date(), res: null, slow: false, el: null };
  if (!con.entries.length) con.out.replaceChildren();
  con.entries.push(entry);
  if (con.entries.length > CON_KEEP) con.entries.shift().el.remove();
  con.out.append(conDraw(con, entry));
  conShowEnd(con, entry);
  const slow = setTimeout(() => { entry.slow = true; conDraw(con, entry); conShowEnd(con, entry); }, CON_SLOW_MS);
  let res = null;
  try {
    res = await con.ask(api(), line);
  } catch (_) { /* (said below) */ }
  clearTimeout(slow);
  if (con.staff && res && res.run && !res.done) {
    conLive(con, entry, res);
    return;
  }
  if (con.staff && res) conPrompt(con, res.prompt);
  if (res && res.do === "clear") conClear(con);
  if (!con.entries.includes(entry)) return;   // (emptied since)
  entry.res = conAnswer(con, line, res);
  if (res && res.names) con.names = res.names;
  if (res && res.values) conValues(con, res.values);
  conDraw(con, entry);
  conShowEnd(con, entry);
  if (res && res.do === "reload") setTimeout(() => location.reload(), 300);
}

// ---- the Staff console's running line ----

// "C:\…\GitHub\gdquiet>": of a long folder, the end is what tells you where you are (the box's tooltip and
// what's copied have all of it).
function conShort(prompt) {
  const parts = String(prompt || "").split("\\");
  return parts.length > 3 && prompt.length > CON_PROMPT_MAX ? [parts[0], "…", ...parts.slice(-2)].join("\\") : String(prompt || "");
}

function conPrompt(con, prompt) {
  if (prompt) con.prompt = prompt;
  con.mark.textContent = con.live ? "" : conShort(con.prompt);
  con.mark.title = con.live ? "" : con.prompt;
  con.runBtn.textContent = con.live ? "Stop" : "Run";
  con.input.placeholder = con.live ? "Type to what's running, or Ctrl+C to stop it" : "Type a command";
}

// It takes longer: what it says is shown as it comes, until it's over.
async function conLive(con, entry, res) {
  const pre = hrEl("pre", undefined, "con-pre");
  const said = document.createTextNode(""), tail = document.createTextNode("");
  pre.append(said, tail);
  entry.res = { ok: true, parts: [{ kind: "live", el: pre }] };
  conDraw(con, entry);
  con.live = { run: res.run, entry };
  conPrompt(con);
  conTyped(con);
  let at = 0, missed = 0;
  while (res) {
    // (Only follows the end while you're there: scroll up and it stays where you are.)
    const end = con.out.scrollTop + con.out.clientHeight > con.out.scrollHeight - 30;
    if (res.out) said.appendData(res.out);
    if (said.length > CON_TEXT_MAX) said.deleteData(0, said.length - CON_TEXT_MAX);
    if (tail.data !== (res.tail || "")) tail.data = res.tail || "";
    if (end && con.entries.includes(entry)) con.out.scrollTop = con.out.scrollHeight;
    if (res.done) break;
    if (!res.out && res.at === at) await new Promise((go) => { setTimeout(go, 50); });   // (nothing new)
    at = res.at || at;
    try {
      res = await api().staff_console_more(con.live.run, at);
      missed = 0;
    } catch (_) {
      if (++missed > 5) break;
      res = {};
      await new Promise((go) => { setTimeout(go, 300); });
    }
  }
  con.live = null;
  entry.res = conAnswer(con, entry.line, { ok: Boolean(res && res.ok), out: said.data });
  if (con.entries.includes(entry)) {
    const top = con.out.scrollTop, end = top + con.out.clientHeight > con.out.scrollHeight - 30;
    conDraw(con, entry);
    con.out.scrollTop = end ? con.out.scrollHeight : top;
  }
  if (res && res.do === "clear") conClear(con);
  conPrompt(con, res && res.prompt);
  conTyped(con, true);
}

function conStop(con) {
  if (con.live) api().staff_console_stop(con.live.run);
}

// Tab, for a file or a folder: again and again through the ones that fit, as in a Command Prompt.
async function conFiles(con, back) {
  const input = con.input, now = input.value;
  let on = con.files;
  if (!on || on.shown !== now) {
    const lines = await api().staff_console_complete(now);
    if (input.value !== now || !lines.length) return;
    on = con.files = { lines, at: back ? 0 : -1 };
  }
  on.at = (on.at + (back ? -1 : 1) + on.lines.length) % on.lines.length;
  on.shown = input.value = on.lines[on.at];
  conTyped(con, true);
}

// What the app said, as parts (the page does `open` itself: it knows its tabs).
function conAnswer(con, line, res) {
  if (!res) return { ok: false, parts: [conSay("GD Quiet didn't answer. Try it again.", [], "bad")] };
  if (con.staff) {
    if (line.toLowerCase() === "help" && res.ok) return { ok: true, parts: [{ kind: "commands", groups: con.commands }] };
    return { ok: res.ok, parts: res.out ? [{ kind: "plain", text: String(res.out).replace(/\n$/, "") }] : [] };
  }
  if (res.do === "open") return conOpenTab(res.arg || "");
  return { ok: res.ok, parts: res.parts || [] };
}

// The newest answer in view: all of it, or from its first line when it's taller than the console.
function conShowEnd(con, entry) {
  const tall = entry.el.offsetHeight > con.out.clientHeight;
  con.out.scrollTop = tall ? entry.el.offsetTop : con.out.scrollHeight;
}

function conValues(con, values) {
  con.values = values;
  [con.out, con.list].forEach((box) => box.querySelectorAll("[data-con-set]").forEach((el) => conShowNow(con, el)));
}

// ---- open <tab> ----

// The tabs on the left now: what each is called here and in English, and the one it's under.
function conTabs() {
  const tab = (b, page) => {
    const node = (b.querySelector("span") || b).firstChild;
    const seen = i18nText.get(node);
    const name = node.data.trim();
    const parent = b.dataset.parent === "detection" ? $("nav-detection") : navButton(b.dataset.parent || "");
    return { page, name, english: seen && node.data === seen[1] ? seen[0].trim() : name,
      under: parent ? parent.querySelector("span").firstChild.data.trim() : "" };
  };
  const reads = navDetectionPage();   // (Detection has no page of its own)
  return [...[...document.querySelectorAll("nav button[data-page]")].filter((b) => navAvailable(b.dataset.page)).map((b) => tab(b, b.dataset.page)),
    ...(reads ? [tab($("nav-detection"), reads)] : [])];
}

function conFindTab(text) {
  const want = searchFold(text).trim();
  const tabs = conTabs().map((tab) => [tab, [tab.page, searchFold(tab.name), searchFold(tab.english)]]);
  const hit = tabs.find(([, names]) => names.includes(want)) || tabs.find(([, names]) => names.some((n) => n.startsWith(want)))
    || tabs.find(([, names]) => names.some((n) => n.includes(want)));
  return hit ? hit[0] : null;
}

function conOpenTab(text) {
  const lines = () => conTabs().map((tab) => `open ${tab.name.toLowerCase()}`);
  if (!text) return { ok: false, parts: [conSay("Which tab? One of these:", [], "bad"), { kind: "try", t: "", cmds: lines() }] };
  const tab = conFindTab(text);
  if (!tab) return { ok: false, parts: [conSay("There's no tab called {0}. These are the ones there are:", [text], "bad"), { kind: "try", t: "", cmds: lines() }] };
  showPage(tab.page);
  return { ok: true, parts: [conSay("Opened {0}.", [{ page: tab.page }], "good")] };
}

// ---- the box, and what it offers as you type ----

// Puts a line in the box, to run or to finish.
function conType(con, text) {
  con.input.value = text;
  con.input.focus();
  con.input.setSelectionRange(text.length, text.length);
  con.pastAt = -1;
  conTyped(con);
}

// The ones with `typed` at their start, then the ones that only have it in them; none once it's
// all typed.
function conMatching(list, typed) {
  const name = (h) => h.name.toLowerCase();
  const starts = list.filter((h) => name(h).startsWith(typed));
  const inside = typed.length > 1 ? list.filter((h) => !starts.includes(h) && name(h).includes(typed)) : [];
  const hits = [...starts, ...inside].slice(0, CON_HINTS);
  return hits.length === 1 && hits[0].line.toLowerCase() === hits[0].before + typed ? [] : hits;
}

// What could be meant: [{line (what the box gets), name (what it's matched by), before, what}].
// First a command or a setting; then what can come after it (a setting's choices, a tab, an app...).
function conHints(con, text) {
  const typed = text.trimStart().toLowerCase();
  if (!typed || typed.includes("\n")) return [];
  const space = typed.indexOf(" ");
  if (space < 0) {
    const settings = Object.values(con.cards).map((s) => ({ name: s.name, line: `${s.name} `, what: s.what }));
    return conMatching([...con.words, ...settings].map((h) => ({ ...h, before: "" })), typed);
  }
  const after = (before, names, what) => conMatching(names.map((name) => ({ name, line: `${before} ${name}`, before: `${before} `, what: what(name) })),
    typed.slice(before.length + 1).trimStart());
  const first = typed.slice(0, space), s = con.cards[first];
  if (s && s.choices.length) return after(first, s.choices, (c) => (c === con.values[first] ? "What it is now" : ""));
  if (s) return [{ note: ["A number from {0} to {1}. It's {2} now.", [`${s.low}`, `${s.high}${s.unit}`, con.values[first] + s.unit]] }];
  if (first === "open" && !con.staff) {
    const tabs = Object.fromEntries(conTabs().map((tab) => [tab.name.toLowerCase(), tab.under]));
    return after(first, Object.keys(tabs), (name) => tabs[name]);
  }
  const key = Object.keys(con.names).filter((k) => typed.startsWith(`${k} `)).sort((a, b) => b.length - a.length)[0];
  if (key) return after(key, con.names[key], (name) => ((con.words.find((w) => w.name === name) || con.cards[name] || {}).what || ""));
  return conMatching(con.lines.map((l) => ({ ...l, name: l.line.trim(), before: "" })), typed).filter((h) => h.name.startsWith(typed.trim()));
}

function conTyped(con, quiet) {
  const text = con.input.value;
  con.input.rows = Math.min(8, text.split("\n").length);
  con.hints = quiet || con.live ? [] : conHints(con, text);
  con.hintAt = -1;
  conHintsDraw(con);
}

function conHintsDraw(con) {
  const box = con.hintBox, text = con.input.value;
  box.hidden = !con.hints.length;
  con.input.setAttribute("aria-activedescendant", con.hintAt >= 0 ? `${box.id}-${con.hintAt}` : "");
  box.replaceChildren(...con.hints.map((h, i) => {
    if (h.note) return conFill(con, hrEl("li", undefined, "con-hint note"), ...h.note);
    const li = hrEl("li", undefined, "con-hint" + (i === con.hintAt ? " on" : ""));
    li.id = `${box.id}-${i}`;
    li.setAttribute("role", "option");
    li.setAttribute("aria-selected", String(i === con.hintAt));
    // (What's typed, marked in it.)
    const shown = h.line.trim(), typed = text.trimStart().toLowerCase().slice(h.before.length).trim();
    const at = typed ? shown.toLowerCase().indexOf(typed, h.before.length) : -1;
    const name = hrEl("span", at < 0 ? shown : shown.slice(0, at), "con-hint-name");
    if (at >= 0) name.append(hrEl("b", shown.slice(at, at + typed.length)), shown.slice(at + typed.length));
    li.append(name, hrEl("span", conWords(con, h.what), "con-hint-what"));
    li.addEventListener("mousedown", (e) => e.preventDefault());   // (the box keeps the keyboard)
    li.addEventListener("click", () => conTake(con, i));
    return li;
  }));
  // The rest of the picked one (the first, until another is), faint after what's typed.
  const h = con.hints[Math.max(0, con.hintAt)];
  const rest = h && h.line && h.line.toLowerCase().startsWith(text.toLowerCase()) ? h.line.slice(text.length).trimEnd() : "";
  const fits = con.input.scrollWidth <= con.input.clientWidth;
  con.ghost.replaceChildren(...(rest && fits ? [hrEl("span", text), rest] : []));
  con.ghostRest = rest && fits;
}

function conTake(con, i) {
  conType(con, con.hints[i].line);
}

function conKey(con, e) {
  const input = con.input;
  if (e.isComposing) return;
  const plain = !e.ctrlKey && !e.altKey && !e.metaKey;
  if (con.staff && e.ctrlKey && !e.altKey && !e.shiftKey && e.key.toLowerCase() === "c" && input.selectionStart === input.selectionEnd
      && !String(window.getSelection())) {   // (with text selected it copies, as everywhere)
    e.preventDefault();
    if (con.live) conStop(con);
    else {
      input.value = "";
      conTyped(con);
    }
    return;
  }
  if (e.key === "Enter" && !(con.staff && e.shiftKey)) {
    e.preventDefault();
    if (con.hintAt >= 0) conTake(con, con.hintAt);
    else conSend(con);
  } else if (e.key === "Tab" && plain && !e.shiftKey && con.hints.some((h) => h.line)) {
    e.preventDefault();   // (with nothing to finish, Tab goes on to the next button, as everywhere)
    conTake(con, Math.max(0, con.hintAt));
  } else if (e.key === "Tab" && plain && con.staff && !con.live && input.value.trim()) {
    e.preventDefault();
    conFiles(con, e.shiftKey);
  } else if (e.key === "ArrowRight" && plain && !e.shiftKey && con.ghostRest && input.selectionStart === input.value.length) {
    e.preventDefault();
    conTake(con, Math.max(0, con.hintAt));
  } else if (e.key === "Escape" && (con.hints.length || input.value)) {
    e.preventDefault();
    if (!con.hints.length) input.value = "";
    conTyped(con, true);
  } else if (e.ctrlKey && !e.altKey && e.key.toLowerCase() === "l") {
    e.preventDefault();
    conClear(con);
  } else if ((e.key === "ArrowUp" || e.key === "ArrowDown") && plain && !e.shiftKey && !input.value.includes("\n")) {
    const step = e.key === "ArrowUp" ? -1 : 1;
    if (con.hints.some((h) => h.line)) {
      e.preventDefault();
      const n = con.hints.length + 1;   // (one more: none of them)
      con.hintAt = (con.hintAt + 1 + step + n) % n - 1;
      conHintsDraw(con);
    } else if (con.past.length) {
      e.preventDefault();
      const last = con.past.length;
      const at = Math.min(last, Math.max(0, (con.pastAt < 0 ? last : con.pastAt) + step));
      con.pastAt = at === last ? -1 : at;
      input.value = at === last ? "" : con.past[at];
      conTyped(con, true);
    }
  }
}

function conSend(con) {
  const line = con.input.value;
  con.input.value = "";
  conTyped(con);
  if (con.live) api().staff_console_type(con.live.run, line);
  else conRun(con, line);
  con.input.focus();
}

// ---- the list beside it ----

function conSide(con) {
  const settings = con.side === "settings";
  con.view.querySelectorAll("[data-con-side]").forEach((b) => {
    b.classList.toggle("on", (b.dataset.conSide === "settings") === settings);
    b.setAttribute("aria-pressed", String((b.dataset.conSide === "settings") === settings));
  });
  const words = searchFold(con.find.value).split(/\s+/).filter(Boolean);
  const has = (text) => words.every((w) => searchFold(text).includes(w));
  const groups = settings
    ? con.settings.map((g) => [g.group, conFound(con, g.rows, con.find.value).map((s) => conItem(con, [s.name], s.what, s))])
    : con.commands.map((g) => [g.group, conJoined(g.forms).filter(([uses, what]) => has(`${uses.join(" ")} ${conWords(con, what)}`))
      .map(([uses, what]) => conItem(con, uses, what))]);
  const shown = groups.filter(([, items]) => items.length);
  con.list.replaceChildren(...(shown.length ? shown.flatMap(([name, items]) => [hrEl("h3", conWords(con, name)), ...items])
    : [hrEl("p", conWords(con, "Nothing found."), "con-none")]));
}

function conItem(con, uses, what, setting) {
  const item = hrEl("div", undefined, "con-item");
  uses.forEach((use) => {
    const line = hrEl("div", undefined, "con-item-top");
    const put = conButton("con-put", "", () => conType(con, setting ? `${use} ` : conStart(use)));
    put.append(conUse(con, use));
    line.append(put);
    if (setting) line.append(conNow(con, use));
    else if (conStart(use) === use) line.append(conButton("con-do", conWords(con, "Run"), () => { conRun(con, use); con.input.focus(); }));
    item.append(line);
  });
  item.append(hrEl("p", conWords(con, what), "con-why"));
  return item;
}

// ---- opening it ----

async function conLoad(con) {
  const a = api();
  let data = null;
  try {
    data = a ? await con.about(a) : null;
  } catch (_) { /* (the list stays as it was) */ }
  if (!data || !data.on) return;
  con.commands = data.commands || [];
  con.settings = data.settings || [];
  con.owner = Boolean(data.owner);
  if (con.staff) conPrompt(con, data.prompt);
  if (data.running && !con.live) {   // (the page was opened again while it ran)
    const entry = { line: data.running.line, prompt: data.prompt, at: new Date(), res: null, slow: false, el: null };
    con.entries.push(entry);
    conLive(con, entry, { run: data.running.run });
  }
  con.names = data.names || {};
  const cards = con.settings.flatMap((g) => g.rows);
  con.cards = Object.fromEntries(cards.map((s) => [s.name, s]));
  con.values = Object.fromEntries(cards.map((s) => [s.name, s.value]));
  // The first words, and the longer lines that begin with one.
  const forms = con.commands.flatMap((g) => g.forms);
  con.words = [];
  forms.forEach(([use, what]) => {
    const name = use.split(" ")[0];
    if (!name.startsWith("<") && !con.words.some((w) => w.name === name)) {
      con.words.push({ name, what, line: forms.some(([other]) => other.startsWith(`${name} `)) ? `${name} ` : name });
    }
  });
  (data.methods || []).forEach((name) => con.words.push({ name, what: "One of the page's methods", line: name }));
  con.lines = forms.map(([use, what]) => ({ line: conStart(use), what })).filter((l) => l.line.trim().includes(" "));
  conRedraw(con);
}

function conPage(page) {
  const con = CONSOLES[page];
  if (!con) return;
  conLoad(con);
  requestAnimationFrame(() => con.input.focus({ preventScroll: true }));
}

function conOn() {
  return Boolean(latestState && latestState.cfg && latestState.cfg.console_on);
}

// Ctrl + `: to the console, and back to the tab you were on.
let conBack = "";
function conToggle() {
  if (navCurrent() === "console") {
    showPage(conBack && navButton(conBack) && !navButton(conBack).hidden ? conBack : "overview");
  } else {
    conBack = navCurrent();
    showPage("console");
  }
}

let conWasOn = null;
let conDrawnIn = "";
function renderConsole() {
  const on = conOn();
  if ($("nav-console").hidden === on) $("nav-console").hidden = !on;
  $("console-open-row").hidden = !on;
  if (on && conWasOn === false) {   // (just turned on: its tab shows)
    navOpen.add("settings");
    navSaveOpen();
  }
  conWasOn = on;
  // In another language now: the answers and the list too.
  const lang = `${i18nLang} ${(I18N_PACKS[i18nLang] || {}).version || ""}`;
  if (lang !== conDrawnIn) {
    conDrawnIn = lang;
    if (CONSOLES.console.words.length) conRedraw(CONSOLES.console);
  }
}

function consoleBind() {
  for (const [page, con] of Object.entries(CONSOLES)) {
    const view = $(`view-${page}`);
    view.querySelector(".con").append($("con-parts").content.cloneNode(true));
    const el = (cls) => view.querySelector(`.${cls}`);
    Object.assign(con, { view, out: el("con-out"), input: el("con-in"), ghost: el("con-ghost"), mark: el("con-mark"), runBtn: el("con-run"), live: null, files: null, prompt: "",
      hintBox: el("con-hints"), list: el("con-list"),
      find: el("con-find-in"), entries: [], past: [], pastAt: -1, hints: [], hintAt: -1, commands: [], settings: [], names: {}, cards: {}, values: {}, words: [], lines: [], side: "commands" });
    con.hintBox.id = `con-hints-${page}`;
    con.input.setAttribute("aria-controls", con.hintBox.id);
    el("con-tabs").hidden = Boolean(con.staff);   // (it has no settings of its own)
    con.input.addEventListener("input", () => { con.pastAt = -1; conTyped(con); });
    con.input.addEventListener("keydown", (e) => conKey(con, e));
    con.input.addEventListener("blur", () => { con.hints = []; con.hintAt = -1; conHintsDraw(con); });
    el("con-run").addEventListener("click", () => (con.live ? conStop(con) : conSend(con)));
    con.find.addEventListener("input", () => conSide(con));
    view.querySelectorAll("[data-con-side]").forEach((b) => b.addEventListener("click", () => { con.side = b.dataset.conSide; conSide(con); con.list.scrollTop = 0; }));
    view.querySelector('[data-con-do="clear"]').addEventListener("click", () => { conClear(con); con.input.focus(); });
    const copy = view.querySelector('[data-con-do="copy"]');
    copy.addEventListener("click", async () => conCopied(copy, await copyText(con.entries.map(conText).join("\n\n")), (s) => s));
  }
  $("console-open-btn").addEventListener("click", () => showPage("console"));
}
