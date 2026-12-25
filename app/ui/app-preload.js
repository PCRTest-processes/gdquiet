// GD Quiet page script: everything made ready when GD Quiet opens (app-start.js waits for it before
// the window says it's ready). Each tab's data fetched and drawn, the Levels list, the difficulty
// faces, the 3D heart, the Replay's slides and each add-on's page: then the first time a tab is
// opened it's already there, instead of fetching and building then. A slow part never holds the
// window back for long: after PRELOAD_MAX_MS it shows anyway, and the rest carries on behind it.

const PRELOAD_MAX_MS = 8000;

async function preloadAll(addonsReady) {
  const a = api();
  if (!a) return;
  const jobs = [];
  const job = (fn) => jobs.push((async () => {
    try {
      await fn();
    } catch (_) { /* (that tab fetches it again when it's opened) */ }
  })());
  const faces = loadDifficultyIcons().catch(() => {});   // (asks again by itself until all the faces are in)
  jobs.push(faces);
  if (a.get_heart) job(async () => renderHeart(await a.get_heart(heartLevel)));
  if (a.get_tracker) job(async () => renderTracker(await a.get_tracker()));
  if (a.get_rules) job(async () => renderRules(await a.get_rules()));
  if (a.get_performance) job(async () => renderPerformance(await a.get_performance()));
  job(() => startposLoad());
  job(() => practiceLoad());
  job(() => goalsLoad());
  job(() => adLoad());
  job(() => replayPreload());
  job(async () => {
    await addonsReady;
    await addonsPreload();
  });
  // Built now, not the first time they're shown: the heart's point cloud, the Levels list.
  job(() => {
    if (typeof HR3D === "object" && !HR3D.pts) hr3dBuild();
  });
  job(async () => {
    await faces;   // (the list shows them: drawn once, with them)
    if (!latestState) return;
    levelsPreloading = true;
    try {
      renderLevels(latestState.levels || []);
    } finally {
      levelsPreloading = false;
    }
  });
  await Promise.race([Promise.allSettled(jobs), new Promise((done) => setTimeout(done, PRELOAD_MAX_MS))]);
}
