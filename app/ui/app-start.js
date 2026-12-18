// GD Quiet page script: Starts the page once pywebview is ready (loaded last).

// The last language used, right away (before the app answers).
i18nStart();

window.addEventListener("pywebviewready", async () => {
  // Folded and hidden categories and the rest, as you left them (before anything is drawn).
  await prefsLoad();
  bindEvents();
  languageBind();
  uiTabsBind();
  heartBind();
  trackerBind();
  rulesBind();
  bugBind();
  backupBind();
  startposBind();
  lookBind();
  headphonesBind();
  practiceBind();
  goalsBind();
  devBind();
  betasBind();
  navBind();
  balanceBind();
  dappBind();
  sideBind();
  try {
    if (api()) {
      applyState(await api().get_state(wantPreview(), true));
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
