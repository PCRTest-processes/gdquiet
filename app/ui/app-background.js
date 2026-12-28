// GD Quiet page script: GD Quiet Watcher (app_background.py): its part of Settings, its terms, and what
// it kept track of ("While GD Quiet was closed"): a window with all of it as GD Quiet opens, or a card on
// the Overview for whoever turned that window off.

let bgdView = null;
let bgdTimer = null;

const bgdDay = (at) => new Date(at * 1000).toLocaleDateString(i18nLocale(), { year: "numeric", month: "long", day: "numeric" });
const bgdTime = (at) => new Date(at * 1000).toLocaleTimeString(i18nLocale(), { hour: "numeric", minute: "2-digit" });

// Whole sentences each, so they can be translated.
function bgdCount(runs, levels) {
  if (!runs) return levels === 1 ? "1 level" : `${bkNum(levels)} levels`;   // (levels without a %)
  if (runs === 1) return "1 attempt";
  return levels === 1 ? `${bkNum(runs)} attempts on 1 level` : `${bkNum(runs)} attempts on ${bkNum(levels)} levels`;
}

function bgdLong(seconds) {
  const minutes = Math.round(seconds / 60);
  if (minutes < 1) return "";
  return minutes < 60 ? `${minutes} min in levels` : `${Math.floor(minutes / 60)} h ${minutes % 60} min in levels`;
}

function bgdOpen(seconds) {
  const minutes = Math.round((seconds || 0) / 60);
  return minutes < 1 ? "" : `Geometry Dash was open for ${hrMinutes(minutes)}`;
}

// When it was: "December 25, 2026, 3:12 PM to 4:40 PM", or from one day to another.
function bgdWhen(last) {
  const from = bgdDay(last.from), to = bgdDay(last.to);
  return from === to ? `${from}, ${bgdTime(last.from)} – ${bgdTime(last.to)}` : `${from} – ${to}`;
}

// ---- Settings ----

function bgdRender(v) {
  if (!v) return;
  bgdView = v;
  const toggle = $("bgd-toggle");
  toggle.classList.toggle("on", v.on);
  toggle.setAttribute("aria-pressed", v.on ? "true" : "false");
  $("bgd-auto").classList.toggle("on", v.autostart);
  const paused = v.on && v.paused_until ? bgdPaused(v.paused_until) : "";
  document.querySelectorAll("[data-bgd-pause]").forEach((b) => { b.hidden = Boolean(paused) === Boolean(b.dataset.bgdPause); });
  addonText("bgd-pause-txt", paused || "Until then it notes nothing and doesn't read the game. It goes on by itself.");
  const state = v.terms_changed ? "Its terms have changed, so it's off until you've agreed to the new ones."
    : !v.installed ? "Only in the installed GD Quiet."
      : v.note ? v.note : paused ? paused
        : v.on ? (v.running ? "On: it's waiting for you to close GD Quiet." : "On: it starts when you close GD Quiet.") : "";
  $("bgd-state").hidden = !state;
  $("bgd-state").classList.toggle("warn", Boolean(v.terms_changed || v.note));
  addonText("bgd-state", state);
  addonText("bgw-state", state);
  bgcRender();
  const last = v.last;
  $("bgd-last-row").hidden = !(v.on && last && last.levels_played);
  if (v.on && last && last.levels_played) {
    const parts = [bgdWhen(last), bgdCount(last.runs, last.levels_played), bgdLong(last.seconds), bgdOpen(last.open)].filter(Boolean);
    const sig = JSON.stringify(parts);
    if ($("bgd-last").dataset.sig !== sig) {
      $("bgd-last").dataset.sig = sig;
      $("bgd-last").replaceChildren(...parts.flatMap((p, i) => { const s = document.createElement("span"); s.textContent = p; return i ? [" · ", s] : [s]; }));
    }
  }
}

// ---- GD Quiet open next to the Watcher: which one tells you what (the table itself is in index.html) ----

let bgcFrom = null;   // (the button it was opened with: the keyboard's focus goes back there)

// With the Watcher on, the table goes by your switches: one that's off isn't ticked.
function bgcRender() {
  if ($("bgc-modal").hidden) return;
  const v = bgdView || {}, cfg = (latestState || {}).cfg || {}, on = Boolean(v.on);
  const has = { autostart: v.autostart, memory: ["background_runs", "background_numbers", "background_time"].some((k) => cfg[k] !== false) };
  document.querySelectorAll("#bgc-table [data-bgc]").forEach((cell) => {
    const key = cell.dataset.bgc, yes = on ? Boolean(key in has ? has[key] : cfg[key]) : cell.dataset.opt === undefined;
    cell.querySelector(".bgc-yes").hidden = !yes;
    cell.querySelector(".bgc-off").hidden = yes;
  });
  $("bgc-mine").hidden = !on;
  $("bgc-go").hidden = on;
  addonText("bgc-mine", !on ? "" : v.paused_until ? "Paused" : "On");
}

function bgcModal(open, from) {
  $("bgc-modal").hidden = !open;
  if (!open) return bgcFrom && bgcFrom.focus();
  bgcFrom = from || null;
  bgcRender();
  $("bgc-body").scrollTop = 0;
  $("bgc-body").focus();   // (so the keys scroll it)
}

// "Paused until 6:00 AM tomorrow."
function bgdPaused(until) {
  const at = new Date(until * 1000), time = bgdTime(until);
  return at.toDateString() === new Date().toDateString() ? `Paused until ${time}.` : `Paused until ${time} tomorrow.`;
}

async function bgdLoop() {
  clearTimeout(bgdTimer);
  if (!["view-settings", "view-watcher"].some((id) => $(id).classList.contains("on"))) return;
  try {
    if (api() && api().get_background && !pageHidden()) bgdRender(await api().get_background());
  } catch (_) { /* (asked again in a moment) */ }
  bgdTimer = setTimeout(bgdLoop, 3000);
}

// ---- its terms ----

function bgdModal(open) {
  $("bgd-modal").hidden = !open;
  if (!open) return;
  const on = Boolean(bgdView && bgdView.on);
  $("bgd-agree").checked = false;
  $("bgd-agree-row").hidden = on;
  $("bgd-agreed").hidden = !on;
  addonText("bgd-agreed", on && bgdView.agreed_at ? `You agreed to these terms on ${bgdDay(bgdView.agreed_at)}.` : "");
  $("bgd-ok").hidden = on;
  $("bgd-ok").disabled = true;
  addonText("bgd-cancel", on ? "Close" : "Cancel");
  $("bgd-terms").scrollTop = 0;
  $("bgd-terms").focus();   // (so the keys scroll it)
}

function backgroundBind() {
  $("bgd-toggle").addEventListener("click", async () => {
    if (!(bgdView && bgdView.on)) return bgdModal(true);   // on only by agreeing to its terms
    await mutate((a) => a.turn_off_background());
    bgdLoop();
  });
  $("bgd-auto").addEventListener("click", async () => {
    await mutate((a) => a.set_background_autostart(!$("bgd-auto").classList.contains("on"))).then(flashSaved);
    bgdLoop();
  });
  document.querySelectorAll("[data-bgd-pause]").forEach((b) => b.addEventListener("click", async () => {
    await mutate((a) => a.pause_background(b.dataset.bgdPause)).then(flashSaved);
    bgdLoop();
  }));
  $("bgd-read").addEventListener("click", () => bgdModal(true));
  document.querySelectorAll("[data-bgc-open]").forEach((b) => b.addEventListener("click", () => bgcModal(true, b)));
  $("bgc-x").addEventListener("click", () => bgcModal(false));
  $("bgc-modal").addEventListener("click", (e) => { if (e.target === e.currentTarget) bgcModal(false); });
  $("bgc-modal").addEventListener("keydown", (e) => { if (e.key === "Escape") bgcModal(false); });
  $("bgc-go").addEventListener("click", () => { bgcModal(false); bgdModal(true); });   // (its terms first)
  $("bgd-agree").addEventListener("change", () => { $("bgd-ok").disabled = !$("bgd-agree").checked; });
  $("bgd-ok").addEventListener("click", async () => {
    if (!$("bgd-agree").checked) return;
    $("bgd-ok").disabled = true;
    await mutate((a) => a.accept_background(Number($("bgd-terms").dataset.version))).then(flashSaved);
    bgdModal(false);
    bgdLoop();
  });
  $("bgd-cancel").addEventListener("click", () => bgdModal(false));
  $("bgd-x").addEventListener("click", () => bgdModal(false));
  $("bgd-modal").addEventListener("keydown", (e) => { if (e.key === "Escape") bgdModal(false); });
  $("ov-away-ok").addEventListener("click", awayClose);
  $("bgd-last-show").addEventListener("click", awayOpen);
  for (const id of ["away-ok", "away-x"]) $(id).addEventListener("click", awayClose);
  $("away-modal").addEventListener("keydown", (e) => { if (e.key === "Escape") awayClose(); });
  $("away-again").addEventListener("change", () => mutate((a) => a.set_setting("background_popup", $("away-again").checked)));
}

// ---- as GD Quiet opens: a window with everything it noted ----

let awayReady = false;   // (from app-start.js: GD Quiet's window is up and filled in)
let awayShown = "";      // the one that's been up already, by when it was

const awayWhen = (at, days) => (days ? new Date(at * 1000).toLocaleDateString(i18nLocale(), { month: "short", day: "numeric" }) + ", " : "") + bgdTime(at);
const awayOwn = (tag, text, cls) => { const el = hrEl(tag, text, cls); el.dataset.noI18n = ""; return el; };   // (a name, a time, a number)

function bgdBest(lv) {
  if (lv.beaten) return "Beaten!";
  if (lv.new_best) return lv.before > 0 ? `New best: ${shortPct(lv.best)}% (was ${shortPct(lv.before)}%)` : `Best: ${shortPct(lv.best)}%`;
  return lv.best > 0 ? `Best: ${shortPct(lv.best)}%` : "";
}

const bgdCoins = (n) => (!n ? "" : n === 1 ? "1 new coin" : `${bkNum(n)} new coins`);

// One attempt: when, how much of the level it was, and where it ended.
function awayRun([at, from, to], days) {
  const row = hrEl("div", undefined, "away-run" + (to >= 100 ? " done" : "")), track = hrEl("span", undefined, "away-track"), part = hrEl("i");
  part.style.left = `${from}%`;
  part.style.width = `${Math.max(0.6, to - from)}%`;
  track.append(part);
  row.append(awayOwn("span", awayWhen(at, days), "away-at"), track, awayOwn("span", `${from > 0 ? `${shortPct(from)}% – ` : ""}${shortPct(to)}%`, "away-pct"));
  return row;
}

function awayLevel(lv, days) {
  const runs = lv.attempts || [], gd = lv.gd || {};
  const numbers = [gd.attempts ? `${bkNum(gd.attempts)} attempts` : "", gd.best ? `Best: ${shortPct(gd.best)}%` : "", gd.practice ? `Practice best: ${shortPct(gd.practice)}%` : "", lv.coins ? `${Number(lv.coins[0])} of ${Number(lv.coins[1])} coins` : ""].filter(Boolean);
  const more = runs.length > 0 || numbers.length > 0;
  const box = hrEl(more ? "details" : "div", undefined, "away-lv"), head = hrEl(more ? "summary" : "div", undefined, "away-lv-head");
  const face = hrEl("span", undefined, "away-face"), name = hrEl("span", undefined, "away-name"), sub = hrEl("span", undefined, "away-sub");
  // (By its class alone, not faceTag: without preloading, the faces come in once this window is up.)
  if (/^[a-z_]+$/.test(lv.difficulty || "")) face.append(hrEl("i", undefined, `lvl-face face-bg f-${lv.difficulty}`));
  if (lv.difficulty_name) sub.append(hrEl("span", lv.difficulty_name));
  if (lv.id) sub.append(sub.childNodes.length ? " · " : "", awayOwn("span", `ID ${lv.id}`));
  if (lv.new_coins) sub.append(" · ", hrEl("span", bgdCoins(lv.new_coins), "away-coins"));
  name.append(awayOwn("b", lv.name), sub);
  const minutes = Math.round((lv.seconds || 0) / 60);
  head.append(face, name, hrEl("span", !lv.runs ? "" : lv.runs === 1 ? "1 attempt" : `${bkNum(lv.runs)} attempts`, "away-n"),
    hrEl("span", minutes ? hrMinutes(minutes) : "", "away-n"), hrEl("span", bgdBest(lv), "away-best" + (lv.beaten || lv.new_best ? " up" : "")));
  box.append(head);
  if (!more) return box;
  box.addEventListener("toggle", () => {   // (its attempts are drawn the first time it's opened)
    if (!box.open || box.childNodes.length > 1) return;
    const list = hrEl("div", undefined, "away-runs");
    if (numbers.length) {
      const line = hrEl("p", undefined, "away-gd");
      line.append(hrEl("span", "In Geometry Dash:"), ...numbers.flatMap((n, i) => [i ? " · " : " ", hrEl("span", n)]));
      list.append(line);
    }
    list.append(...runs.map((r) => awayRun(r, days)));
    if (lv.more) list.append(hrEl("p", lv.more === 1 ? "1 older attempt isn't listed." : `${bkNum(lv.more)} older attempts aren't listed.`, "away-gd"));
    box.append(list);
  });
  return box;
}

async function awayOpen() {
  const got = api() && api().get_background_details ? await api().get_background_details() : null;
  const last = got && got.last;
  if (!last) return;
  const days = bgdDay(last.from) !== bgdDay(last.to), levels = last.levels || [], opened = last.opened || [];
  const coins = levels.reduce((n, lv) => n + (lv.new_coins || 0), 0);
  $("away-when").textContent = bgdWhen(last);
  $("away-stats").replaceChildren(...[["Attempts", last.runs ? bkNum(last.runs) : ""], ["Levels", bkNum(last.levels_played)],
    ["Time in levels", last.seconds >= 60 ? hrMinutes(Math.round(last.seconds / 60)) : ""], ["Geometry Dash open", last.open >= 60 ? hrMinutes(Math.round(last.open / 60)) : ""],
    ["New coins", coins ? bkNum(coins) : ""]]
    .filter(([, value]) => value).map(([label, value]) => { const cell = hrEl("div"); cell.append(hrEl("span", label), awayOwn("b", value)); return cell; }));
  const boxes = levels.map((lv) => awayLevel(lv, days)), left = last.levels_played - levels.length;
  $("away-levels").replaceChildren(...boxes, ...(left > 0 ? [hrEl("p", left === 1 ? "And 1 more level." : `And ${bkNum(left)} more levels.`, "away-gd")] : []));
  if (boxes[0] && boxes[0].tagName === "DETAILS") boxes[0].open = true;
  $("away-open-box").hidden = !opened.length;
  $("away-open").replaceChildren(...opened.map(([from, to]) => {
    const row = hrEl("div");
    row.append(awayOwn("span", `${awayWhen(from, days)} – ${awayWhen(to, days && bgdDay(from) !== bgdDay(to))}`), hrEl("span", hrMinutes(Math.max(1, Math.round((to - from) / 60)))));
    return row;
  }));
  $("away-again").checked = got.popup;
  $("away-modal").hidden = false;
  $("away-body").scrollTop = 0;
  $("away-body").focus();   // (so the keys scroll it)
}

function awayClose() {
  $("away-modal").hidden = $("ov-away").hidden = true;
  mutate((a) => a.seen_background_summary());
}

// Something new, and none of GD Quiet's other windows is up (the setup guide, "Make GD Quiet yours", terms).
function awayMaybe(state) {
  const last = state.background, which = last ? `${last.from}-${last.to}` : "";
  if (!awayReady || !last || !last.popup || awayShown === which) return;
  if (!$("guide").hidden || document.querySelector(".modal-scrim:not([hidden])")) return;
  awayShown = which;
  awayOpen().catch(() => { awayShown = ""; });   // (asked again with the next refresh)
}

// ---- the Overview: while GD Quiet was closed ----

function bgdAway(state) {
  const last = state.background, box = $("ov-away");
  if (box.hidden !== !last) box.hidden = !last;
  if (!last) return;
  const sig = JSON.stringify(last) + i18nLang;
  if (box.dataset.sig === sig) return;
  box.dataset.sig = sig;
  addonText("ov-away-sub", [t(bgdCount(last.runs, last.levels_played)), t(bgdLong(last.seconds)), t(bgdOpen(last.open)), t(bgdCoins(last.coins))].filter(Boolean).join(" · "));
  const cell = (cls, text, tag = "span") => { const el = document.createElement(tag); el.className = cls; el.textContent = text; return el; };
  $("ov-away-rows").replaceChildren(...(last.levels || []).map((lv) => {
    const row = cell("ov-away-row", "", "div");
    const name = cell("ov-away-name", lv.name);
    name.dataset.noI18n = "";
    row.append(name, cell("ov-away-n", !lv.runs ? "" : lv.runs === 1 ? "1 attempt" : `${bkNum(lv.runs)} attempts`),
      cell("ov-away-best" + (lv.beaten || lv.new_best ? " up" : ""), bgdBest(lv)));
    return row;
  }));
}
