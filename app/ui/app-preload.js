// GD Quiet page script: everything made ready when GD Quiet opens, while a small loading window shows
// how far it's got (web_ui.preload_progress, ui/splash.html). app-start.js waits for it before the
// window says it's ready, and GD Quiet's window then opens with nothing left to load.
//   1. GD Quiet's own tabs first: each tab's data fetched and drawn, the Levels list, the difficulty
//      faces, the 3D heart, GD Replay's slides (at most PRELOAD_MAX_MS).
//   2. Then the add-ons, one after another: each one's page (at most PRELOAD_ADDONS_MAX_MS in all).
// A slow part never holds the window back for long: past its time it shows anyway, and the rest
// carries on behind it.

const PRELOAD_MAX_MS = 8000;
const PRELOAD_ADDONS_MAX_MS = 5000;

const preloadWait = (ms) => new Promise((done) => setTimeout(done, ms));

async function preloadAll(addonsReady) {
  const a = api();
  if (!a) return;
  const say = (done, total, label, title) => {
    try {
      if (a.preload_progress) a.preload_progress(done, total, label || "", title || "");
    } catch (_) { /* (the loading window is only for show) */ }
  };
  const addonCount = () => document.querySelectorAll("nav button[data-addon]").length;

  // ---- 1. GD Quiet's own tabs ----
  const faces = loadDifficultyIcons().catch(() => {});   // (asks again by itself until all the faces are in)
  const steps = [
    [t("Difficulty faces"), () => faces],
    [t("Heart rate"), async () => a.get_heart && renderHeart(await a.get_heart(heartLevel))],
    [t("Tracker"), async () => a.get_tracker && renderTracker(await a.get_tracker())],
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
  const title = t("Getting GD Quiet ready");
  const pending = new Set(steps.map(([label]) => label));
  let done = 0;
  say(0, steps.length + addonCount(), steps[0][0], title);
  const jobs = steps.map(([label, fn]) => (async () => {
    try {
      await fn();
    } catch (_) { /* (that tab fetches it again when it's opened) */ }
    pending.delete(label);
    done += 1;
    say(done, steps.length + addonCount(), pending.size ? [...pending][0] : label, title);
  })());
  await Promise.race([Promise.allSettled(jobs), preloadWait(PRELOAD_MAX_MS)]);
  done = steps.length;

  // ---- 2. Then the add-ons, one after another ----
  await Promise.race([addonsReady, preloadWait(2000)]);
  const addons = addonsList();
  if (!addons.length) {
    say(1, 1, t("Ready"), title);
    return;
  }
  const addonsTitle = t("Getting your add-ons ready");
  const until = Date.now() + PRELOAD_ADDONS_MAX_MS;
  for (let i = 0; i < addons.length; i++) {
    const left = until - Date.now();
    if (left <= 0) break;
    say(done + i, steps.length + addons.length, addons[i].name, addonsTitle);
    await Promise.race([addonPreloadOne(addons[i]), preloadWait(Math.min(left, 2500))]);
  }
  say(1, 1, t("Ready"), addonsTitle);
}
