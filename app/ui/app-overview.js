// GD Quiet page script: the Overview's level details (under the controls). The level
// you're playing, else the one you played last: its best, attempts, where it mutes and
// where you die. And how long you've played each day.

let ovlKey = "";
let ovlTimer = null;
let ovlDeaths = null;   // get_deaths() for the level shown (Overview and the sidebar card)
let sideTimer = null;

function ovlPick(levels) {
  const playing = levels.find((l) => l.active);
  if (playing) return playing;
  return levels.reduce((best, l) => (l.last_played > ((best && best.last_played) || 0) ? l : best), null);
}

function ovlPct(v) {   // 99.99 never reads as 100% (it isn't a completion)
  const n = Math.floor(Number(v) * 100 + 1e-6) / 100;
  return `${Number.isInteger(n) ? n : n.toFixed(2)}%`;
}

function renderOvLevel(state) {
  renderOvCoins(state);
  const cfg = state.cfg || {};
  renderSideCardSetting(cfg);
  const levels = state.levels || [];
  const l = cfg.level_label_enabled ? ovlPick(levels) : null;
  $("ovl-group").hidden = !cfg.level_label_enabled;
  $("ovl-empty").hidden = Boolean(l);
  $("ovl-body").hidden = !l;
  if (!l) {
    ovlKey = "";
    renderSideLevel(null);
    return;
  }
  renderSideLevel(l);
  if (ovlKey !== l.key) {
    ovlKey = l.key;
    ovlDeaths = null;
    ovlLoop();
    sideLoop();
  }
  $("ovl-title").textContent = l.active ? "Playing now" : "Last played";
  $("ovl-name").textContent = l.name;
  const sub = [l.difficulty_name, l.level_id ? `ID ${l.level_id}` : "", l.category].filter(Boolean);
  $("ovl-sub").textContent = sub.join(" · ");
  const face = $("ovl-face");
  const src = l.difficulty ? diffIcons[l.difficulty] : "";
  face.hidden = !src;
  if (src && face.getAttribute("src") !== src) face.src = src;
  $("ovl-when").textContent = l.active ? "" : l.last_played ? timeAgo(l.last_played) : "";
  $("ovl-best").textContent = l.best ? ovlPct(l.best) : "—";
  $("ovl-attempts").textContent = l.attempts ? String(l.attempts) : "—";
  $("ovl-practice").textContent = l.practice_best ? ovlPct(l.practice_best) : "—";
  $("ovl-zone").textContent = levelZoneText(l);
  const coins = $("ovl-coins");
  const coinsNow = coinsHtml(l.coins);
  $("ovl-coins-cell").hidden = !coinsNow;
  $("ovl-coins-cell").parentElement.classList.toggle("with-coins", Boolean(coinsNow));
  if (coins.dataset.shown !== coinsNow) {
    coins.dataset.shown = coinsNow;
    coins.innerHTML = coinsNow;
  }
  renderOvDeaths();
}

// Every coin you have: gold and silver as on Geometry Dash's Stats page, bronze from levels whose coins aren't verified.
function renderOvCoins(state) {
  const have = state.coins_total;
  const all = have ? have.gold + have.silver + have.bronze : 0;
  $("ovc-group").hidden = !all;
  if (!all) return;
  const show = (id, html) => { const el = $(id); if (el.dataset.shown !== html) { el.dataset.shown = html; el.innerHTML = html; } };
  const n = (v) => Number(v).toLocaleString(typeof i18nLocale === "function" ? i18nLocale() : undefined);
  show("ovc-all", n(all));
  for (const kind of ["gold", "silver", "bronze"]) {
    const icon = diffIcons[`coin_${kind}`] ? `<span class="coins"><i class="coin face-bg f-coin_${kind}" aria-hidden="true"></i></span>` : "";
    show(`ovc-${kind}`, icon + n(have[kind]));
  }
}

// Its own %, else its category's, and where its mute zone ends if it does.
function levelZoneText(l) {
  if (!l.enabled) return "Switched off";
  const from = l.threshold !== null && l.threshold !== undefined ? l.threshold : l.cat_threshold;
  if (from === null || from === undefined) return "Not set";
  return l.until !== null && l.until !== undefined && l.until < 100
    ? `${Math.round(from)}% to ${Math.round(l.until)}%` : `Past ${Math.round(from)}%`;
}

// ---- Sidebar: the same level in the space under the tabs (only when there's room) ----
// Under its numbers, what you picked in Settings > Sidebar > Level card shows.
let sideLevel = null;     // the level row shown
let sideExtra = null;     // get_side_card() for it
let sideExtraAt = 0;
let sideKick = null;      // a fetch asked for soon (the data isn't there yet)
const SIDE_TITLES = { runs: "Latest runs", session: "This session", controls: "Quick controls",
  days: "Best over time", goal: "Goal progress", deaths: "Where you die" };
const SIDE_GROWS = new Set(["runs", "days", "deaths"]);   // charts: they take the spare room

function sideKind() {
  const k = ((latestState && latestState.cfg) || {}).side_card_extra || "runs";
  return SIDE_TITLES[k] ? k : "none";
}

function renderSideLevel(l) {
  const card = $("side-level");
  card.hidden = !l;
  sideLevel = l;
  if (!l) return;
  $("side-level-k").textContent = l.active ? "Playing now" : "Last played";
  $("side-level-name").textContent = l.name;
  $("side-level-name").title = l.name;   // (cut to one line on a smaller card)
  $("side-level-best").textContent = l.best ? ovlPct(l.best) : "—";
  $("side-level-mute").textContent = levelZoneText(l);
  $("side-level-att").textContent = l.attempts ? String(l.attempts) : "—";
  $("side-level-prac").textContent = l.practice_best ? ovlPct(l.practice_best) : "—";
  renderSideExtra();
  sideLevelFit();
}

// The biggest card that fits under the tabs: with the extra part, then all rows with your
// pick as one line, then the short rows with that line, then the short rows only, then
// just the name and best (when a tab's group is open in a normal-size window), then
// none (only when even that doesn't fit). Asked for on every refresh (~5 a second), and only
// tried again when something in the sidebar or its size changed: trying the sizes lays the page out each time.
const SIDE_TIERS = ["full", "line", "short", "base", "mini"];
const SIDE_EXTRA_TIERS = new Set(["full", "line", "short"]);
let sideWatch = null;      // notes what changes in the sidebar
let sideFitted = "";       // what the card was last fitted for ("": fit it again)
function sideNoted(changes) {
  // (Set again to what it already was: not a change.)
  if (changes.some((c) => c.type !== "attributes" || c.target.getAttribute(c.attributeName) !== c.oldValue)) sideFitted = "";
}
function sideLevelFit(again) {
  const card = $("side-level");
  const looks = `${sideKind()}|${document.documentElement.className}|${document.body.className}`;
  if (sideWatch) sideNoted(sideWatch.takeRecords());
  if (!again && sideFitted === looks) return;
  sideFitNow(card);
  if (!sideWatch) {
    sideWatch = new MutationObserver(sideNoted);
    sideWatch.observe(card.parentElement, { subtree: true, childList: true, characterData: true, attributes: true, attributeOldValue: true });
  }
  sideWatch.takeRecords();   // (its own changes)
  sideFitted = looks;
}
function sideFitNow(card) {
  if (card.hidden) return;
  const showedExtra = !card.classList.contains("no-room") && SIDE_EXTRA_TIERS.has(card.dataset.tier);
  card.classList.remove("no-room");
  card.classList.toggle("grows", SIDE_GROWS.has(sideKind()));
  const box = card.parentElement;
  let fits = false;
  for (const tier of SIDE_TIERS) {
    card.dataset.tier = tier;
    if (box.scrollHeight <= box.clientHeight + 1) {
      fits = true;
      break;
    }
  }
  if (!fits) card.classList.add("no-room");
  // Your pick wasn't fetched while it was hidden: fetch it now, not up to 8 s later.
  if (fits && !showedExtra && SIDE_EXTRA_TIERS.has(card.dataset.tier) && !sideKick)
    sideKick = setTimeout(() => { sideKick = null; sideLoop(); }, 0);
}

function sideBars(rows, marks) {
  // rows: [{from, to, cls, tip}] in %, drawn as columns; marks: [{at, cls}]
  return `<div class="side-chart">${rows.map((r) =>
    `<span class="col${r.cls ? " " + r.cls : ""}" title="${escapeHtml(r.tip || "")}"><i style="bottom:${r.from}%;height:${Math.max(2, r.to - r.from)}%"></i></span>`).join("")}${
    marks.map((m) => `<span class="mark ${m.cls || ""}" style="bottom:${Math.max(0, Math.min(100, m.at))}%"></span>`).join("")}</div>`;
}

function renderSideExtra() {
  const kind = sideKind();
  const box = $("side-extra");
  const l = sideLevel;
  const was = box.hidden;
  box.hidden = kind === "none" || !l;
  if (box.hidden) {
    if (!was) sideLevelFit();
    return;
  }
  $("side-extra-title").textContent = SIDE_TITLES[kind];
  const d = sideExtra && sideExtra.key === l.key && sideExtra.kind === kind ? sideExtra : null;
  let note = "";
  let html = "";
  if (kind === "controls") {
    html = `<div class="side-ctl">
        <button type="button" class="side-btn" data-side="down" aria-label="Mute 1% earlier">−</button>
        <b>${sidePct(l)}</b>
        <button type="button" class="side-btn" data-side="up" aria-label="Mute 1% later">+</button>
        <button type="button" class="toggle${l.enabled ? " on" : ""}" data-side="toggle" aria-label="Use this level's settings"></button>
      </div>
      <button type="button" class="side-btn wide" data-side="here" title="Press while you play: mutes from the % you're at">Mute from here</button>`;
  } else if (!d) {
    html = `<span class="side-wait">…</span>`;
    // Not fetched yet (the first try can come before the card has its room): soon.
    if (!sideKick) sideKick = setTimeout(() => { sideKick = null; sideLoop(); }, 300);
  } else if (kind === "runs") {
    const runs = d.runs || [];
    if (!runs.length) html = `<span class="side-wait">No runs yet.</span>`;
    else {
      html = sideBars(runs.map(([a, b]) => ({ from: a, to: b, cls: b >= 99.95 ? "won" : "", tip: `${ovlPct(a)} → ${ovlPct(b)}` })),
        [l.best ? { at: l.best, cls: "best" } : null].filter(Boolean));
      note = `last ${runs.length}`;
    }
  } else if (kind === "session") {
    const row = (k, v) => `<span class="side-level-row"><span>${k}</span><b>${v}</b></span>`;
    html = d.tries
      ? row("Tries", d.tries) + row("Best from 0", d.best_from_0 === null ? "—" : ovlPct(d.best_from_0))
        + row("Furthest", d.furthest === null ? "—" : ovlPct(d.furthest)) + row("Playing for", d.minutes < 1 ? "<1 min" : `${d.minutes} min`)
      : `<span class="side-wait">No tries since GD Quiet opened.</span>`;
  } else if (kind === "days") {
    const days = d.days || [];
    if (!days.length) html = `<span class="side-wait">No days yet.</span>`;
    else {
      html = sideBars(days.map((x) => ({ from: 0, to: x.best, tip: `${hrDayLabel(x.day)}: ${ovlPct(x.best)}` })), []);
      note = ovlPct(days[days.length - 1].best);
    }
  } else if (kind === "goal") {
    const g = d.goal;
    html = g
      ? `<span class="side-goal-txt">${escapeHtml(g.text)}</span><span class="side-goal-bar${g.done ? " done" : ""}"><span style="width:${Math.round((g.fraction || 0) * 100)}%"></span></span>`
      : `<span class="side-wait">No goal for this level. Make one on the Goals tab.</span>`;
    if (g) note = g.done ? "Done" : `${Math.floor(g.value || 0)}/${Math.round(g.target || 0)}`;
  } else if (kind === "deaths") {
    const sm = d.summary;
    if (!sm || !sm.total) html = `<span class="side-wait">No deaths recorded yet.</span>`;
    else {
      const max = Math.max(1, ...sm.groups);
      html = `<div class="side-chart bins">${sm.groups.map((n) => `<span class="col" style="height:${n ? Math.max(4, (100 * n) / max) : 0}%"></span>`).join("")}${
        d.threshold !== null && d.threshold !== undefined ? `<span class="vmark" style="left:${Math.max(0, Math.min(100, d.threshold))}%"></span>` : ""}</div>`;
      note = sm.spots[0] ? `${sm.spots[0].from}-${sm.spots[0].to}%` : "";
    }
  }
  $("side-extra-note").textContent = note;
  const line = sideLine(kind, l, d);
  const lineEl = $("side-extra-line");
  if (lineEl.dataset.html !== line) {
    lineEl.dataset.html = line;
    lineEl.innerHTML = line;
  }
  const body = $("side-extra-body");
  if (body.dataset.html !== html) {
    body.dataset.html = html;
    body.innerHTML = html;
  }
  if (was) sideLevelFit();
}

// The % the quick controls change: the level's own, else its category's, else the
// overall one (where - and + start from, as nudge_level_pct does).
function sidePct(l) {
  let pct = l.threshold !== null && l.threshold !== undefined ? l.threshold : l.cat_threshold;
  if (pct === null || pct === undefined) pct = ((latestState && latestState.cfg) || {}).mute_at_percent;
  return pct === null || pct === undefined ? "—" : Math.round(pct) + "%";
}

// Your pick as one row, for when the card is too short for the full part.
function sideLine(kind, l, d) {
  const row = (k, v) => `<span class="side-level-row"><span>${k}</span><b>${v}</b></span>`;
  if (kind === "controls") {
    // Switched off, the % wouldn't mute anything: show the switch to turn it on instead.
    if (!l.enabled) {
      return `<div class="side-ctl">
        <span class="side-ctl-k">Use this level</span>
        <button type="button" class="toggle" data-side="toggle" aria-label="Use this level's settings"></button>
      </div>`;
    }
    return `<div class="side-ctl">
        <span class="side-ctl-k">Mute at</span>
        <button type="button" class="side-btn" data-side="down" aria-label="Mute 1% earlier">−</button>
        <b>${sidePct(l)}</b>
        <button type="button" class="side-btn" data-side="up" aria-label="Mute 1% later">+</button>
      </div>`;
  }
  const label = { runs: "Last run", session: "This session", days: "Latest day", goal: "Goal", deaths: "Most deaths" }[kind];
  if (!label) return "";
  if (!d) return row(label, "…");
  if (kind === "runs") {
    const last = (d.runs || [])[d.runs ? d.runs.length - 1 : 0];
    return row(label, last ? `${ovlPct(last[0])} → ${ovlPct(last[1])}` : "—");
  }
  if (kind === "session") return row(label, !d.tries ? "—" : d.tries === 1 ? "1 try" : `${d.tries} tries`);
  if (kind === "days") {
    const days = d.days || [];
    return row(label, days.length ? ovlPct(days[days.length - 1].best) : "—");
  }
  if (kind === "goal") {
    const g = d.goal;
    return row(label, !g ? "—" : g.done ? "Done" : `${Math.floor(g.value || 0)}/${Math.round(g.target || 0)}`);
  }
  const sm = d.summary;
  const spot = sm && sm.total && sm.spots[0];
  return row(label, spot ? `${spot.from}-${spot.to}%` : "—");
}

// Its data every few seconds (any tab): faster while you're playing it.
async function sideLoop() {
  clearTimeout(sideTimer);
  const card = $("side-level");
  const kind = sideKind();
  const l = sideLevel;
  if (l && kind !== "none" && kind !== "controls" && !card.hidden && !card.classList.contains("no-room")
      && SIDE_EXTRA_TIERS.has(card.dataset.tier) && !pageHidden() && api() && api().get_side_card) {
    try {
      const d = await api().get_side_card(l.key, kind);
      if (d && sideLevel && d.key === sideLevel.key) {
        sideExtra = d;
        sideExtraAt = Date.now();
        renderSideExtra();
      }
    } catch (_) {}
  }
  sideTimer = setTimeout(sideLoop, l && l.active ? 3000 : 8000);
}

function sideBind() {
  const card = $("side-level");
  // Fit right away when the space under the tabs changes size (maximize, restore,
  // snapping), not only at the next refresh.
  const box = card.parentElement;
  let boxSize = "";
  new ResizeObserver(() => {
    const size = box.clientWidth + "x" + box.clientHeight;
    if (size === boxSize) return;
    boxSize = size;
    sideLevelFit(true);
  }).observe(box);
  // Right-click the card: pick what it shows, at any size (also in Settings > Sidebar).
  const menu = $("side-ctx");
  const closeMenu = () => { menu.hidden = true; };
  card.addEventListener("contextmenu", (e) => {
    e.preventDefault();
    const kind = ((latestState && latestState.cfg) || {}).side_card_extra || "runs";
    menu.querySelectorAll("button[data-kind]").forEach((b) => b.setAttribute("aria-checked", String(b.dataset.kind === kind)));
    menu.hidden = false;
    const r = card.getBoundingClientRect();
    const x = e.clientX || e.clientY ? e.clientX : r.left + 12;
    const y = e.clientX || e.clientY ? e.clientY : r.top + 12;
    const m = menu.getBoundingClientRect();
    menu.style.left = Math.max(4, Math.min(x, innerWidth - m.width - 4)) / uiZoom() + "px";
    menu.style.top = Math.max(4, Math.min(y, innerHeight - m.height - 4)) / uiZoom() + "px";
    (menu.querySelector('button[aria-checked="true"]') || menu.querySelector("button")).focus();
  });
  menu.addEventListener("click", async (e) => {
    const b = e.target.closest("button[data-kind]");
    if (!b) return;
    closeMenu();
    sideExtra = null;
    await mutate((a) => a.set_setting("side_card_extra", b.dataset.kind));
    flashSaved();
    sideLoop();
  });
  document.addEventListener("pointerdown", (e) => { if (!menu.hidden && !menu.contains(e.target)) closeMenu(); });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !menu.hidden) {
      closeMenu();
      card.focus();
    }
  });
  window.addEventListener("blur", closeMenu);
  window.addEventListener("resize", closeMenu);
  card.addEventListener("click", async (e) => {
    const btn = e.target.closest("[data-side]");
    if (!btn) {
      showPage("levels");
      return;
    }
    const l = sideLevel;
    if (!l) return;
    const what = btn.dataset.side;
    if (what === "up" || what === "down") await mutate((a) => a.nudge_level_pct(l.key, what === "up" ? 1 : -1));
    else if (what === "toggle") await mutate((a) => a.set_level_enabled(l.key, !l.enabled));
    else if (what === "here") await mutate((a) => a.mute_from_here());
    flashSaved();
  });
  card.addEventListener("keydown", (e) => {
    if ((e.key === "Enter" || e.key === " ") && e.target === card) {
      e.preventDefault();
      showPage("levels");
    }
  });
  $("set-side-card").addEventListener("change", async () => {
    sideExtra = null;
    await mutate((a) => a.set_setting("side_card_extra", $("set-side-card").value));
    flashSaved();
    sideLoop();
  });
}

function renderSideCardSetting(cfg) {
  const sel = $("set-side-card");
  if (document.activeElement !== sel) sel.value = (cfg || {}).side_card_extra || "runs";
}

function renderOvDeaths() {
  const s = ovlDeaths && ovlDeaths.key === ovlKey ? ovlDeaths.summary : null;
  $("ovl-deaths").textContent = s && s.total ? String(s.total) : "—";
  $("ovl-die").hidden = !(s && s.total);
  if (!s || !s.total) return;
  const sig = s.groups.join(",") + "|" + ovlDeaths.threshold;
  const chart = $("ovl-chart");
  if (chart.dataset.sig === sig) return;
  chart.dataset.sig = sig;
  const max = Math.max(1, ...s.groups);
  const t = ovlDeaths.threshold;
  chart.innerHTML =
    s.groups
      .map((n, i) => `<div class="col${n ? "" : " zero"}" style="height:${n ? Math.max(3, (100 * n) / max) : 0}%"></div>`)
      .join("") +
    (t !== null && t !== undefined
      ? `<div class="mark" style="left:${Math.max(0, Math.min(100, t))}%"><span>mute ${Number(t).toFixed(0)}%</span></div>`
      : "");
  const worst = s.spots[0];
  $("ovl-die-txt").textContent = worst ? `Most at ${worst.from}-${worst.to}%` : "";
}

async function ovlLoop() {
  clearTimeout(ovlTimer);
  if (!ovlKey || !$("view-overview").classList.contains("on")) return;
  try {
    if (api() && api().get_deaths && !pageHidden()) {
      const key = ovlKey;
      const d = await api().get_deaths(key);
      if (d && d.key === ovlKey) {
        ovlDeaths = d;
        renderOvDeaths();
      }
    }
  } catch (_) {}
  ovlTimer = setTimeout(ovlLoop, 5000);
}

// ---- Time in Geometry Dash (app_play_time.py): today, the last week and month, and each day as a bar ----

const PT_EVERY_MS = 30_000;
let ptData = null;
let ptTimer = null;

const ptLong = (seconds) => hrMinutes(Math.round(seconds / 60));

function ptRender(d) {
  if (!d || !d.days) return;
  ptData = d;
  ptThen(d.then);
  const days = d.days;
  const last = (n) => days.slice(-n).reduce((sum, [, seconds]) => sum + seconds, 0);
  const some = last(days.length) >= 60;
  $("ovp-group").hidden = !some;
  if (!some) return;
  $("ovp-today").textContent = ptLong(last(1));
  $("ovp-yesterday").textContent = ptLong(last(2) - last(1));
  $("ovp-week").textContent = ptLong(last(7));
  $("ovp-month").textContent = ptLong(last(days.length));
  $("ovp-longest").textContent = ptLong(d.longest);
  const before = (day) => !d.since || day < d.since;   // (only its runs are known)
  $("ovp-before").hidden = !days.some(([day, seconds]) => seconds && before(day));
  $("ovp-watcher").hidden = d.watcher !== false;
  const inHours = Math.max(...days.map(([, seconds]) => seconds)) >= 5400;
  hrCard("ovp-chart", [days, d.since, CH_ACCENT, CH_TEXT, i18nLang], (box) => chBars(box, {
    label: "Time in Geometry Dash each day", height: 120, left: 44, yTickCount: 3,
    yFmt: (v) => (inHours ? `${v} h` : `${v} min`),
    xTicks: [[0.5, 0, "start"], [15.5, 15], [29.5, 29, "end"]].map(([x, i, anchor]) => [x, hrDayLabel(days[i][0]), anchor]),
    series: [{ color: CH_ACCENT }],
    rows: days.map(([day, seconds]) => ({ values: [seconds / (inHours ? 3600 : 60)], colors: [before(day) ? CH_TEXT : CH_ACCENT],
      tip: [hrDayLabel(day), ptLong(seconds)] })),
  }));
}

// "A year ago today you got 74% on Bloodbath": what was done on this day, if anything was.
function ptThen(then) {
  $("ov-then").hidden = !then;
  if (!then) return;
  const years = then.months / 12;
  const text = then.beaten
    ? { 1: "A month ago today you beat {0}.", 6: "Six months ago today you beat {0}.", 12: "A year ago today you beat {0}." }[then.months] || "{1} years ago today you beat {0}."
    : { 1: "A month ago today you got {2} on {0}.", 6: "Six months ago today you got {2} on {0}.", 12: "A year ago today you got {2} on {0}." }[then.months] || "{1} years ago today you got {2} on {0}.";
  const fill = { "{0}": then.name, "{1}": String(years), "{2}": ovlPct(then.best) };
  $("ov-then").textContent = t(text).replace(/\{[012]\}/g, (part) => fill[part]);
}

async function ptLoad() {
  if (api() && api().get_play_time) ptRender(await api().get_play_time());
}

async function ptLoop() {
  clearTimeout(ptTimer);
  if (!$("view-overview").classList.contains("on")) return;
  try {
    if (!pageHidden()) await ptLoad();
  } catch (_) { /* (asked again in a moment) */ }
  clearTimeout(ptTimer);
  ptTimer = setTimeout(ptLoop, PT_EVERY_MS);
}
