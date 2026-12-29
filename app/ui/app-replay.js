// GD Quiet page script: GD Replay, your year in Geometry Dash (replay.py works the numbers out).
// A story of slides (progress bars at the top, a click goes on, arrow keys, hold to pause), with
// snow falling the whole time and an animation of its own on each slide. Only Geometry Dash stats.

const RP = { data: null, slides: [], i: 0, start: 0, held: 0, paused: false, raf: 0, loaded: 0, built: "", fx: [], fxKind: "", faces: 0,
  counting: 0, pace: 0, frames: 0, late: 0 };
const rpReduce = window.matchMedia ? window.matchMedia("(prefers-reduced-motion: reduce)") : { matches: false };
// Who you are by when you play (replay.py's names), as a whole sentence each so it translates.
const RP_WHO = {
  "Early bird": "You're an early bird",
  "Daytime player": "You're a daytime player",
  "Evening grinder": "You're an evening grinder",
  "Night owl": "You're a night owl",
};
// Dates, months and numbers in the language picked in Settings (English: as Windows writes them).
const rpLoc = () => (typeof i18nLocale === "function" ? i18nLocale() : undefined);
const rpMonth = (i, style = "long") => new Date(2000, i, 1).toLocaleDateString(rpLoc(), { month: style }).replace(".", "");
const rpCap = (str) => str.charAt(0).toUpperCase() + str.slice(1);

// ---- the tab: shown in GD Replay's weeks only, with a banner on the Overview until it's been watched ----
function replayState(state) {
  const cfg = state.cfg || {}, year = state.replay_year;
  $("winter-replay").hidden = !year;   // (its switches: Settings > Winter limited)
  RP_SNOW.off = cfg.replay_snow === false;
  // The faces came in after the slides were made (the game wasn't found yet): put them in.
  const faces = typeof diffIcons === "object" && diffIcons ? Object.keys(diffIcons).length : 0;
  if (faces !== RP.faces) {
    RP.faces = faces;
    if (RP.slides.length) rpFaces();
  }
  const nav = $("nav-replay");
  if (nav) nav.hidden = !year || cfg.replay_tab === false;
  if (year) {   // (its last day: SHOW_UNTIL in replay.py)
    const until = `Until ${new Date(year + 1, 0, 7).toLocaleDateString(rpLoc(), { month: "short", day: "numeric" })}`;
    if ($("nav-replay-until").textContent !== until) $("nav-replay-until").textContent = until;
  }
  const banner = $("rp-banner");
  if (banner) {
    banner.hidden = !year || cfg.replay_banner === false || prefGet(`gdq-replay-seen-${year}`) === "1" || !navAvailable("replay");
    if (year) {
      const b = banner.querySelector("b");
      const want = `Your GD Replay ${year} is here`;
      if (b && b.textContent !== want) b.textContent = want;
    }
  }
}

// Before the window shows (app-preload.js): the Replay fetched and its slides made, so opening it is instant.
async function replayPreload() {
  if (!latestState || !latestState.replay_year || (latestState.cfg || {}).replay_tab === false || !api() || !api().get_replay) return;
  RP.data = await api().get_replay();
  RP.loaded = Date.now();
  const d = RP.data;
  if (!d || !d.available) return;
  const sig = d.year + ":" + JSON.stringify(d.stats);
  if (RP.built !== sig) {
    RP.built = sig;
    rpBuild(d.stats || { year: d.year, empty: true });
    RP.started = false;
  }
}

async function replayOpen() {
  if (RP.raf) return;   // (its tab clicked again while it plays: it carries on)
  if (!RP.data) {
    try {
      if (api() && api().get_replay) RP.data = await api().get_replay();
      RP.loaded = Date.now();
    } catch (_) {}
  } else if (Date.now() - RP.loaded > 60_000 && api() && api().get_replay) {
    // Opened at once with what's there; the newer numbers are fetched meanwhile and used the next
    // time it's opened (never mid-watch: that would start it again).
    RP.loaded = Date.now();
    api().get_replay().then((fresh) => { if (fresh) RP.data = fresh; }).catch(() => {});
  }
  const d = RP.data;
  if (!d || !d.available) return;
  if (prefGet(`gdq-replay-seen-${d.year}`) !== "1") prefSet(`gdq-replay-seen-${d.year}`, "1");
  const banner = $("rp-banner");
  if (banner) banner.hidden = true;
  const sig = d.year + ":" + JSON.stringify(d.stats);
  // From the start the first time. Opened again, it goes on with the slide it was left at, also when
  // there are newer numbers (never back to the first one by itself).
  const at = RP.started && RP.slides[RP.i] ? RP.slides[RP.i].id : "";
  if (RP.built !== sig) {
    RP.built = sig;
    rpBuild(d.stats || { year: d.year, empty: true });
  }
  rpGo(Math.max(0, RP.slides.findIndex((sl) => sl.id === at)));
  rpResize();
  rpSnowStart();
  if (!RP.raf) RP.raf = requestAnimationFrame(rpFrame);
  $("rp-stage").focus({ preventScroll: true });
}

// ---- little helpers ----
function rpEl(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined && text !== null) e.textContent = text;
  return e;
}
const rpN = (n) => Number(n || 0).toLocaleString(rpLoc());
const rpPct = (v) => (v === null || v === undefined ? "-" : `${Number(v).toFixed(Number(v) % 1 ? 2 : 0)}%`);
function rpDay(d) {
  if (!d) return "";
  const [y, m, day] = d.split("-").map(Number);
  return new Date(y, m - 1, day).toLocaleDateString(rpLoc(), { month: "long", day: "numeric" });
}
// (Put through t() itself: it goes inside other sentences, which only translate their own words.)
function rpHours(sec) {
  const h = sec / 3600;
  const tr = typeof t === "function" ? t : (x) => x;
  const num = (v, d) => Number(v).toLocaleString(rpLoc(), { maximumFractionDigits: d });
  return h >= 10 ? tr(`${num(h, 0)} hours`) : h >= 1 ? tr(`${num(h, 1)} hours`) : tr(`${Math.max(1, Math.round(sec / 60))} minutes`);
}
function rpHour(h) {
  return new Date(2000, 0, 1, h).toLocaleTimeString(rpLoc(), { hour: "numeric" });
}
// A line that comes in after the ones before it (its delay, in seconds).
function rpLine(tag, cls, text, delay) {
  const e = rpEl(tag, `rp-in ${cls || ""}`, text);
  e.style.setProperty("--d", `${delay}s`);
  return e;
}
// A big number that counts up when the slide shows. The finished number is in it too, unseen: it holds the
// place, and the one that changes lies over it, so the slide isn't laid out again at every step.
const rpCountText = (v, to, suffix) => (to % 1 ? v.toFixed(2) : Math.round(v).toLocaleString(rpLoc())) + suffix;
function rpCount(to, cls, delay, suffix = "") {
  const e = rpLine("b", `rp-count ${cls || ""}`, null, delay);
  e.dataset.to = String(to);
  e.dataset.suffix = suffix;
  e.dataset.noI18n = "";
  e.append(rpEl("span", "rp-final", rpCountText(Number(to), to, suffix)), rpEl("span", "rp-now", rpCountText(0, to, suffix)));
  return e;
}
// The difficulty faces the rest of the app shows (diffIcons: cut from the player's own Geometry
// Dash). Until they're in, the spot waits empty, and rpFaces() fills it when they come.
const RP_FACE_ALIAS = { demon: "hard_demon", na: "unrated" };
const RP_DIFF_ORDER = ["unrated", "na", "auto", "easy", "normal", "hard", "harder", "insane",
  "easy_demon", "medium_demon", "demon", "hard_demon", "insane_demon", "extreme_demon"];
function rpFaceSrc(diff) {
  const icons = typeof diffIcons === "object" && diffIcons ? diffIcons : {};
  const k = String(diff || "");
  return icons[k] || icons[RP_FACE_ALIAS[k]] || "";
}
function rpFace(diff, size) {
  const img = rpEl("img", "rp-face");
  img.alt = "";
  img.dataset.diff = String(diff || "");
  img.style.width = img.style.height = `${size}px`;
  const src = rpFaceSrc(diff);
  if (src) img.src = src;
  else img.classList.add("wait");
  return img;
}
function rpFaces() {
  document.querySelectorAll("#rp-slides img.rp-face.wait").forEach((img) => {
    const src = rpFaceSrc(img.dataset.diff);
    if (src) {
      img.src = src;
      img.classList.remove("wait");
    }
  });
}

// ---- the slides (only the ones there's something for) ----
function rpSlideList(s) {
  const list = [];
  const add = (id, dur, theme, build, fx = "") => list.push({ id, dur, theme, build, fx });
  if (s.empty) {
    add("empty", 0, "night", (el) => {
      el.append(rpLine("p", "rp-kicker", `GD Replay ${s.year}`, 0.1), rpLine("h2", "rp-title", "Nothing to replay yet", 0.35),
        rpLine("p", "rp-sub", "Play some levels with GD Quiet open, and your year shows up here.", 0.7));
    });
    return list;
  }
  add("intro", 8600, "night", (el) => rpIntro(el, s));
  if (s.attempts || s.runs) add("runs", 7000, "ice", (el) => {
    const rain = rpEl("div", "rp-cuberain");
    for (let i = 0; i < 26; i++) {
      const c = rpEl("i");
      c.style.left = `${(i * 37) % 100}%`;
      c.style.animationDelay = `${(i * 0.23) % 3}s`;
      c.style.animationDuration = `${2.6 + (i % 5) * 0.4}s`;
      rain.appendChild(c);
    }
    // (All your attempts, as the Levels tab counts them; the time is only from what GD Quiet saw this year.)
    el.append(rain, rpLine("p", "rp-kicker", "You've hit play", 0.2), rpCount(s.attempts || s.runs, "rp-huge", 0.55),
      rpLine("p", "rp-big", "attempts", 0.9),
      rpLine("p", "rp-sub", s.seconds ? `GD Quiet saw about ${rpHours(s.seconds)} of Geometry Dash this year, over ${rpN(s.sittings)} sittings.` : "", 1.6),
      rpLine("p", "rp-sub dim", s.longest_sitting > 1800 ? `Your longest sitting: ${rpHours(s.longest_sitting)} straight.` : "", 2.3));
  });
  if (s.days_played) add("days", 7200, "aurora", (el) => rpCalendar(el, s));
  if (s.months.filter((m) => m > 0).length >= 2) add("months", 6400, "sunset", (el) => rpMonths(el, s));
  if (s.peak_hour !== null && s.peak_hour !== undefined) add("clock", 7000, "dusk", (el) => rpClock(el, s));
  add("levels", 6600, "mint", (el) => rpLevels(el, s));
  add("most", 7200, "gold", (el) => rpMost(el, s));
  if (s.top.length >= 3) add("top", 7400, "violet", (el) => rpTop(el, s));
  if (s.beaten.length) add("beaten", 7600, "party", (el) => rpBeaten(el, s), "confetti");
  if (s.hardest_demon) add("demon", 7600, "demon", (el) => rpDemon(el, s));
  if (s.closest) add("close", 6600, "glitch", (el) => rpClose(el, s));
  if (s.grind && (!s.closest || s.grind.name !== s.closest.name)) add("grind", 6400, "steel", (el) => rpGrind(el, s));
  if (s.nemesis) add("nemesis", 7000, "blood", (el) => rpNemesis(el, s));
  if (s.new_bests) add("bests", 6800, "lime", (el) => rpBests(el, s));
  if (s.practice_runs && s.timed_runs) add("practice", 6400, "ocean", (el) => rpPractice(el, s));
  if (s.difficulties.length >= 2) add("diff", 6800, "candy", (el) => rpDiff(el, s));
  if (s.goals.length) add("goals", 6400, "mint", (el) => rpGoals(el, s));
  if (s.heart) add("heart", 6600, "rose", (el) => rpHeart(el, s));
  add("outro", 0, "night", (el) => rpOutro(el, s), "fireworks");
  return list;
}

function rpIntro(el, s) {
  const word = rpEl("h1", "rp-logo");
  [..."GD"].forEach((ch, i) => { const sp = rpEl("span", "rp-letter gd", ch); sp.style.setProperty("--d", `${0.15 + i * 0.12}s`); word.appendChild(sp); });
  word.appendChild(rpEl("span", "rp-gap"));
  [..."REPLAY"].forEach((ch, i) => { const sp = rpEl("span", "rp-letter", ch); sp.style.setProperty("--d", `${0.45 + i * 0.09}s`); word.appendChild(sp); });
  const year = rpLine("div", "rp-year", String(s.year), 1.15);
  const runner = rpEl("canvas", "rp-runner");
  runner.id = "rp-runner";
  runner.setAttribute("aria-hidden", "true");
  el.append(word, year, rpLine("p", "rp-sub", "Your year in Geometry Dash", 1.7), rpLine("p", "rp-hint", "Click to go on · hold to pause", 2.4), runner);
}

function rpCalendar(el, s) {
  el.append(rpLine("p", "rp-kicker", "You showed up", 0.1));
  const head = rpLine("h2", "rp-title", "", 0.3);
  head.append(rpCount(s.days_played, "rp-inline", 0.3), document.createTextNode(s.days_played === 1 ? " day" : " days"));
  el.appendChild(head);
  const box = rpEl("div", "rp-cal-box");
  box.style.setProperty("--d", "0.75s");
  const grid = rpEl("div", "rp-cal");
  const y = s.year;
  const first = new Date(y, 0, 1);
  const offset = first.getDay();
  const max = Math.max(1, ...Object.values(s.day_runs || {}));
  const daysInYear = (new Date(y + 1, 0, 1) - first) / 86400000;
  for (let i = 0; i < offset; i++) grid.appendChild(rpEl("i", "blank"));
  for (let n = 0; n < daysInYear; n++) {
    const dt = new Date(y, 0, 1 + n);
    const key = `${y}-${String(dt.getMonth() + 1).padStart(2, "0")}-${String(dt.getDate()).padStart(2, "0")}`;
    const runs = (s.day_runs || {})[key] || 0;
    const c = rpEl("i", runs ? `on l${Math.min(4, Math.ceil((runs / max) * 4))}` : "");
    if (key === s.busiest_day.day) c.classList.add("peak");
    c.title = runs ? `${rpDay(key)}: ${rpN(runs)} attempts` : "";
    grid.appendChild(c);
  }
  box.appendChild(grid);
  el.appendChild(box);
  const months = rpLine("div", "rp-cal-months", "", 0.6);
  for (let i = 0; i < 12; i++) months.appendChild(rpEl("span", "", rpMonth(i, "short")));
  el.appendChild(months);
  el.append(rpLine("p", "rp-sub", `Busiest day: ${rpDay(s.busiest_day.day)}, with ${rpN(s.busiest_day.runs)} attempts.`, 2.2));
  if (s.streak.days >= 2) el.append(rpLine("p", "rp-sub dim", `Longest streak: ${s.streak.days} days in a row (${rpDay(s.streak.from)} to ${rpDay(s.streak.to)}).`, 2.8));
}

function rpMonths(el, s) {
  const top = Math.max(...s.months);
  const best = s.months.indexOf(top);
  el.append(rpLine("p", "rp-kicker", "Month by month", 0.1), rpLine("h2", "rp-title", `${rpCap(rpMonth(best))} was your month`, 0.3));
  const chart = rpLine("div", "rp-bars-chart", "", 0.5);
  s.months.forEach((n, i) => {
    const col = rpEl("div", `rp-col${i === best ? " best" : ""}`);
    const bar = rpEl("i");
    bar.style.setProperty("--bh", `${Math.max(2, (n / Math.max(1, top)) * 100)}%`);
    bar.style.setProperty("--d", `${0.7 + i * 0.12}s`);
    col.append(rpEl("span", "rp-col-n", n ? rpN(n) : ""), bar, rpEl("span", "rp-col-m", rpMonth(i, "short")));
    chart.appendChild(col);
  });
  el.appendChild(chart);
  el.append(rpLine("p", "rp-sub", `${rpN(top)} attempts in ${rpMonth(best)} alone.`, 2.6));
}

function rpClock(el, s) {
  const night = ["Night owl", "Evening grinder"].includes(s.personality);
  el.append(rpLine("p", "rp-kicker", "When you play", 0.1));
  const wrap = rpLine("div", "rp-clock", "", 0.35);
  const NS = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(NS, "svg");
  svg.setAttribute("viewBox", "-122 -122 244 244");
  const face = document.createElementNS(NS, "circle");
  face.setAttribute("r", "102");
  face.setAttribute("class", "rp-clock-face");
  svg.appendChild(face);
  for (let h = 0; h < 24; h++) {
    const a = ((h / 24) * 360 - 90) * Math.PI / 180;
    const tick = document.createElementNS(NS, "line");
    const r0 = h % 6 ? 98 : 94;
    tick.setAttribute("x1", String(Math.cos(a) * r0));
    tick.setAttribute("y1", String(Math.sin(a) * r0));
    tick.setAttribute("x2", String(Math.cos(a) * 102));
    tick.setAttribute("y2", String(Math.sin(a) * 102));
    tick.setAttribute("class", "rp-clock-tick");
    svg.appendChild(tick);
  }
  const max = Math.max(1, ...s.hours);
  s.hours.forEach((n, h) => {
    const a0 = ((h / 24) * 360 - 90) * Math.PI / 180, a1 = (((h + 1) / 24) * 360 - 90) * Math.PI / 180;
    const r0 = 30, r1 = 30 + (n / max) * 60;
    const p = document.createElementNS(NS, "path");
    p.setAttribute("d", `M${r0 * Math.cos(a0)} ${r0 * Math.sin(a0)} L${r1 * Math.cos(a0)} ${r1 * Math.sin(a0)} A${r1} ${r1} 0 0 1 ${r1 * Math.cos(a1)} ${r1 * Math.sin(a1)} L${r0 * Math.cos(a1)} ${r0 * Math.sin(a1)} Z`);
    p.setAttribute("class", `rp-wedge${h === s.peak_hour ? " peak" : ""}`);
    p.style.setProperty("--d", `${0.5 + h * 0.06}s`);
    svg.appendChild(p);
  });
  [0, 6, 12, 18].forEach((h) => {
    const t = document.createElementNS(NS, "text");
    const a = ((h / 24) * 360 - 90) * Math.PI / 180;
    t.setAttribute("x", String(Math.cos(a) * 113));
    t.setAttribute("y", String(Math.sin(a) * 113 + 3.5));
    t.setAttribute("class", "rp-clock-l");
    t.textContent = rpHour(h);
    svg.appendChild(t);
  });
  wrap.appendChild(svg);
  const icon = rpEl("span", `rp-sky ${night ? "moon" : "sun"}`);
  wrap.appendChild(icon);
  el.appendChild(wrap);
  el.append(rpLine("h2", "rp-title glow", RP_WHO[s.personality] || s.personality, 2.2),
    rpLine("p", "rp-sub", `You played the most around ${rpHour(s.peak_hour)}.`, 2.7));
}

function rpLevels(el, s) {
  el.append(rpLine("p", "rp-kicker", "Your levels", 0.1));
  const t = rpLine("h2", "rp-title", "", 0.3);
  t.append(rpCount(s.levels_played, "rp-inline", 0.3), document.createTextNode(s.levels_played === 1 ? " level played" : " levels played"));
  el.appendChild(t);
  if (s.levels_this_year) el.append(rpLine("p", "rp-sub", `${rpN(s.levels_this_year)} of them played this year with GD Quiet open.`, 0.8));
  const wall = rpLine("div", "rp-wall", "", 1.0);
  (s.names && s.names.length ? s.names : s.top.map((x) => x.name)).slice(0, 18).forEach((name, i) => {
    const tile = rpEl("div", "rp-tile");
    tile.style.setProperty("--d", `${1.1 + i * 0.12}s`);
    tile.append(rpEl("span", "", name));
    wall.appendChild(tile);
  });
  el.appendChild(wall);
}

function rpRing(pct, beaten, delay) {
  const NS = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(NS, "svg");
  svg.setAttribute("viewBox", "0 0 120 120");
  svg.setAttribute("class", `rp-in rp-ring${beaten ? " won" : ""}`);
  svg.style.setProperty("--d", `${delay}s`);
  svg.innerHTML = `<circle cx="60" cy="60" r="50" class="t" pathLength="100"/><circle cx="60" cy="60" r="50" class="f" pathLength="100" style="--p:${Math.max(0, Math.min(100, pct || 0))};--d:${delay + 0.3}s"/>`;
  return svg;
}

function rpMost(el, s) {
  const m = s.most_played;
  const spot = rpEl("div", "rp-spot");
  spot.append(rpEl("i"), rpEl("i"));
  el.append(spot, rpLine("p", "rp-kicker", "Your most played level", 0.1));
  const name = rpEl("h2", "rp-name");
  [...m.name].forEach((ch, i) => { const sp = rpEl("span", "rp-slam", ch === " " ? "\u00a0" : ch); sp.style.setProperty("--d", `${0.4 + i * 0.05}s`); name.appendChild(sp); });
  el.appendChild(name);
  if (m.difficulty_name) el.append(rpLine("p", "rp-sub dim", m.difficulty_name, 0.9 + m.name.length * 0.05));
  const row = rpLine("div", "rp-row", "", 1.4);
  const left = rpEl("div", "rp-stat");
  left.append(rpCount(m.runs, "rp-big", 1.5), rpEl("span", "", "attempts"));
  const right = rpEl("div", "rp-stat ring");
  const won = m.beaten || m.ever;
  right.append(rpRing(won ? 100 : m.best, won, 1.7), rpEl("span", "", won ? "beaten!" : `best ${rpPct(m.best)}`));
  row.append(left, right);
  el.appendChild(row);
  el.append(rpLine("p", "rp-sub", m.beaten ? "And you beat it. Worth every attempt." : m.ever ? "Beaten before, and you still kept coming back." : "One day it's yours.", 3.0));
}

function rpTop(el, s) {
  el.append(rpLine("p", "rp-kicker", "Your top levels", 0.1), rpLine("h2", "rp-title", "The ones you couldn't stop playing", 0.3));
  const list = rpEl("ol", "rp-top");
  const top = s.top.slice(0, 5);
  const max = Math.max(...top.map((x) => x.runs));
  top.slice().reverse().forEach((lv, j) => {
    const i = top.length - 1 - j;
    const li = rpEl("li", `rp-top-row${i === 0 ? " first" : ""}`);
    li.style.setProperty("--d", `${0.7 + j * 0.45}s`);
    li.style.setProperty("--w", `${(lv.runs / max) * 100}%`);
    li.style.order = String(i);
    li.append(rpEl("b", "rp-rank", `#${i + 1}`), rpFace(lv.difficulty, 26));
    const txt = rpEl("div", "rp-top-txt");
    txt.append(rpEl("span", "rp-top-name", lv.name), rpEl("span", "rp-top-bar"));
    li.append(txt, rpEl("span", "rp-top-n", `${rpN(lv.runs)}${lv.beaten || lv.ever ? "  ✓" : ""}`));
    list.appendChild(li);
  });
  el.appendChild(list);
}

function rpBeaten(el, s) {
  el.append(rpLine("p", "rp-kicker", "Levels beaten", 0.1));
  const t = rpLine("h2", "rp-title", "", 0.25);
  t.append(document.createTextNode("You've beaten "), rpCount(s.beaten.length, "rp-inline", 0.25), document.createTextNode(s.beaten.length === 1 ? " level" : " levels"));
  el.appendChild(t);
  if (s.demons_beaten) el.append(rpLine("p", "rp-big gold", s.demons_beaten === 1 ? "including 1 demon" : `including ${s.demons_beaten} demons`, 0.9));
  const names = rpEl("div", "rp-cascade");
  const rank = (d) => RP_DIFF_ORDER.indexOf(String(d || ""));
  const hardest = s.beaten.slice().sort((a, b) => rank(b.difficulty) - rank(a.difficulty) || String(a.beat_day).localeCompare(String(b.beat_day)));
  hardest.slice(0, 10).forEach((lv, i) => {
    const row = rpLine("div", "rp-beat", "", 1.3 + i * 0.22);
    row.append(rpFace(lv.difficulty, 24), rpEl("span", "rp-beat-name", lv.name), rpEl("span", "dim", rpDay(lv.beat_day)));
    names.appendChild(row);
  });
  if (s.beaten.length > 10) names.appendChild(rpLine("div", "rp-beat dim", `and ${s.beaten.length - 10} more`, 1.3 + 10 * 0.22));
  el.appendChild(names);
}

function rpDemon(el, s) {
  const d = s.hardest_demon;
  const rings = rpEl("div", "rp-shock");
  for (let i = 0; i < 3; i++) { const r = rpEl("i"); r.style.animationDelay = `${1.2 + i * 0.35}s`; rings.appendChild(r); }
  el.append(rings, rpLine("p", "rp-kicker", "Your hardest demon", 0.2));
  const face = rpLine("div", "rp-demon-face", "", 0.6);
  face.appendChild(rpFace(d.difficulty, 120));
  el.append(face, rpLine("h2", "rp-name fire", d.name, 1.2), rpLine("p", "rp-big", d.difficulty_name, 1.8),
    rpLine("p", "rp-sub", d.beat_day ? `Beaten on ${rpDay(d.beat_day)}, after ${rpN(d.runs)} attempts.` : `Beaten after ${rpN(d.runs)} attempts.`, 2.4));
}

function rpClose(el, s) {
  const c = s.closest;
  el.append(rpLine("p", "rp-kicker", "So close", 0.1), rpLine("h2", "rp-name", c.name, 0.35));
  const bar = rpLine("div", "rp-close", "", 0.8);
  const fill = rpEl("i");
  fill.style.setProperty("--p", `${c.best}%`);
  const track = rpEl("div", "rp-close-track");
  track.appendChild(fill);
  bar.append(track, rpEl("span", "rp-close-end", "100%"));
  el.append(bar, rpCount(c.best, "rp-huge glitch", 1.1, "%"),
    rpLine("p", "rp-sub", c.best >= 90 ? `Your best on it, after ${rpN(c.runs)} attempts. It's right there.` : `Your best on it, after ${rpN(c.runs)} attempts. Getting there.`, 3.0));
}

function rpGrind(el, s) {
  const g = s.grind;
  el.append(rpLine("p", "rp-kicker", "Still grinding", 0.1));
  const odo = rpLine("div", "rp-odo", "", 0.4);
  String(g.runs).split("").forEach((digit, i) => {
    const col = rpEl("span", "rp-odo-col");
    const strip = rpEl("span", "rp-odo-strip");
    for (let k = 0; k <= 9; k++) strip.appendChild(rpEl("span", "", String(k)));
    strip.style.setProperty("--to", digit);
    strip.style.setProperty("--d", `${0.6 + i * 0.25}s`);
    col.appendChild(strip);
    odo.appendChild(col);
  });
  el.append(odo, rpLine("p", "rp-big", `attempts on ${g.name}`, 1.6),
    rpLine("p", "rp-sub", g.best ? `Best so far: ${rpPct(g.best)}. Not beaten. Yet.` : "Not beaten. Yet.", 2.4));
}

function rpNemesis(el, s) {
  const n = s.nemesis;
  el.append(rpLine("p", "rp-kicker", "Your nemesis", 0.1));
  const big = rpLine("div", "rp-nemesis", "", 0.4);
  big.append(rpEl("b", "", `${n.percent}%`), rpEl("i", "rp-crack"));
  el.append(big, rpLine("p", "rp-big", `on ${n.name}`, 1.2), rpLine("p", "rp-sub", `You died right there ${rpN(n.deaths)} times.`, 1.8));
  const hist = rpLine("div", "rp-hist", "", 2.2);
  const bins = s.death_bins || [];
  const pairs = [];
  for (let p = 0; p < 100; p += 2) pairs.push((bins[p] || 0) + (bins[p + 1] || 0));
  const max = Math.max(1, ...pairs);
  for (let p = 0; p < 100; p += 2) {
    const v = pairs[p / 2];
    const b = rpEl("i", p === n.percent - (n.percent % 2) ? "hot" : "");
    b.style.setProperty("--bh", `${Math.max(2, (v / max) * 100)}%`);
    b.style.setProperty("--d", `${2.3 + p * 0.012}s`);
    hist.appendChild(b);
  }
  el.appendChild(hist);
  el.append(rpLine("p", "rp-sub dim", `${rpN(s.deaths)} deaths on full runs this year, all told.`, 3.4));
}

function rpBests(el, s) {
  el.append(rpLine("p", "rp-kicker", "Getting better", 0.1));
  const stairs = rpLine("div", "rp-stairs", "", 0.3);
  for (let i = 0; i < 8; i++) { const st = rpEl("i"); st.style.setProperty("--bh", `${18 + i * 11}%`); st.style.setProperty("--d", `${0.4 + i * 0.12}s`); stairs.appendChild(st); }
  stairs.appendChild(rpEl("i", "rp-climber"));
  el.appendChild(stairs);
  const t = rpLine("h2", "rp-title", "", 0.6);
  t.append(rpCount(s.new_bests, "rp-inline", 0.6), document.createTextNode(s.new_bests === 1 ? " new best" : " new bests"));
  el.appendChild(t);
  const l = s.biggest_leap;
  if (l) el.append(rpLine("p", "rp-big", `Biggest leap: ${l.name}`, 1.6), rpLine("p", "rp-sub", `${rpPct(l.from)} to ${rpPct(l.to)} in one day.`, 2.2));
}

function rpPractice(el, s) {
  const share = Math.round((s.practice_runs / s.timed_runs) * 100);
  el.append(rpLine("p", "rp-kicker", "Practice makes perfect", 0.1));
  const NS = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(NS, "svg");
  svg.setAttribute("viewBox", "0 0 120 120");
  svg.setAttribute("class", "rp-in rp-donut");
  svg.style.setProperty("--d", "0.4s");
  svg.innerHTML = `<circle cx="60" cy="60" r="46" class="a" pathLength="100"/><circle cx="60" cy="60" r="46" class="b" pathLength="100" style="--p:${share}"/>`;
  const wrap = rpEl("div", "rp-donut-wrap");
  wrap.append(svg, rpCount(share, "rp-donut-n", 0.6, "%"));
  el.append(wrap, rpLine("h2", "rp-title", "of your runs were practice", 1.6),
    rpLine("p", "rp-sub", "From a checkpoint or a start position. The rest went for it from the start.", 2.2));
}

function rpDiff(el, s) {
  el.append(rpLine("p", "rp-kicker", "Every difficulty", 0.1), rpLine("h2", "rp-title", "What you took on", 0.3));
  const row = rpEl("div", "rp-diffs");
  s.difficulties.forEach((d, i) => {
    const c = rpLine("div", "rp-diff", "", 0.6 + i * 0.18);
    c.append(rpFace(d.difficulty, 46), rpEl("b", "", rpN(d.levels)), rpEl("span", "", d.name));
    row.appendChild(c);
  });
  el.appendChild(row);
}

function rpGoals(el, s) {
  el.append(rpLine("p", "rp-kicker", "Goals reached", 0.1));
  const t = rpLine("h2", "rp-title", "", 0.3);
  t.append(rpCount(s.goals.length, "rp-inline", 0.3), document.createTextNode(s.goals.length === 1 ? " goal smashed" : " goals smashed"));
  el.appendChild(t);
  const list = rpEl("div", "rp-goals");
  s.goals.slice(0, 7).forEach((g, i) => {
    const row = rpLine("div", "rp-goal", "", 0.9 + i * 0.3);
    row.append(rpEl("i", "rp-stamp"), rpEl("span", "", g.text || "A goal"));
    list.appendChild(row);
  });
  el.appendChild(list);
}

function rpHeart(el, s) {
  const h = s.heart;
  el.append(rpLine("p", "rp-kicker", "Heart in your mouth", 0.1));
  const beat = rpLine("div", "rp-beat-heart", "", 0.4);
  beat.style.setProperty("--beat", `${(60 / Math.max(40, h.max_bpm)).toFixed(3)}s`);
  beat.innerHTML = '<svg viewBox="0 0 32 30"><path d="M16 28S2 19.5 2 10A7 7 0 0 1 16 6.5 7 7 0 0 1 30 10C30 19.5 16 28 16 28z"/></svg>';
  el.append(beat, rpCount(h.max_bpm, "rp-huge", 0.8, ""), rpLine("p", "rp-big", "BPM, your highest", 1.4),
    rpLine("p", "rp-sub", `On ${h.name}, ${new Date(h.at * 1000).toLocaleDateString(rpLoc(), { month: "long", day: "numeric" })}.`, 2.0));
}

function rpOutro(el, s) {
  el.append(rpLine("p", "rp-kicker", `GD Replay ${s.year}`, 0.1), rpLine("h2", "rp-title", "That was your year", 0.3));
  const card = rpLine("div", "rp-card", "", 0.7);
  const cell = (label, value, cls = "") => { const c = rpEl("div", `rp-card-cell ${cls}`); c.append(rpEl("b", "", value), rpEl("span", "", label)); return c; };
  card.append(
    cell("attempts", rpN(s.attempts || s.runs), "big"),
    cell("played", s.seconds ? rpHours(s.seconds) : "-"),
    cell("levels played", rpN(s.levels_played)),
    cell("levels beaten", rpN(s.beaten.length)),
    cell("demons", rpN(s.demons_beaten)),
    cell("days played", rpN(s.days_played)),
    cell("most played", s.most_played.name, "wide"),
    cell("play style", s.personality || "-", "wide"),
  );
  el.appendChild(card);
  const again = rpLine("button", "rp-again", "Watch again", 1.6);
  again.type = "button";
  again.addEventListener("click", (e) => { e.stopPropagation(); rpGo(0); });
  const save = rpEl("button", "rp-again rp-save", "Save as a picture");
  save.type = "button";
  save.addEventListener("click", (e) => { e.stopPropagation(); rpSavePicture(save, s); });
  const row = rpLine("div", "rp-end", null, 1.6);
  again.classList.remove("rp-in");
  row.append(save, again);
  el.append(rpLine("p", "rp-sub", `See you in ${s.year + 1}.`, 1.3), row);
}

// ---- your year as one picture (1080 x 1350), to share: made here and saved where you pick, sent nowhere ----
const RP_PIC = { w: 1080, h: 1350, font: '"Segoe UI Variable Display","Segoe UI Variable","Segoe UI",system-ui,sans-serif' };

function rpPictureFace(diff) {   // (null when Geometry Dash's own pictures weren't found)
  const src = rpFaceSrc(diff);
  if (!src) return Promise.resolve(null);
  return new Promise((done) => {
    const img = new Image();
    img.onload = () => done(img);
    img.onerror = () => done(null);
    img.src = src;
  });
}

async function rpPicture(s) {
  const tr = typeof t === "function" ? t : (x) => x;
  const { w, h, font } = RP_PIC, cv = document.createElement("canvas");
  cv.width = w;
  cv.height = h;
  const played = s.most_played, demon = s.hardest_demon;
  const [face, demonFace] = await Promise.all([rpPictureFace(played.difficulty), demon ? rpPictureFace(demon.difficulty) : null]);
  rpWorldPicture(cv, "night");
  const ctx = cv.getContext("2d");
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  ctx.textBaseline = "alphabetic";
  const text = (str, x, y, size, weight, color, align = "left", spacing = 0) => {
    ctx.font = `${weight} ${size}px ${font}`;
    ctx.letterSpacing = `${spacing}px`;
    ctx.fillStyle = color;
    ctx.textAlign = align;
    ctx.fillText(str, x, y);
  };
  // `str` in one line of `room`: a little smaller first, then cut with "…".
  const fit = (str, x, y, room, size, smallest, weight, color, align) => {
    let sz = size, out = String(str);
    const wide = (v) => { ctx.font = `${weight} ${sz}px ${font}`; ctx.letterSpacing = "0px"; return ctx.measureText(v).width; };
    while (wide(out) > room && sz > smallest) sz -= 1;
    if (wide(out) > room) {
      const all = [...out];
      while (all.length > 1 && wide(all.join("") + "…") > room) all.pop();
      out = all.join("").trimEnd() + "…";
    }
    text(out, x, y, sz, weight, color, align);
  };

  // GD REPLAY and the year, as on the first slide.
  ctx.font = `900 92px ${font}`;
  ctx.letterSpacing = "2px";
  const gd = ctx.measureText("GD ").width, all = gd + ctx.measureText("REPLAY").width;
  text("GD", (w - all) / 2, 150, 92, 900, "#ffd25e", "left", 2);
  text("REPLAY", (w - all) / 2 + gd, 150, 92, 900, "#ffffff", "left", 2);
  text(String(s.year), w / 2, 262, 116, 900, "#9be7ff", "center", -3);

  // The numbers.
  const X = 70, W = w - 2 * X, gap = 16;
  const box = (x, y, bw, bh) => {
    ctx.fillStyle = "rgba(14,18,46,.9)";
    ctx.strokeStyle = "rgba(255,255,255,.2)";
    ctx.lineWidth = 2;
    rpRoundRect(ctx, x, y, bw, bh, 8);
    ctx.fill();
    ctx.stroke();
  };
  const LABEL = "rgba(255,255,255,.7)";
  const label = (str, x, y, room, align) => fit(tr(str).toLocaleUpperCase(rpLoc()), x, y, room, 21, 14, 700, LABEL, align);
  let y = 312;
  box(X, y, W, 178);
  fit(rpN(s.attempts || s.runs), w / 2, y + 104, W - 60, 104, 60, 900, "#ffffff", "center");
  label("attempts", w / 2, y + 148, W - 60, "center");
  y += 178 + gap;
  const row = (cells) => {
    const cw = (W - gap * (cells.length - 1)) / cells.length;
    cells.forEach(([name, value], i) => {
      const x = X + i * (cw + gap);
      box(x, y, cw, 124);
      fit(value, x + 24, y + 64, cw - 48, 46, 24, 800, "#ffffff");
      label(name, x + 24, y + 98, cw - 48);
    });
    y += 124 + gap;
  };
  row([["played", s.seconds ? rpHours(s.seconds) : "-"], ["levels played", rpN(s.levels_played)], ["days played", rpN(s.days_played)]]);
  row([["levels beaten", rpN(s.beaten.length)], ["demons", rpN(s.demons_beaten)], ["play style", s.personality ? tr(s.personality) : "-"]]);
  const wide = (name, value, img) => {
    box(X, y, W, 124);
    if (img) ctx.drawImage(img, X + 22, y + 19, 86, 86);
    const at = X + (img ? 128 : 24);
    fit(value, at, y + 64, X + W - at - 24, 46, 28, 800, "#ffffff");
    label(name, at, y + 98, X + W - at - 24);
    y += 124 + gap;
  };
  wide("most played", played.name, face);
  if (demon) wide("hardest demon", demon.name, demonFace);

  // The cube, over the first spikes of its level; and where this comes from.
  const ground = h * RP_GROUND, B = 58;
  rpRunSpike(ctx, 236, ground, B);
  rpRunSpike(ctx, 236 + B, ground, B);
  rpRunCube(ctx, 150, ground - B * 1.7, B, 24);
  rpRunBlock(ctx, w - 70 - B * 3, ground - B, B * 3, B, B);
  text("plugtopower.com/gdquiet", w / 2, h - 36, 28, 700, "#ffffff", "center");
  return cv;
}

async function rpSavePicture(btn, s) {
  if (btn.disabled) return;
  btn.disabled = true;
  try {
    const got = await api().save_replay_picture((await rpPicture(s)).toDataURL("image/png"));
    if (got.cancelled) return;
    btn.textContent = got.ok ? "Saved" : "Couldn't save it";
    setTimeout(() => { btn.textContent = "Save as a picture"; }, 2500);
  } finally {
    btn.disabled = false;
  }
}

// ---- building and moving through the slides ----
function rpBuild(stats) {
  RP.slides = rpSlideList(stats);
  const box = $("rp-slides"), bars = $("rp-bars");
  box.replaceChildren();
  bars.replaceChildren();
  RP.slides.forEach((sl, i) => {
    const el = rpEl("div", `rp-slide theme-${sl.theme}`);
    el.dataset.id = sl.id;
    const inner = rpEl("div", "rp-inner");
    sl.build(inner, stats);
    el.appendChild(inner);
    box.appendChild(el);
    const bar = rpEl("span", "rp-bar");
    bar.appendChild(rpEl("i"));
    bars.appendChild(bar);
    sl.el = el;
    sl.bar = bar;
    void i;
  });
}

function rpGo(i) {
  if (!RP.slides.length) return;
  RP.started = true;
  RP.i = Math.max(0, Math.min(RP.slides.length - 1, i));
  rpPause(false);   // (moved on while paused: it plays, or the new slide would wait there empty)
  RP.start = performance.now();
  RP.held = 0;
  RP.slides.forEach((sl, k) => {
    // Restarts its animations: the class comes off, a frame passes, and it goes back on.
    sl.el.classList.remove("on");
    sl.bar.classList.toggle("done", k < RP.i);
    sl.bar.classList.remove("now");
  });
  const sl = RP.slides[RP.i];
  void sl.el.offsetWidth;
  sl.el.classList.add("on");
  sl.bar.classList.add("now");
  sl.bar.style.setProperty("--dur", `${(sl.dur || 1) / 1000}s`);
  const fill = sl.bar.firstChild;
  fill.style.animation = "none";
  void fill.offsetWidth;
  fill.style.animation = "";
  rpCounters(sl.el);
  rpWorldTheme(sl.theme);
  if (sl.id === "intro") rpRunReset();
  RP.fxKind = sl.fx;
  RP.fx = [];
  RP.fxNext = 0;
  $("rp-fx").hidden = !sl.fx;
  if (sl.fx === "confetti") rpConfetti(160);
  $("rp-stage").dataset.slide = sl.id;
  const back = $("rp-prev");
  // (A button that's switched off doesn't pass the arrow keys on.)
  if (!RP.i && document.activeElement === back) $("rp-stage").focus({ preventScroll: true });
  back.disabled = !RP.i;
}

function rpCounters(root) {
  const run = ++RP.counting;   // (another slide, or this one again: the numbers still counting stop)
  root.querySelectorAll(".rp-count").forEach((c) => {
    const to = Number(c.dataset.to || 0);
    const delay = parseFloat(c.style.getPropertyValue("--d")) || 0;
    const t0 = performance.now() + delay * 1000;
    const dur = Math.min(1800, 700 + Math.log10(Math.max(10, to)) * 300);
    const text = c.lastChild.firstChild;
    const show = (v) => {
      const now = rpCountText(v, to, c.dataset.suffix || "");
      if (text.data !== now) text.data = now;
    };
    const step = (now) => {
      if (run !== RP.counting) return;
      const k = Math.max(0, Math.min(1, (now - t0) / dur));
      show(to * (1 - Math.pow(1 - k, 3)));
      if (k < 1) requestAnimationFrame(step);
    };
    show(rpReduce.matches ? to : 0);
    if (!rpReduce.matches) requestAnimationFrame(step);
  });
}

// A slower PC: if a third of the frames come late over a while, the scene and the snow are drawn smaller
// and without the aurora, and if that isn't enough, with less snow and less often. (The slides on top of
// them stay as they are.)
function rpPace(gap) {
  if (RP.pace > 1) return;
  RP.frames += 1;
  if (gap > 30) RP.late += 1;
  if (RP.frames < 90) return;
  if (RP.late > 30) {
    RP.pace += 1;
    RPW.lite = true;
    if (RP.pace === 1) rpResize();
    else RP_SNOW.flakes = RP_SNOW.flakes.filter((_, i) => i % 2);
  }
  RP.frames = RP.late = 0;
}

function rpFrame(now) {
  RP.raf = 0;
  const view = $("view-replay");
  if (!view || !view.classList.contains("on")) {
    RP.lastT = 0;
    return;
  }
  if (pageHidden()) {
    if (!RP.paused) {
      rpPause(true);
      RP.autoPaused = true;
    }
    RP.lastT = 0;
    setTimeout(() => { if (!RP.raf) RP.raf = requestAnimationFrame(rpFrame); }, 250);
    return;
  }
  if (RP.autoPaused) {
    RP.autoPaused = false;
    rpPause(false);
  }
  const dt = RP.lastT ? Math.min(0.05, (now - RP.lastT) / 1000) : 0;
  if (RP.lastT) rpPace(now - RP.lastT);
  RP.lastT = now;
  const sl = RP.slides[RP.i];
  if (sl && sl.dur && !RP.paused && now - RP.start - RP.held >= sl.dur && RP.i < RP.slides.length - 1) rpGo(RP.i + 1);
  // Paused (or less motion wanted in Windows): everything holds still.
  const live = RP.paused || rpReduce.matches ? 0 : dt;
  // The scene behind: every other frame (it moves slowly), with both frames' time; every frame on
  // the intro, where the trees and ground run past with the cube.
  RP.worldDt = (RP.worldDt || 0) + live;
  RP.worldFrame = (RP.worldFrame || 0) + 1;
  if (RP.worldFrame % (RP.pace > 1 ? 3 : 2) === 0 || (sl && sl.id === "intro")) {
    rpWorldDraw(now, RP.worldDt);
    RP.worldDt = 0;
  }
  if (sl && sl.id === "intro") rpRunDraw(now, live);
  else RPW.run = 0;
  rpSnowDraw(now, live);
  rpFxDraw(now);
  RP.raf = requestAnimationFrame(rpFrame);
}

function rpPause(on) {
  RP.autoPaused = false;   // (a pause or play by hand takes over from the one while hidden)
  if (on === RP.paused) return;
  RP.paused = on;
  if (on) RP.pausedAt = performance.now();
  else RP.held += performance.now() - (RP.pausedAt || performance.now());
  $("rp-stage").classList.toggle("rp-paused", on);
}

// ---- the canvases (the scene, the snow and the level are in app-replay-world.js), confetti and fireworks ----
function rpResize() {
  const stage = $("rp-stage");
  if (!stage) return;
  const full = Math.min(2, window.devicePixelRatio || 1), dpr = RP.pace ? full * 0.6 : full;
  const w = stage.clientWidth, h = stage.clientHeight;
  for (const id of ["rp-snow", "rp-fx"]) {
    const cv = $(id);
    cv.width = Math.round(w * dpr);
    cv.height = Math.round(h * dpr);
  }
  Object.assign(RP_SNOW, { w, h, dpr });
  rpWorldResize(w, h, dpr);
  rpRunSize(w, h, full);
  // (A canvas is empty after its size changes: drawn again at once, so it never blinks.)
  const now = performance.now();
  rpWorldDraw(now, 0);
  rpSnowDraw(now, 0);
}
const RP_COLORS = ["#ffd25e", "#ff6b8b", "#6ee7ff", "#a78bfa", "#5eead4", "#ffffff", "#fb923c"];
function rpConfetti(n) {
  for (let i = 0; i < n; i++) {
    RP.fx.push({ kind: "c", x: 0.5 + (Math.random() - 0.5) * 0.3, y: 0.55, vx: (Math.random() - 0.5) * 0.9, vy: -0.6 - Math.random() * 0.8,
      rot: Math.random() * 6, vr: (Math.random() - 0.5) * 12, c: RP_COLORS[i % RP_COLORS.length], s: 5 + Math.random() * 6, born: performance.now() });
  }
}
function rpFirework() {
  const x = 0.15 + Math.random() * 0.7, y = 0.12 + Math.random() * 0.35, c = RP_COLORS[Math.floor(Math.random() * RP_COLORS.length)];
  for (let i = 0; i < 70; i++) {
    const a = (i / 70) * Math.PI * 2, sp = 0.15 + Math.random() * 0.22;
    RP.fx.push({ kind: "f", x, y, vx: Math.cos(a) * sp, vy: Math.sin(a) * sp, c, born: performance.now() });
  }
}
function rpFxDraw(now) {
  const cv = $("rp-fx");
  if (!cv || cv.hidden || !RP_SNOW.w) return;
  const ctx = cv.getContext("2d");
  const { w, h, dpr } = RP_SNOW;
  // (Nothing on it and nothing coming: left as it is, already clear.)
  if (!RP.fx.length && RP.fxKind !== "fireworks" && RP.fxClear) return;
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, w, h);
  RP.fxClear = !RP.fx.length;
  if (rpReduce.matches) return;
  if (RP.fxKind === "fireworks" && !RP.paused && now > (RP.fxNext || 0)) {
    rpFirework();
    RP.fxNext = now + 650 + Math.random() * 700;
  }
  const dt = 1 / 60;
  RP.fx = RP.fx.filter((p) => now - p.born < (p.kind === "f" ? 1600 : 4200));
  for (const p of RP.fx) {
    const age = (now - p.born) / 1000;
    if (p.kind === "c") {
      p.vy += 0.9 * dt;
      p.vx *= 0.99;
      p.x += p.vx * dt * 0.6;
      p.y += p.vy * dt * 0.6;
      p.rot += p.vr * dt;
      ctx.save();
      ctx.translate(p.x * w, p.y * h);
      ctx.rotate(p.rot);
      ctx.globalAlpha = Math.max(0, 1 - age / 4.2);
      ctx.fillStyle = p.c;
      ctx.fillRect(-p.s / 2, -p.s / 4, p.s, p.s / 2);
      ctx.restore();
    } else {
      p.vy += 0.18 * dt;
      p.vx *= 0.985;
      p.vy *= 0.985;
      p.x += p.vx * dt;
      p.y += p.vy * dt;
      ctx.globalAlpha = Math.max(0, 1 - age / 1.6);
      ctx.fillStyle = p.c;
      ctx.beginPath();
      ctx.arc(p.x * w, p.y * h, 2.2, 0, Math.PI * 2);
      ctx.fill();
    }
  }
  ctx.globalAlpha = 1;
}

// ---- controls: a click anywhere goes on, hold to pause, the Back button goes back; arrows and space ----
function replayBind() {
  const stage = $("rp-stage");
  if (!stage) return;
  $("rp-next").addEventListener("pointerdown", (e) => {
    if (e.button) return;
    let held = false;
    const holdTimer = setTimeout(() => { held = true; rpPause(true); }, 260);
    const up = (ev) => {
      clearTimeout(holdTimer);
      window.removeEventListener("pointerup", up);
      window.removeEventListener("pointercancel", up);
      if (held) rpPause(false);
      else if (ev.type === "pointerup") rpGo(RP.i + 1);
    };
    window.addEventListener("pointerup", up);
    window.addEventListener("pointercancel", up);
  });
  $("rp-next").addEventListener("click", (e) => { if (!e.detail) rpGo(RP.i + 1); });   // (Enter on it)
  $("rp-prev").addEventListener("click", () => rpGo(RP.i - 1));
  $("rp-pause").addEventListener("click", () => rpPause(!RP.paused));
  $("rp-restart").addEventListener("click", () => rpGo(0));
  stage.addEventListener("keydown", (e) => {
    if (e.key === "ArrowRight") { rpGo(RP.i + 1); e.preventDefault(); }
    if (e.key === "ArrowLeft") { rpGo(RP.i - 1); e.preventDefault(); }
    if (e.key === " ") { rpPause(!RP.paused); e.preventDefault(); }
  });
  // (The stage's size: the window's, less any banner showing above it; either can change while it's open.)
  const resized = () => { if ($("view-replay").classList.contains("on")) rpResize(); };
  if (window.ResizeObserver) new ResizeObserver(resized).observe(stage);
  else window.addEventListener("resize", resized);
  stage.addEventListener("pointermove", (e) => {
    const r = stage.getBoundingClientRect();
    const zoom = r.width / Math.max(1, stage.clientWidth);
    RP_SNOW.mx = (e.clientX - r.left) / zoom;
    RP_SNOW.my = (e.clientY - r.top) / zoom;
  });
  stage.addEventListener("pointerleave", () => { RP_SNOW.mx = RP_SNOW.my = null; });
}
