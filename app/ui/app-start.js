// GD Quiet page script: Starts the page once pywebview is ready (loaded last).

// The last language used, right away (before the app answers).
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
  trackerBind();
  replayBind();
  rulesBind();
  bugBind();
  backupBind();
  startposBind();
  lookBind();
  practiceBind();
  goalsBind();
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
  snapshotsBind();
  addonsLoad();   // (a beta add-on's tab, when there is one)
  try {
    if (api()) {
      const first = await api().get_state(wantPreview(), true);
      // The language picked is on this PC once downloaded: load it before the first draw.
      await languagePreload(first);
      applyState(first);
    }
  } catch (_) {}
  // Shown and filled in: the window takes its real title, which is what the
  // launcher waits for before its progress bar finishes.
  try {
    if (api() && api().ui_ready) api().ui_ready();
  } catch (_) {}
  pollLoop();
  liveLoop();
  loadDifficultyIcons();
});
