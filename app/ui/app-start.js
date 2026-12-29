// GD Quiet page script: Starts the page once pywebview is ready (loaded last).

// A text that's already there isn't set again (app-i18n.js). And the last language used, right away (before the app answers).
i18nSkipSame();
i18nStart();
// (And every switch says to a screen reader whether it's on.)
switchesWatch();

window.addEventListener("pywebviewready", async () => {
  // Folded and hidden categories and the rest, as you left them (before anything is drawn).
  await prefsLoad();
  bindEvents();
  languageBind();
  uiTabsBind();
  heartBind();
  replayBind();
  rulesBind();
  bugBind();
  backupBind();
  backgroundBind();
  watcherBind();
  messagesBind();
  boostBind();
  preloadBind();
  termsBind();
  startposBind();
  lookBind();
  practiceBind();
  goalsBind();
  friendsBind();
  inboxBind();
  devBind();
  adBind();
  navBind();
  balanceBind();
  dappBind();
  communityBind();
  staffBind();
  sideBind();
  guideBind();
  featuresBind();
  setupsBind();
  ownerBind();
  consoleBind();
  snapshotsBind();
  const addonsReady = addonsLoad();   // (the add-ons' tabs)
  try {
    if (api()) {
      const first = await api().get_state(wantPreview(), true);
      // The language picked is on this PC once downloaded: load it before the first draw.
      await languagePreload(first);
      applyState(first);
    }
  } catch (_) {}
  // Every tab's data fetched and drawn (and the faces, the 3D heart, the Replay's slides) before the
  // window says it's ready, so nothing waits the first time it's opened. The launcher's bar waits
  // for that: a little longer to open, at most 8 seconds. (How much of it: Settings > Preloading.)
  try {
    await preloadAll(addonsReady);
  } catch (err) {
    console.error("Preload:", err);   // (never in the way of starting: the tabs fetch their own when opened)
  }
  clearTimeout(ptTimer);
  ptTimer = setTimeout(ptLoop, ptData ? PT_EVERY_MS : 0);   // (the Overview's play time, kept fresh from here)
  try {
    await paintUnseen();
  } catch (_) { /* (it's drawn as the window shows, then) */ }
  // Shown and filled in: the window takes its real title, which is what the
  // launcher waits for before its progress bar finishes.
  try {
    if (api() && api().ui_ready) api().ui_ready();
  } catch (_) {}
  awayReady = true;   // (what GD Quiet Watcher noted can come up from here)
  pollLoop();
  liveLoop();
});
