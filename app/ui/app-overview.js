// GD Quiet page script: the Overview's level details (under the controls). The level
// you're playing, else the one you played last: its best, attempts, where it mutes and
// where you die.

let ovlKey = "";
let ovlTimer = null;
let ovlDeaths = null;   // get_deaths() for ovlKey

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
  const cfg = state.cfg || {};
  const levels = state.levels || [];
  const l = cfg.level_label_enabled ? ovlPick(levels) : null;
  renderSideLevel(l);
  $("ovl-group").hidden = !cfg.level_label_enabled;
  $("ovl-empty").hidden = Boolean(l);
  $("ovl-body").hidden = !l;
  if (!l) {
    ovlKey = "";
    return;
  }
  if (ovlKey !== l.key) {
    ovlKey = l.key;
    ovlDeaths = null;
    ovlLoop();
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
  renderOvDeaths();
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
function renderSideLevel(l) {
  const card = $("side-level");
  card.hidden = !l;
  if (!l) return;
  $("side-level-k").textContent = l.active ? "Playing now" : "Last played";
  $("side-level-name").textContent = l.name;
  $("side-level-best").textContent = l.best ? ovlPct(l.best) : "—";
  $("side-level-mute").textContent = levelZoneText(l);
  sideLevelFit();
}

function sideLevelFit() {
  const card = $("side-level");
  if (card.hidden) return;
  card.classList.remove("no-room");
  const box = card.parentElement;
  if (box.scrollHeight > box.clientHeight + 1) card.classList.add("no-room");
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
