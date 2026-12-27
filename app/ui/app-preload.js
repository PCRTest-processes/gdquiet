// GD Quiet page script: everything made ready when GD Quiet opens, while the launcher's window shows
// how far it's got (web_ui.preload_progress, opening.py). app-start.js waits for it before the
// window says it's ready, and GD Quiet's window then opens with nothing left to load.
//   1. GD Quiet's own tabs first: each tab's data fetched and drawn, the Levels list, the difficulty
//      faces, the 3D heart, GD Replay's slides (at most PRELOAD_MAX_MS).
//   2. Then the add-ons, one after another: each one's page (at most PRELOAD_ADDONS_MAX_MS in all).
//   3. Then the page drawn for real, while its window is still hidden (paintUnseen).
// A slow part never holds the window back for long: past its time it shows anyway, and the rest
// carries on behind it.
// Settings > Preloading (and the console's "preload") picks how much of it is done: all of it, only
// GD Quiet's own tabs, or nothing (every tab gets itself ready the first time it's opened, whatever
// this did). And "full": after 1, every tab, sub-tab and add-on is really opened once, one after
// another, until everything on it is there: what the steps above leave out (the heart's history, the
// OBS preview, the 3D headphones, what a tab asks online...) and its first drawing.

const PRELOAD_MAX_MS = 8000;
const PRELOAD_ADDONS_MAX_MS = 5000;
const PAINT_MAX_MS = 1500;
let PRELOAD_EVERY_MAX_MS = 20000;   // "full": every tab together (the page tests give it longer)
let PRELOAD_TAB_MAX_MS = 2500;      // and one of them

const preloadWait = (ms) => new Promise((done) => setTimeout(done, ms));

// Signed in: your role (the Staff tab, the tags by your name) and your picture. (GD Quiet's own wait
// for the role is short, so being offline doesn't hold anything back.)
async function preloadAccount(a) {
  if (!a.preload_account) return;
  if (await a.preload_account()) applyState(await a.get_state(false, true, (latestState && latestState.levels_sig) || ""));
  const picture = $("side-acct-img");
  if (picture.src && !picture.hidden) await Promise.race([picture.decode().catch(() => {}), preloadWait(1500)]);
}

// The page drawn once, with its fonts and pictures, before its window shows: the window then opens
// complete. (web_ui.draw_unseen: the page thinks it's on screen from here on.)
async function paintUnseen() {
  const a = api();
  if (!a || !a.draw_unseen) return;
  let late = false;
  const drawn = (async () => {
    if (!(await a.draw_unseen())) return;
    while (document.hidden && !late) await preloadWait(10);
    await document.fonts.ready;
    const pictures = [...document.images].filter((i) => i.src && i.getClientRects().length);
    await Promise.all(pictures.map((i) => i.decode().catch(() => {})));
    for (let i = 0; i < 3 && !late; i++) await new Promise((next) => requestAnimationFrame(next));
  })();
  await Promise.race([drawn, preloadWait(PAINT_MAX_MS)]);
  late = true;
}

// ---- "full": every tab, opened once ----

// What the page is waiting for: its calls to the app, and scripts it adds (the 3D headphones').
function preloadWatch() {
  const real = api(), waiting = { n: 0 };
  const count = (answer) => {
    waiting.n += 1;
    Promise.resolve(answer).catch(() => {}).then(() => { waiting.n -= 1; });
    return answer;
  };
  apiWatched = new Proxy({}, {
    get: (_none, name) => (typeof real[name] === "function" ? (...args) => count(real[name](...args)) : real[name]),
  });
  const scripts = new MutationObserver((changes) => changes.forEach((c) => c.addedNodes.forEach((el) => {
    if (el.tagName === "SCRIPT" && el.src) count(new Promise((done) => ["load", "error"].forEach((e) => el.addEventListener(e, done))));
  })));
  scripts.observe(document.documentElement, { childList: true, subtree: true });
  waiting.stop = () => { apiWatched = null; scripts.disconnect(); };
  return waiting;
}

// One tab, opened the way a click does, until it's waiting for nothing more, its pictures are in and
// it's been drawn. (GD Replay is only put up: opening it starts it, and counts as having watched it.)
async function preloadOpen(page, waiting, until) {
  const view = $("view-" + page);
  if (!view) return;
  const frames = [...view.querySelectorAll("iframe")].map((f) => [f, f.src, new Promise((done) => f.addEventListener("load", done, { once: true }))]);
  if (page === "replay") document.querySelectorAll(".view").forEach((v) => v.classList.toggle("on", v === view));
  else showPage(page);
  const end = Math.min(until, Date.now() + PRELOAD_TAB_MAX_MS), late = () => Date.now() >= end;
  if (page === "capture") applyState(await api().get_state(true, true, (latestState && latestState.levels_sig) || ""));   // (with the picture)
  for (let still = 0; still < 3 && !late(); still = waiting.n ? 0 : still + 1) await preloadWait(10);
  const pictures = [...view.querySelectorAll("img")].filter((i) => i.src && i.getClientRects().length).map((i) => i.decode().catch(() => {}));
  const pages = frames.filter(([f, src]) => f.src !== src).map(([, , loaded]) => loaded);   // (the OBS preview)
  await Promise.race([Promise.all([...pictures, ...pages]), preloadWait(Math.max(0, end - Date.now()))]);
  for (let i = 0; i < 2; i++) await Promise.race([new Promise((next) => requestAnimationFrame(next)), preloadWait(100)]);
}

// GD Quiet's own tabs there are now, as in the sidebar (not one that's off or hidden).
function preloadOwnTabs() {
  return [...document.querySelectorAll("nav button[data-page]:not([data-addon])")].filter((b) => navAvailable(b.dataset.page))
    .map((b) => ({ page: b.dataset.page, name: b.querySelector("span").textContent.trim() }));
}

async function preloadEvery(addonsReady, say, before) {
  const back = navCurrent() || "overview", until = Date.now() + PRELOAD_EVERY_MAX_MS;
  const waiting = preloadWatch();
  const open = async (tab) => {
    if (Date.now() >= until) return;
    try {
      await preloadOpen(tab.page, waiting, until);
    } catch (_) { /* (it gets itself ready when it's opened) */ }
  };
  try {
    const tabs = preloadOwnTabs();
    for (let i = 0; i < tabs.length; i++) {
      say("tabs", before + i, before + tabs.length, tabs[i].name);
      await open(tabs[i]);
    }
    await Promise.race([addonsReady, preloadWait(2000)]);
    const addons = addonsList().filter((a) => navAvailable(a.page));
    for (let i = 0; i < addons.length; i++) {
      say("addons", i, addons.length, addons[i].name);
      await open(addons[i]);
    }
    if (addons.length) say("addons", addons.length, addons.length, addons[addons.length - 1].name);
  } finally {
    // Back to the first tab, with nothing of the others left on (the console takes the keys, say).
    await preloadOpen(back, waiting, Date.now() + PRELOAD_TAB_MAX_MS).catch(() => {});
    waiting.stop();
    if (document.activeElement && document.activeElement !== document.body) document.activeElement.blur();
  }
}

// Settings > Preloading: which of the four is picked ("all" is how GD Quiet comes).
function preloadRender(cfg) {
  const picks = [...$("preload-modes").querySelectorAll("input")];
  const now = picks.find((p) => p.value === cfg.preload) || picks.find((p) => p.value === "all");
  if (!now.checked) now.checked = true;
}

function preloadBind() {
  $("preload-modes").addEventListener("change", async (e) => {
    await mutate((a) => a.set_setting("preload", e.target.value));
    flashSaved();
  });
}

async function preloadAll(addonsReady) {
  const a = api();
  if (!a) return;
  const say = (step, done, total, label) => {
    try {
      if (a.preload_progress) a.preload_progress(step, done, total, label || "");
    } catch (_) { /* (the loading window is only for show) */ }
  };

  const much = ((latestState && latestState.cfg) || {}).preload;
  const faces = loadDifficultyIcons().catch(() => {});   // (asks again by itself until all the faces are in)
  if (much === "off") return;

  // ---- 1. GD Quiet's own tabs ----
  const steps = [
    [t("Difficulty faces"), () => faces],
    [t("Your account"), () => preloadAccount(a)],
    [t("Overview"), () => ptLoad()],
    [t("Heart rate"), async () => a.get_heart && renderHeart(await a.get_heart(heartLevel))],
    [t("Rules"), async () => a.get_rules && renderRules(await a.get_rules())],
    [t("Processing"), async () => a.get_performance && renderPerformance(await a.get_performance())],
    [t("Start positions"), () => startposLoad()],
    [t("Practice"), () => practiceLoad()],
    [t("Goals"), () => goalsLoad()],
    [t("Add-ons"), () => adLoad()],
    [t("GD Replay"), () => replayPreload()],
    [t("3D heart"), () => { if (typeof HR3D === "object" && !HR3D.pts) hr3dBuild(); }],
    [t("Your levels"), async () => {
      await faces;   // (the list shows them: drawn once, with them)
      if (!latestState) return;
      levelsPreloading = true;
      try {
        renderLevels(latestState.levels || []);
      } finally {
        levelsPreloading = false;
      }
    }],
  ];
  // (Only behind its window that isn't up yet: draw_unseen says no once it is, and nobody wants to
  // see every tab go by.)
  const full = much === "full" && Boolean(a.draw_unseen && await a.draw_unseen());
  // These steps are done in a moment: with "full" they count for as much as three tabs, so the bar
  // goes on evenly through the ones that are really opened.
  const first = full ? 3 : steps.length;
  const all = first + (full ? preloadOwnTabs().length : 0);
  const pending = new Set(steps.map(([label]) => label));
  let done = 0;
  let moved = false;
  say("tabs", 0, all, steps[0][0]);
  const jobs = steps.map(([label, fn]) => (async () => {
    try {
      await fn();
    } catch (_) { /* (that tab fetches it again when it's opened) */ }
    pending.delete(label);
    done += 1;
    if (!moved) say("tabs", Math.floor((done * first) / steps.length), all, pending.size ? [...pending][0] : label);
  })());
  await Promise.race([Promise.allSettled(jobs), preloadWait(PRELOAD_MAX_MS)]);
  moved = true;   // (a slow tab that finishes later doesn't take the window back to the tabs)

  if (much === "tabs") return;
  if (full) {
    await preloadEvery(addonsReady, say, first);
    return;
  }

  // ---- 2. Then the add-ons, one after another ----
  await Promise.race([addonsReady, preloadWait(2000)]);
  const addons = addonsList();
  const until = Date.now() + PRELOAD_ADDONS_MAX_MS;
  for (let i = 0; i < addons.length; i++) {
    const left = until - Date.now();
    if (left <= 0) break;
    say("addons", i, addons.length, addons[i].name);
    await Promise.race([addonPreloadOne(addons[i]), preloadWait(Math.min(left, 2500))]);
  }
  if (addons.length) say("addons", addons.length, addons.length, addons[addons.length - 1].name);
}
