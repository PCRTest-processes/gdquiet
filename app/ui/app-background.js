// GD Quiet page script: GD Quiet Watcher (app_background.py): its part of Settings, its terms, and
// what it kept track of on the Overview ("While GD Quiet was closed").

let bgdView = null;
let bgdTimer = null;

const bgdDay = (at) => new Date(at * 1000).toLocaleDateString(i18nLocale(), { year: "numeric", month: "long", day: "numeric" });
const bgdTime = (at) => new Date(at * 1000).toLocaleTimeString(i18nLocale(), { hour: "numeric", minute: "2-digit" });

// Whole sentences each, so they can be translated.
function bgdCount(runs, levels) {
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
  $("bgd-auto-row").hidden = !v.on;
  $("bgd-auto").classList.toggle("on", v.autostart);
  const state = v.terms_changed ? "Its terms have changed, so it's off until you've agreed to the new ones."
    : !v.installed ? "Only in the installed GD Quiet."
      : v.note ? v.note
        : v.on ? (v.running ? "On: it's waiting for you to close GD Quiet." : "On: it starts when you close GD Quiet.") : "";
  $("bgd-state").hidden = !state;
  $("bgd-state").classList.toggle("warn", Boolean(v.terms_changed || v.note));
  addonText("bgd-state", state);
  const last = v.last;
  $("bgd-last-row").hidden = !(v.on && last && last.runs);
  if (v.on && last && last.runs) {
    const parts = [bgdWhen(last), bgdCount(last.runs, last.levels_played), bgdLong(last.seconds), bgdOpen(last.open)].filter(Boolean);
    const sig = JSON.stringify(parts);
    if ($("bgd-last").dataset.sig !== sig) {
      $("bgd-last").dataset.sig = sig;
      $("bgd-last").replaceChildren(...parts.flatMap((p, i) => { const s = document.createElement("span"); s.textContent = p; return i ? [" · ", s] : [s]; }));
    }
  }
}

async function bgdLoop() {
  clearTimeout(bgdTimer);
  if (!$("view-settings").classList.contains("on")) return;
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
  $("bgd-read").addEventListener("click", () => bgdModal(true));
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
  $("ov-away-ok").addEventListener("click", () => {
    $("ov-away").hidden = true;
    mutate((a) => a.seen_background_summary());
  });
}

// ---- the Overview: while GD Quiet was closed ----

function bgdAway(state) {
  const last = state.background, box = $("ov-away");
  if (box.hidden !== !last) box.hidden = !last;
  if (!last) return;
  const sig = JSON.stringify(last) + i18nLang;
  if (box.dataset.sig === sig) return;
  box.dataset.sig = sig;
  addonText("ov-away-sub", [t(bgdCount(last.runs, last.levels_played)), t(bgdLong(last.seconds)), t(bgdOpen(last.open))].filter(Boolean).join(" · "));
  const cell = (cls, text, tag = "span") => { const el = document.createElement(tag); el.className = cls; el.textContent = text; return el; };
  $("ov-away-rows").replaceChildren(...(last.levels || []).map((lv) => {
    const row = cell("ov-away-row", "", "div");
    const name = cell("ov-away-name", lv.name);
    name.dataset.noI18n = "";
    row.append(name, cell("ov-away-n", lv.runs === 1 ? "1 attempt" : `${bkNum(lv.runs)} attempts`),
      cell("ov-away-best" + (lv.beaten || lv.new_best ? " up" : ""),
        lv.beaten ? "Beaten!" : lv.new_best ? (lv.before > 0 ? `New best: ${shortPct(lv.best)}% (was ${shortPct(lv.before)}%)` : `Best: ${shortPct(lv.best)}%`)
          : lv.best > 0 ? `Best: ${shortPct(lv.best)}%` : ""));
    return row;
  }));
}
