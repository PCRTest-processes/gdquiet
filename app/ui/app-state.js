// GD Quiet page script: Applying GD Quiet's state to the page, and recording hotkeys.

function applyState(state) {
  if (!state) return;
  if (state.levels_same && !state.levels) {
    // The levels weren't sent again (the same as last time): keep the ones the page has.
    // If another refresh came in between, they may be one refresh old: the next one sends them.
    const prev = latestState || {};
    state.levels = prev.levels || [];
    if (prev.levels_sig !== state.levels_sig) state.levels_sig = "";
  }
  latestState = state;
  const cfg = state.cfg || {};
  // Settings > Start with Windows: Windows not taking it (or skipping it in its own startup list).
  const autoNote = $("autostart-note");
  if (autoNote) {
    autoNote.hidden = !state.autostart_note;
    if (autoNote.textContent !== (state.autostart_note || "")) autoNote.textContent = state.autostart_note || "";
  }
  const status = state.status || {};
  const reading = state.reading || {};
  const test = state.test || {};
  const obs = state.obs || {};
  const audioMode = cfg.audio_mode === "duck" ? "duck" : "mute";
  const threshold = shortPct(cfg.mute_at_percent ?? 50);
  const nApps = (cfg.selected_apps || []).length;

  // Sidebar
  $("app-version").textContent = "v" + (state.app_version || "");
  $("nav-apps-label").textContent = audioMode === "duck" ? "Apps to duck" : "Apps to mute";
  $("nav-apps-badge").textContent = String(nApps);

  const wHead = $("watcher-head");
  const wantHeadCls = "watcher-head " + (status.code || "watching");
  if (wHead.className !== wantHeadCls) wHead.className = wantHeadCls;
  const rawHead = status.code === "closed" ? "Game closed" : status.headline || "Watching";
  $("watcher-state-txt").textContent = rawHead.charAt(0).toUpperCase() + rawHead.slice(1).toLowerCase();
  if (Date.now() - liveAt > 600) renderLivePct(status.code === "closed" ? null : reading.percent);
  $("watcher-sub").textContent = status.sub || "Waiting for a run";

  const ownLevel = state.level_label || {};
  $("watcher-thresh").textContent = ownLevel.own_pct_only && typeof ownLevel.level_pct !== "number"
    ? "No % for this level"
    : `${audioMode === "duck" ? "Ducks at" : "Mutes past"} ${shortPct(ownLevel.own_pct_only ? ownLevel.level_pct : threshold)}%`;

  renderOvLevel(state);
  replayState(state);
  inboxState(state);
  bgdAway(state);
  awayMaybe(state);
  boostRender(state);
  preloadRender(cfg);
  termsNote(state);
  // Backup's status row: which kinds of backup are on.
  const snapTile = $("bk-tile-snap"), cloudTile = $("bk-tile-cloud");
  if (snapTile) snapTile.classList.toggle("on", Boolean(cfg.auto_snapshots));
  if (cloudTile) cloudTile.classList.toggle("on", Boolean(cfg.cloud_settings_backup) && Boolean((state.account || {}).user));
  ovDial(state, status, audioMode, nApps);

  $("sidebar-watch-txt").textContent = cfg.watch_enabled ? "Pause watching" : "Resume watching";
  const whk = cfg.watch_toggle_hotkey;
  const hkKbd = $("sidebar-hk-kbd");
  if (whk && whk.label) {
    hkKbd.textContent = whk.label;
    hkKbd.style.display = "inline-block";
  } else {
    hkKbd.style.display = "none";
  }
  $("sidebar-restore-btn").textContent =
    audioMode === "duck" ? "Restore audio & undeafen" : "Unmute & undeafen all";

  const isBusy = Boolean(state.updating || state.checking_updates);
  const updBtn = $("sidebar-update-btn");
  const setUpdBtn = $("settings-check-updates-btn");
  const bannerInstallBtn = $("update-banner-install");
  updBtn.disabled = isBusy;
  if (setUpdBtn) setUpdBtn.disabled = isBusy;
  if (bannerInstallBtn) {
    bannerInstallBtn.disabled = Boolean(state.updating);
    bannerInstallBtn.textContent = state.updating ? state.update_btn_text || "Updating..." : "Update now";
  }

  // An update that's waiting: the arrow next to it looks whether a newer one came out since.
  for (const id of ["sidebar-update-again", "settings-update-again"]) {
    const again = $(id);
    again.hidden = !(state.pending_update && state.pending_update.latest_version) || Boolean(state.updating);
    again.disabled = isBusy;
    again.classList.toggle("busy", Boolean(state.checking_updates));
  }

  const downBanner = $("downgrade-banner");
  const downBannerBtn = $("downgrade-banner-btn");
  const setDownBtn = $("settings-downgrade-btn");
  const betaNote = $("settings-beta-note");
  if (state.go_back) {   // (this version has a major bug, and the developer lets players go back: app_updates.py)
    const back = state.go_back, name = `Go back to v${back.version}`;
    setDownBtn.style.display = "inline-flex";
    setDownBtn.disabled = isBusy;
    setDownBtn.textContent = name;
    betaNote.style.display = "none";
    $("downgrade-banner-txt").textContent = back.why
      ? `There's a problem in v${state.app_version}: ${back.why} Until it's fixed, you can go back to v${back.version}. Your levels and settings stay.`
      : `There's a problem in v${state.app_version}. Until it's fixed, you can go back to v${back.version}. Your levels and settings stay.`;
    downBannerBtn.disabled = isBusy;
    downBannerBtn.textContent = state.updating ? state.update_btn_text || name : name;
    downBanner.classList.toggle("show", back.show);
  } else if (state.is_beta_build) {
    const stableVer = state.latest_stable && state.latest_stable.version;
    if (setDownBtn) {
      setDownBtn.style.display = "inline-flex";
      setDownBtn.disabled = isBusy;
      setDownBtn.textContent = stableVer ? `Downgrade to v${stableVer}` : "Downgrade to latest stable";
    }
    if (betaNote) {
      betaNote.style.display = "block";
      betaNote.textContent = stableVer
        ? `Running beta v${state.app_version}. You can downgrade to stable v${stableVer} anytime.`
        : `Running beta v${state.app_version}. You can downgrade to the latest stable release anytime.`;
    }
    if (downBanner && downBannerBtn) {
      if (state.show_downgrade_banner && state.latest_stable) {
        $("downgrade-banner-txt").textContent = `You opted out of beta updates (currently on v${state.app_version}). Downgrade to latest stable v${state.latest_stable.version}?`;
        downBannerBtn.disabled = Boolean(state.updating);
        downBannerBtn.textContent = state.updating ? state.update_btn_text || "Downgrading..." : `Downgrade to v${state.latest_stable.version}`;
        downBanner.classList.add("show");
      } else {
        downBanner.classList.remove("show");
      }
    }
  } else {
    if (setDownBtn) setDownBtn.style.display = "none";
    if (betaNote) betaNote.style.display = "none";
    if (downBanner) downBanner.classList.remove("show");
  }

  if (state.updating || state.checking_updates) {
    $("sidebar-update-txt").textContent = state.update_btn_text || (state.updating ? "Updating..." : "Checking...");
    updBtn.classList.remove("has-update");
    if (setUpdBtn) setUpdBtn.textContent = state.update_btn_text || "Checking...";
  } else if (state.pending_update && state.pending_update.latest_version) {
    $("sidebar-update-txt").textContent = `Install v${state.pending_update.latest_version}`;   // (short: the arrow is next to it)
    updBtn.classList.add("has-update");
    if (setUpdBtn) {
      setUpdBtn.textContent = `Install v${state.pending_update.latest_version} update`;
    }
  } else {
    $("sidebar-update-txt").textContent = state.update_btn_text || "Check for updates";
    updBtn.classList.remove("has-update");
    if (setUpdBtn) {
      setUpdBtn.textContent = "Check for updates now";
    }
  }
  $("footer-msg").textContent = state.footer_message || "";

  // The account card: in the GD Quiet Discord, or a button to join it.
  const inDiscord = state.discord_member === true;
  $("acct-dc-in").hidden = !inDiscord;
  $("acct-dc-join").hidden = inDiscord;

  // Staff banner: the Staff role in the GD Quiet Discord (until "Got it", for that account).
  $("staff-banner").classList.toggle("show", Boolean(state.staff_banner));
  // The booster perks given without boosting (until "Got it", for that account).
  $("gift-banner").classList.toggle("show", Boolean(state.gift_banner));
  // The Tracker is an add-on now (to who had it connected, until "Got it" or the add-on's in use).
  $("tracker-banner").classList.toggle("show", cfg.tracker_note === true);

  // Update banner
  const uBanner = $("update-banner");
  if (state.show_update_banner && state.pending_update) {
    $("update-banner-txt").textContent = `New version v${state.pending_update.latest_version} is available (current: v${state.app_version}).`;
    const notesEl = $("update-banner-notes");
    if (notesEl) {
      let notes = (state.pending_update.release_notes || "").trim();
      // Strip the generic install instructions section so only real patch notes show
      const installIdx = notes.indexOf("### Install GD Quiet");
      if (installIdx > 0) {
        notes = notes.substring(0, installIdx).replace(/\n---\s*$/, "").trim();
      } else if (installIdx === 0) {
        notes = "";  // entire body is install instructions, no patch notes
      }
      if (notes) {
        // Only re-render when the notes change, so polling doesn't reset the scroll position.
        if (notesEl.dataset.raw !== notes) {
          notesEl.dataset.raw = notes;
          notesEl.innerHTML = renderNotesMarkdown(notes);
        }
        notesEl.style.display = "block";
      } else {
        notesEl.dataset.raw = "";
        notesEl.innerHTML = "";
        notesEl.style.display = "none";
      }
    }
    uBanner.classList.add("show");
  } else {
    uBanner.classList.remove("show");
  }

  renderUndo(state.undo);
  renderLanguage(state);
  renderFeatures(state);
  addonsRender(state);
  renderGuide(state);
  renderSetups(state);
  renderOwnerNav(state);
  renderConsole();
  renderWatcher(state);
  renderMessages(state);
  renderSounds(state);
  renderSnapshots(state);
  renderPresence(state);
  renderRemote(state);
  renderDemonLists(state);
  renderPlatformer(state);
  renderLook(cfg);
  // Do not disturb while muted: said when this Windows doesn't allow it (only known once tried).
  $("dnd-status").hidden = !(cfg.dnd_while_muted && state.dnd_available === false);
  renderKnownProblems(state.known_problems);
  renderBackup(state.backup);
  renderAccount(state.account);
  renderLevelLabel(state);
  renderDev(state);
  renderSidebarTabs(cfg);
  navRender();

  // Overview
  $("ov-threshold-title").textContent = audioMode === "duck" ? "Duck threshold" : "Mute threshold";
  // With each level's own % (Levels tab), the slider is the % of the level being played.
  const lvl = state.level_label || {};
  const levelOnly = Boolean(lvl.own_pct_only);
  const levelName = levelOnly ? lvl.active_level || "" : "";
  const levelPct = levelOnly && typeof lvl.level_pct === "number" ? shortPct(lvl.level_pct) : null;
  const shownPct = levelOnly ? levelPct ?? threshold : threshold;
  $("ov-threshold-desc").textContent = !levelOnly
    ? audioMode === "duck"
      ? "Lower selected app volume when your progress passes the threshold."
      : "Mute selected apps when your progress passes the threshold."
    : !levelName
    ? "Play a level to set its %. With levels on, each level has its own %."
    : levelPct === null
    ? `Not muting on ${levelName} yet: set its % here.`
    : `The % for ${levelName}. Changing it changes this level's %.`;
  $("ov-threshold").disabled = levelOnly && !levelName;
  $("ov-pct-input").disabled = levelOnly && !levelName;
  $("ov-apply-btn").disabled = levelOnly && !levelName;
  if (document.activeElement !== $("ov-pct-input") && !activeSlider) {
    $("ov-pct-input").value = levelOnly && !levelName ? "" : String(shownPct);
  }
  setSliderFill($("ov-threshold"), shownPct);
  $("ov-unmute100-tog").classList.toggle("on", Boolean(cfg.unmute_at_100));

  if (recordingTarget !== "watch") {
    $("ov-hk-kbd").textContent = whk && whk.label ? whk.label : "Not set";
  }
  const hhk = cfg.mute_here_hotkey;
  if (recordingTarget !== "here") {
    $("ov-here-kbd").textContent = hhk && hhk.label ? hhk.label : "Not set";
  }
  $("ov-here-status").textContent = state.mute_here_hotkey_status || "Inactive";
  $("ov-here-status").classList.toggle("ok", /\bactive\b/i.test(state.mute_here_hotkey_status || ""));
  const hkStatusEl = $("ov-hk-status");
  hkStatusEl.textContent = state.watch_hotkey_status || "Inactive";
  hkStatusEl.classList.toggle("ok", /\bactive\b/i.test(state.watch_hotkey_status || ""));

  $("ov-setup-apps").textContent = `${nApps} selected`;
  const dhk = cfg.deafen_hotkey;
  const deafenSetup = $("ov-setup-deafen");
  deafenSetup.classList.remove("ok", "warn");
  // The Discord app (signed in) deafens with no hotkey.
  const dappReady = Boolean(state.discord_app && state.discord_app.mode === "app" && state.discord_app.signed_in);
  if (cfg.auto_deafen && dappReady) {
    deafenSetup.textContent = "Discord app · Ready";
    deafenSetup.classList.add("ok");
  } else if (cfg.auto_deafen && dhk && dhk.label) {
    deafenSetup.textContent = `${dhk.label} · Ready`;
    deafenSetup.classList.add("ok");
  } else if (cfg.auto_deafen) {
    deafenSetup.textContent = "Set hotkey";
    deafenSetup.classList.add("warn");
  } else {
    deafenSetup.textContent = "Off";
  }
  const gameEl = $("ov-setup-game");
  const gameOpen = status.game_open;
  const gameTxt = gameOpen === true ? "Running" : gameOpen === false ? "Closed" : "Checking...";
  if (gameEl.textContent !== gameTxt) gameEl.textContent = gameTxt;
  gameEl.className = gameOpen === true ? "ok" : gameOpen === false ? "off" : "";
  $("ov-setup-capture").textContent = `${state.capture_short || "Auto"} · ${cfg.target_process || "geometrydash.exe"}`;
  $("ov-level-profile").textContent = state.active_level_profile || "No level detected yet";
  $("ov-level-status").textContent = state.level_detection_status || "";

  // The reading test: its length is a setting (it always said 30 s), and it tests
  // game memory too when that's what GD Quiet reads.
  const testSecs = Math.round(Number(cfg.test_duration_s ?? 30));
  $("test-toggle-btn").textContent = test.active ? "Stop test" : `Start ${testSecs}s test`;
  $("test-title").textContent = `${testSecs}-second reading test`;
  $("test-progress-fill").style.width = `${Math.max(0, Math.min(100, (test.ratio || 0) * 100))}%`;
  $("test-status").textContent = test.status_text || "Ready to test";
  $("test-live").textContent =
    test.last_percent !== null && test.last_percent !== undefined ? `${test.last_percent.toFixed(2)}%` : "--%";
  $("test-peak").textContent =
    test.peak_percent !== null && test.peak_percent !== undefined ? `${test.peak_percent.toFixed(2)}%` : "--%";
  $("test-reads").textContent = String(test.valid_reads || 0);
  $("test-duration").textContent = `${Math.round(Number(cfg.test_duration_s ?? 30))} seconds`;
  renderTestChart(test, threshold);

  const milestones = test.milestones || [];
  const seenList = $("test-seen-list");
  const mSig = milestones.length ? `${milestones.length}:${milestones[milestones.length - 1]}` : "0";
  if (seenList.dataset.sig !== mSig) {
    seenList.dataset.sig = mSig;
    if (milestones.length) {
      $("test-seen-empty").style.display = "none";
      seenList.innerHTML = milestones.map((m) => `<li>${escapeHtml(m)}</li>`).join("");
      seenList.scrollTop = seenList.scrollHeight;
    } else {
      $("test-seen-empty").style.display = "block";
      seenList.innerHTML = "";
    }
  }

  const note = $("test-note");
  note.classList.remove("pass", "warn");
  if (test.verdict) {
    $("test-note-txt").textContent = test.verdict;
    if (test.completed) {
      note.classList.add(test.passed ? "pass" : "warn");
    }
  }

  // Apps
  renderApps(state);
  renderMixer(state);
  renderClips(state);
  renderOverlay(state);
  renderDeck(state);

  // Discord auto-deafen
  $("deafen-desc").textContent = `Automatically toggle Discord deafen past ${threshold}%, then undeafen on death, 100%, or exit.`;
  $("deafen-toggle").classList.toggle("on", Boolean(cfg.auto_deafen));
  if (recordingTarget !== "deafen") {
    $("deafen-hk-input").value = dhk && dhk.label ? dhk.label : "Not set";
    const hkWarn = (state.hotkey_warnings || {}).deafen || "";
    $("deafen-hk-warn").hidden = !hkWarn;
    $("deafen-hk-warn").textContent = hkWarn ? `${hkWarn} Record a new one.` : "";
  }

  // Discord deafen > Right now (GD Quiet only knows about the deafen it pressed for you).
  const dfn = Boolean(status.deafened_by_us);
  $("dfn-now").classList.toggle("on", dfn);
  $("dfn-now-head").textContent = dfn ? "Deafened" : "Not deafened";
  $("dfn-now-sub").textContent = dfn
    ? "GD Quiet deafened you. It undeafens you when the attempt ends."
    : cfg.auto_deafen ? "GD Quiet deafens you past your mute %." : "Auto-deafen is off.";

  renderDiscordApp(state.discord_app || {});
  renderCommunity(state);   // (roles, the weekly challenge, Ask for help: app-community.js)
  renderStaff(state);       // (the Staff tab, by role: app-staff.js)

  const dPill = $("deafen-status-pill");
  let dCls = "ready";
  let dTxt = "Disabled";
  if (status.deafened_by_us) {
    dCls = "ready bad";
    dTxt = "Deafened by GD Quiet";
  } else if (cfg.auto_deafen && dappReady) {
    dCls = "ready ok";
    dTxt = "Ready (Discord app)";
  } else if (cfg.auto_deafen && dhk && dhk.label) {
    dCls = "ready ok";
    dTxt = "Auto-undeafen ready";
  } else if (cfg.auto_deafen) {
    dCls = "ready warn";
    dTxt = "Set hotkey";
  }
  if (dPill.className !== dCls) dPill.className = dCls;
  $("deafen-status-txt").textContent = dTxt;

  const step3 = $("deafen-step3-badge");
  if (cfg.auto_deafen && dappReady) {
    step3.className = "step-badge ok";
    step3.textContent = "Not needed: Discord app";
  } else if (cfg.auto_deafen && dhk && dhk.label) {
    step3.className = "step-badge ok";
    step3.textContent = `Ready (${dhk.label})`;
  } else if (dhk && dhk.label) {
    step3.className = "step-badge warn";
    step3.textContent = "Enable toggle above";
  } else {
    step3.className = "step-badge warn";
    step3.textContent = "Needs hotkey";
  }

  // Screen capture
  const sel = $("cap-target-select");
  const rawProcs = state.open_processes || [];
  const procItems = [];
  const seenProcs = new Set();
  for (const item of rawProcs) {
    const val = typeof item === "string" ? item : item && item.value;
    const lbl = typeof item === "string" ? item : (item && item.label) || val;
    if (val && !seenProcs.has(val)) {
      seenProcs.add(val);
      procItems.push({ value: val, label: lbl });
    }
  }
  const wantTarget = cfg.target_process || "geometrydash.exe";
  if (wantTarget && !seenProcs.has(wantTarget)) {
    procItems.unshift({ value: wantTarget, label: wantTarget });
  }
  const procsKey = JSON.stringify(procItems);
  if (sel.dataset.procsKey !== procsKey) {
    sel.dataset.procsKey = procsKey;
    sel.innerHTML = procItems
      .map((p) => `<option value="${escapeHtml(p.value)}">${escapeHtml(p.label)}</option>`)
      .join("");
  }
  if (document.activeElement !== sel && sel.value !== wantTarget) {
    sel.value = wantTarget;
  }

  const wBanner = $("cap-watch-banner");
  const watchingOn = Boolean(cfg.watch_enabled);
  wBanner.classList.toggle("ok", watchingOn);
  $("cap-watch-banner-txt").textContent = watchingOn
    ? reading.status_text || "Watching screen..."
    : "Screen watcher paused · No screen data is being read.";

  applyRegionBoxPosition(cfg);

  const prevImg = $("cap-preview-img");
  const prevPh = $("cap-preview-placeholder");
  const regionBox = $("cap-region-box");
  if (reading.preview_data_url && watchingOn) {
    if (prevImg.dataset.lastSrc !== reading.preview_data_url) {
      prevImg.dataset.lastSrc = reading.preview_data_url;
      prevImg.src = reading.preview_data_url;
    }
    prevImg.classList.add("show");
    prevPh.classList.add("hide");
    regionBox.classList.add("hide");
  } else if (!watchingOn || !prevImg.dataset.lastSrc) {
    // Only show placeholder when watcher is off or no preview was ever received.
    // Keep the last preview visible between preview_interval updates to avoid flicker.
    prevImg.classList.remove("show");
    prevPh.classList.remove("hide");
    regionBox.classList.remove("hide");
    $("cap-ph-title").textContent = watchingOn ? "Waiting for capture" : "Capture is paused";
    $("cap-ph-sub").textContent = watchingOn
      ? "Open Geometry Dash to see live screen data."
      : "Resume watching to see live screen data.";
  }


  $("cap-status-txt").textContent = reading.status_text || (watchingOn ? "Waiting for Geometry Dash..." : "Screen watcher paused");
  $("cap-ocr-diag").textContent = reading.diagnostic || "Raw OCR: (waiting)";
  const pillCls = "pill " + (watchingOn ? "active" : "paused");
  if ($("cap-pill").className !== pillCls) $("cap-pill").className = pillCls;
  $("cap-pill-txt").textContent = watchingOn ? status.headline || "Watching" : "Paused";

  const activePreset =
    cfg.watch_mode === "custom_region" && cfg.custom_region && cfg.custom_region.preset
      ? cfg.custom_region.preset
      : cfg.watch_mode === "auto_window"
      ? "auto"
      : "";
  document.querySelectorAll("#cap-opts .opt").forEach((b) => {
    b.classList.toggle("on", b.dataset.preset === activePreset);
  });
  $("cap-region-desc").textContent = state.region_description || "Auto top 12%";

  // Settings
  document.querySelectorAll(".view input[data-num-key]").forEach((inp) => {
    if (document.activeElement === inp) return;
    const key = inp.dataset.numKey;
    const val = cfg[key];
    if (val !== undefined && val !== null && inp.value !== String(val)) {
      inp.value = String(val);
    }
  });
  document.querySelectorAll("button.toggle[data-bool-key]").forEach((tog) => {
    const key = tog.dataset.boolKey;
    tog.classList.toggle("on", Boolean(cfg[key]));
  });
  if (document.activeElement !== $("set-audio-mode") && $("set-audio-mode").value !== audioMode) {
    $("set-audio-mode").value = audioMode;
  }
  const fadeMode = cfg.fade_in_mode || "off";
  if (document.activeElement !== $("set-fade-mode") && $("set-fade-mode").value !== fadeMode) {
    $("set-fade-mode").value = fadeMode;
  }
  const rec = state.recording || { outputs: [], status: "" };
  const recSel = $("set-recording-output");
  if (document.activeElement !== recSel) {
    const wanted = cfg.recording_output_id || "";
    const sig = JSON.stringify(rec.outputs) + "|" + wanted;
    if (recSel.dataset.sig !== sig) {
      recSel.dataset.sig = sig;
      recSel.innerHTML =
        '<option value="">Choose...</option>' +
        rec.outputs
          .filter((o) => !o.default || o.id === wanted)
          .map((o) => `<option value="${escapeHtml(o.id)}">${escapeHtml(o.name)}</option>`)
          .join("");
      recSel.value = wanted;
    }
  }
  const mem = state.memory_reading || {};
  $("mem-warn").hidden = Boolean(mem.accepted);
  $("mem-accepted").hidden = !mem.accepted;
  $("mem-reads").classList.toggle("locked", !mem.accepted);
  document.querySelectorAll("#mem-reads button.toggle").forEach((tog) => { tog.disabled = !mem.accepted; });
  const verSel = $("mem-gd-version");
  const versions = mem.gd_versions || [];
  const verSig = versions.map((v) => v.id).join("|");
  if (verSel.dataset.sig !== verSig) {
    verSel.dataset.sig = verSig;
    verSel.innerHTML = versions
      .map((v) => `<option value="${escapeHtml(v.id)}">${escapeHtml(v.label)}</option>`)
      .join("");
  }
  if (document.activeElement !== verSel && mem.gd_version && verSel.value !== mem.gd_version) {
    verSel.value = mem.gd_version;
  }
  verSel.disabled = !mem.accepted;
  $("mem-detected").textContent = mem.detected || "";
  $("mem-pct-status").textContent = mem.percent_text || "";
  $("mem-level-status").textContent = mem.level_text || "";
  $("mem-opts").classList.toggle("locked", !mem.accepted);
  document.querySelectorAll("#mem-opts button.toggle").forEach((tog) => { tog.disabled = !mem.accepted; });
  document.querySelectorAll("#mem-opts select[data-select-key]").forEach((sel) => {
    sel.disabled = !mem.accepted;
    const want = String((state.cfg || {})[sel.dataset.selectKey] || "normal");
    if (document.activeElement !== sel && sel.value !== want) sel.value = want;
  });
  // Settings > Where GD Quiet reads from: the same settings as the Game memory tab.
  $("src-lock").hidden = Boolean(mem.accepted);
  document.querySelectorAll("#src-panel select[data-source-key]").forEach((sel) => {
    sel.disabled = !mem.accepted;
    // The fallback is its own setting; the others are only in use once memory is unlocked.
    const gated = sel.dataset.sourceKey !== "memory_screen_fallback";
    const on = (!gated || Boolean(mem.accepted)) && Boolean(cfg[sel.dataset.sourceKey]);
    const want = on ? sel.dataset.on : sel.dataset.off;
    if (document.activeElement !== sel && sel.value !== want) sel.value = want;
  });
  renderStatsSource(state, Boolean(mem.accepted));
  $("mem-rescan-btn").disabled = !mem.accepted;
  $("mem-report-btn").disabled = !mem.accepted;
  renderMemoryLive(mem);
  const listenSel = $("set-listening-output");
  if (document.activeElement !== listenSel) {
    const recId = cfg.recording_output_id || "";
    const current = (rec.outputs.find((o) => o.default) || {}).id || "";
    const lsig = JSON.stringify(rec.outputs) + "|" + recId;
    if (listenSel.dataset.sig !== lsig) {
      listenSel.dataset.sig = lsig;
      listenSel.innerHTML = rec.outputs
        .filter((o) => o.id !== recId || o.default)
        .map((o) => `<option value="${escapeHtml(o.id)}">${escapeHtml(o.name)}</option>`)
        .join("");
      listenSel.value = current;
    }
  }
  $("recording-status").textContent = rec.status || "";
  const gameMsg = $("game-audio-status");
  gameMsg.textContent = cfg.hide_game_audio
    ? (rec.game_status || (rec.game_hidden ? "On: Geometry Dash plays on your recording output." : ""))
    : "";
  gameMsg.classList.toggle("warn", Boolean(cfg.hide_game_audio && rec.game_status));
  $("recording-status").classList.toggle("warn", Boolean(rec.status) && !rec.status.startsWith("Ready"));
  $("rec-restore-name-btn").hidden = !rec.renamed;
  const recTest = state.recording_test;
  const recMsg = $("recording-test-msg");
  recMsg.textContent = recTest ? recTest.message : "";
  // The steps set up the recording output, which "Hear Geometry Dash only in recordings" uses too.
  $("rec-steps").hidden = !cfg.keep_audio_in_recordings && !cfg.hide_game_audio;
  // The diagram over the steps: where muted apps go, lit up as it's set up.
  const flow = $("rec-flow");
  if (flow) {
    const recOut = (rec.outputs || []).find((o) => o.id === cfg.recording_output_id);
    const listen = (rec.outputs || []).find((o) => o.default);
    flow.dataset.on = cfg.keep_audio_in_recordings ? "1" : "0";
    flow.dataset.rec = recOut ? "1" : "0";
    flow.dataset.tested = recTest && recTest.result === "pass" ? "1" : "0";
    addonText("rf-rec-name", recOut ? recOut.name : "not picked yet");
    addonText("rf-listen-name", listen ? listen.name : "your speakers");
  }
  recMsg.style.color =
    recTest && recTest.result === "pass" ? "var(--green)" : recTest && recTest.result === "fail" ? "var(--red, #ef4444)" : "";
  $("recording-test-btn").disabled = Boolean(recTest && recTest.result === "running");

  const obsBadge = $("obs-status-badge");
  obsBadge.classList.toggle("off", !obs.running);
  $("obs-status-txt").textContent = obs.status_text || (obs.running ? "Running locally" : "Stopped");
  if ($("obs-url-input").value !== (obs.url || "")) {
    $("obs-url-input").value = obs.url || "";
  }
  $("obs-toggle-btn").textContent = obs.running ? "Stop OBS overlay" : "Enable OBS overlay";
  $("config-path-box").textContent = state.config_path || "";
}

function jsKeyEventToSpec(e) {
  const modKeys = new Set(["Control", "Shift", "Alt", "Meta"]);
  if (modKeys.has(e.key)) return null;

  const mods = [];
  if (e.ctrlKey) mods.push("ctrl");
  if (e.shiftKey) mods.push("shift");
  if (e.altKey) mods.push("alt");

  // The Windows key can't be part of a GD Quiet hotkey: dropped, Win+K was saved
  // as plain K, which then fired on every K typed anywhere.
  if (e.metaKey) return null;

  const vk = e.keyCode || 0;
  if (!vk) return null;

  // The label names the key pressed, not the character Shift made of it
  // (Shift+1 read "Shift+!", but the key saved is 1).
  const CODE_LABELS = { Minus: "-", Equal: "=", BracketLeft: "[", BracketRight: "]", Backslash: "\\",
    Semicolon: ";", Quote: "'", Comma: ",", Period: ".", Slash: "/", Backquote: "`" };
  const code = e.code || "";
  let keyLabel = e.key;
  if (/^Key[A-Z]$/.test(code)) keyLabel = code.slice(3);
  else if (/^Digit\d$/.test(code)) keyLabel = code.slice(5);
  else if (/^Numpad\d$/.test(code)) keyLabel = "Num " + code.slice(6);
  else if (CODE_LABELS[code]) keyLabel = CODE_LABELS[code];
  else if (keyLabel === " ") keyLabel = "Space";
  else if (keyLabel.length === 1) keyLabel = keyLabel.toUpperCase();
  else if (/^F\d{1,2}$/i.test(keyLabel)) keyLabel = keyLabel.toUpperCase();

  const parts = [];
  if (mods.includes("ctrl")) parts.push("Ctrl");
  if (mods.includes("shift")) parts.push("Shift");
  if (mods.includes("alt")) parts.push("Alt");
  parts.push(keyLabel);

  return { modifiers: mods, vk: vk, label: parts.join("+") };
}

function startRecording(target) {
  recordingTarget = target;
  if (document.activeElement && typeof document.activeElement.blur === "function") {
    document.activeElement.blur();
  }
  if (target === "watch") {
    $("ov-record-hk").textContent = "Press keys...";
    $("ov-hk-kbd").textContent = "Press a key or combo...";
  } else if (target === "deafen") {
    $("deafen-record-btn").textContent = "Press keys...";
    $("deafen-hk-input").value = "Press one key...";
  } else if (target === "here") {
    $("ov-here-record").textContent = "Press keys...";
    $("ov-here-kbd").textContent = "Press a key or combo...";
  }
}

function stopRecording(restore) {
  recordingTarget = null;
  $("ov-record-hk").textContent = "Record";
  $("deafen-record-btn").textContent = "Record";
  $("ov-here-record").textContent = "Record";
  if (restore && latestState) applyState(latestState);
}

// ---- Settings > Sidebar: which tabs show on the left ----
const SIDE_ALWAYS = ["overview", "settings"];

function sideHidden(cfg) {
  const list = Array.isArray(cfg.hidden_tabs) ? cfg.hidden_tabs : [];
  return new Set(list.filter((p) => typeof p === "string" && !SIDE_ALWAYS.includes(p)));
}

// Settings > Sidebar > UI tabs: Expanded (saved as "ultimate", its old name) adds Practice
// and Goals under Levels.
const UI_TABS_EXTRA = ["practice", "goals"];

function uiTabsExpanded(cfg) {
  return (cfg || {}).ui_tabs === "ultimate";
}

function uiTabsBind() {
  $("set-ui-tabs").addEventListener("change", async () => {
    await mutate((a) => a.set_setting("ui_tabs", $("set-ui-tabs").value));
    flashSaved();
  });
}

function renderSidebarTabs(cfg) {
  const hidden = sideHidden(cfg);
  const expanded = uiTabsExpanded(cfg);
  const sel = $("set-ui-tabs");
  if (document.activeElement !== sel) sel.value = expanded ? "ultimate" : "default";
  const buttons = [...document.querySelectorAll("nav button[data-page]")];
  buttons.forEach((b) => b.classList.toggle("user-hidden", hidden.has(b.dataset.page)));
  const current = buttons.find((b) => b.classList.contains("on"));
  // (A sub-tab that's gone goes back to its tab, if that's there: Developer to Settings.)
  if (current && (hidden.has(current.dataset.page) || current.hidden)) {
    const parent = navButton(current.dataset.parent || "");
    showPage(parent && !parent.hidden && !hidden.has(parent.dataset.page) ? parent.dataset.page : "overview");
  }
  const box = $("side-tabs");
  const sig = JSON.stringify([[...hidden].sort(), expanded]);
  if (box.dataset.sig === sig) return;
  box.dataset.sig = sig;
  box.textContent = "";
  buttons.filter((b) => !SIDE_ALWAYS.includes(b.dataset.page) && !NAV_SETTINGS_PARTS.includes(b.dataset.page)
    && (expanded || !UI_TABS_EXTRA.includes(b.dataset.page))).forEach((b) => {
    const page = b.dataset.page;
    const label = page === "apps" ? "Apps to mute" : (b.querySelector("span") || b).firstChild.textContent.trim();
    const row = document.createElement("div");
    row.className = "side-row" + (hidden.has(page) ? " off" : "");
    const text = document.createElement("div");
    const name = document.createElement("span");
    name.textContent = label;
    text.appendChild(name);
    if (page === "levels" || page === "startpos" || page === "practice" || page === "goals") {
      const note = document.createElement("span");
      note.className = "side-note";
      note.textContent = "Needs level detection on";
      text.appendChild(note);
    }
    const tog = document.createElement("button");
    tog.type = "button";
    tog.className = "toggle" + (hidden.has(page) ? "" : " on");
    tog.setAttribute("aria-label", `Show ${label} in the sidebar`);
    tog.addEventListener("click", async () => {
      const next = new Set(sideHidden((latestState && latestState.cfg) || {}));
      if (next.has(page)) next.delete(page); else next.add(page);
      tog.classList.toggle("on", !next.has(page));
      row.classList.toggle("off", next.has(page));
      await mutate((a) => a.set_setting("hidden_tabs", [...next]));
      flashSaved();
    });
    row.append(text, tog);
    box.appendChild(row);
  });
}

// ---- Known problems: a note at the top when something is broken for everyone ----
const INCIDENT_WORDS = { investigating: "Looking into it", identified: "Cause found, fix coming",
  monitoring: "Fix out, checking it works", maintenance: "Maintenance" };

function renderKnownProblems(kp) {
  const banner = $("problem-banner");
  const items = (kp && kp.items) || [];
  const show = Boolean(kp && kp.show && items.length);
  banner.classList.toggle("show", show);
  if (!show) return;
  const sig = JSON.stringify([items, kp.page]);
  if (banner.dataset.sig === sig) return;
  banner.dataset.sig = sig;
  $("problem-banner-title").textContent = items.length > 1 ? "Known problems" : "Known problem";
  banner.classList.toggle("minor", items.every((i) => i.status === "problems" || i.status === "monitoring"));
  const list = $("problem-banner-list");
  list.textContent = "";
  items.forEach((i) => {
    const li = document.createElement("li");
    const name = document.createElement("b");
    name.textContent = i.title;
    li.appendChild(name);
    let text = i.text;
    if (!text && i.kind === "part") text = i.status === "down" ? "Not working right now." : "Has a problem right now.";
    if (!text && i.kind === "incident") text = INCIDENT_WORDS[i.status] || "";
    if (text) {
      const rest = document.createElement("span");
      rest.textContent = text;
      li.append(document.createTextNode(": "), rest);
    }
    list.appendChild(li);
  });
  $("problem-banner-page").hidden = !kp.page;
}

// "Undo" for removing a level or a category, or moving levels (for 30 seconds).
function renderUndo(undo) {
  const box = $("undo-toast");
  box.hidden = !undo;
  if (!undo) return;
  if (box.dataset.id !== String(undo.id)) {
    box.dataset.id = String(undo.id);
    $("undo-text").textContent = undo.text;
  }
}

// Settings > Where GD Quiet reads from > Best % and attempts: game memory, Geometry Dash's
// save file, or GD Quiet's own count (and, for the save file, how reading it went).
function renderStatsSource(state, memoryUnlocked) {
  const info = state.save_file || {};
  const coins = $("set-coins-source");
  const coinsWant = (state.cfg || {}).read_coins === false ? "off" : "save_file";
  if (document.activeElement !== coins && coins.value !== coinsWant) coins.value = coinsWant;
  const sel = $("set-stats-source");
  const memOpt = sel.querySelector('option[value="memory"]');
  memOpt.disabled = !memoryUnlocked;
  // Game memory picked but locked: nothing reads it, so the count is what's shown.
  let want = info.source || "memory";
  if (want === "memory" && !memoryUnlocked) want = "screen";
  if (document.activeElement !== sel && sel.value !== want) sel.value = want;
  $("savefile-box").hidden = want !== "save_file";
  if (want !== "save_file") return;
  const setText = (el, text) => { if (el.textContent !== text) el.textContent = text; };
  const busy = Boolean(info.busy);
  const ok = info.ok === true;
  const bad = info.ok === false;
  $("savefile-pill").className = "sf-pill" + (busy ? " busy" : bad ? " bad" : ok ? " ok" : "");
  setText($("savefile-pill-txt"), busy ? t("Reading…") : bad ? t("Couldn't read it") : ok ? t("Read") : t("Waiting"));
  let when = t("Not read yet");
  if (info.at && ok) {
    const ago = Math.max(0, Date.now() / 1000 - info.at);
    when = ago < 60 ? t("Read just now")
      : ago < 3600 ? t("Read {0} min ago").replace("{0}", String(Math.floor(ago / 60)))
      : t("Read at {0}").replace("{0}", new Date(info.at * 1000).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }));
  }
  setText($("savefile-when"), when);
  // What's in it: the levels, how many are on the Levels tab, and the played ones that aren't.
  $("savefile-stats").hidden = !ok;
  const n = (v) => Number(v || 0).toLocaleString();
  setText($("savefile-n-levels"), n(info.levels));
  setText($("savefile-n-matched"), n(info.matched));
  setText($("savefile-n-new"), n(info.can_add));
  $("savefile-new").classList.toggle("none", !(info.can_add > 0));
  const status = $("savefile-status");
  const problem = bad ? info.message || t("Geometry Dash's save file couldn't be read.") : "";
  setText(status, problem);
  status.hidden = !problem;
  status.classList.toggle("bad", bad);
  $("savefile-read-btn").disabled = busy;
  const add = $("savefile-add-btn");
  add.hidden = !(info.can_add > 0);
  setText(add, info.can_add === 1 ? t("Add 1 level") : t("Add {0} levels").replace("{0}", n(info.can_add)));
}

// Settings > Sounds: the file each one plays (or GD Quiet's own chime).
function renderSounds(state) {
  const names = state.sounds || {};
  document.querySelectorAll(".sound-row[data-sound]").forEach((row) => {
    const name = names[row.dataset.sound] || "";
    const file = row.querySelector(".sound-file");
    const text = name || t(row.dataset.sound === "hype" ? "GD Quiet's own" : "GD Quiet's chime");
    if (file.textContent !== text) file.textContent = text;
    file.classList.toggle("custom", Boolean(name));
    row.querySelector('[data-sound-do="clear"]').hidden = !name;
  });
}

// Settings > Show what I'm playing on Discord (Rich Presence): only once GD Quiet has its
// Discord app (app/presence.py), and how it's going while it's on.
function renderPresence(state) {
  const p = state.presence || {};
  $("set-presence-row").hidden = !p.available;
  const text = p.enabled ? p.status || "Waiting for Geometry Dash and the Discord app." : "";
  if ($("presence-status").textContent !== text) $("presence-status").textContent = text;
}

// Settings > Phone remote: its link (one per network this PC is on) while it's on.
// The QR code of the link picked (the first, unless another is clicked): made by GD Quiet
// itself (app/qr.py), fetched once per link.
let remoteQrLink = "";
let remoteQrShown = null;

async function remoteQrShow(link) {
  if (link === remoteQrShown) return;
  remoteQrShown = link;
  const row = $("remote-qr-row");
  if (!link || !api() || !api().get_remote_qr) {
    row.hidden = true;
    $("remote-qr").replaceChildren();
    return;
  }
  let res = null;
  try {
    res = await api().get_remote_qr(link);
  } catch (_) {
    res = null;
  }
  if (remoteQrShown !== link) return;   // (another link was picked meanwhile)
  const svg = res && typeof res.svg === "string" && res.svg.startsWith("<svg ") ? res.svg : "";
  if (!svg) {
    remoteQrShown = null;   // (asked again on the next state)
    row.hidden = true;
    return;
  }
  $("remote-qr").innerHTML = svg;
  row.hidden = false;
}

// Levels > Platformer.
function renderPlatformer(state) {
  const p = state.platformer || {};
  $("plat-needs").hidden = !(p.enabled && !p.level_reading);
  $("plat-modes").classList.toggle("off", !p.enabled);
  $("plat-now-group").hidden = !p.enabled;
  document.querySelectorAll('input[name="plat-mode"]').forEach((r) => {
    if (document.activeElement !== r) r.checked = r.value === (p.mode || "never");
  });
  let bits = ["Not in a platformer level."];
  if (p.playing) {
    bits = [p.playing.name || "A platformer level", `${p.playing.elapsed} in the level`];
    if (p.mode === "checkpoints") {
      bits.push(typeof p.playing.checkpoints === "number" ? `Checkpoints: ${p.playing.checkpoints}` : "Checkpoints not found yet");
    }
    bits.push(p.playing.muted ? "Muted" : "Not muted");
  } else if (p.not_platformer) {
    bits = ["This level isn't a platformer level: the % works as usual."];
  }
  const box = $("plat-now");
  const sig = JSON.stringify(bits);
  if (box.dataset.sig !== sig) {
    box.dataset.sig = sig;
    box.replaceChildren(...bits.map((b) => { const el = document.createElement("span"); el.textContent = b; return el; }));
  }
}

function renderRemote(state) {
  const r = state.remote || {};
  $("remote-box").hidden = !r.enabled;
  const links = Array.isArray(r.links) ? r.links : [];
  const sig = links.join("|");
  const box = $("remote-links");
  if (!links.includes(remoteQrLink)) remoteQrLink = links[0] || "";
  if (box.dataset.sig !== sig) {
    box.dataset.sig = sig;
    box.replaceChildren(...links.map((l) => {
      const c = document.createElement("code");
      c.textContent = l;
      c.dataset.link = l;
      return c;
    }));
  }
  box.querySelectorAll("code").forEach((c) => c.classList.toggle("on", links.length > 1 && c.dataset.link === remoteQrLink));
  remoteQrShow(remoteQrLink);
  const err = r.error || (r.enabled && r.running && !links.length ? "This PC doesn't seem to be on a home network." : "");
  if ($("remote-err").textContent !== err) $("remote-err").textContent = err;
}

// ---- Overview's dial: the live % on a ring, the mute zone marked on it, and what's happening now ----

const OV_SWEEP = 75;   // (the ring is three quarters of a circle: 270 degrees)
let ovDialZone = null;   // { from, to } or null (nothing mutes right now)
let ovDialLast = "";

function ovDialPct(pct, platformer = "") {
  const fill = $("ov-dial-fill");
  if (!fill) return;
  const has = pct !== null && pct !== undefined && Number.isFinite(Number(pct));
  const v = has ? Math.max(0, Math.min(100, Number(pct))) : 0;
  const key = `${has ? v.toFixed(1) : "-"}|${platformer}`;
  if (key === ovDialLast) return;
  ovDialLast = key;
  fill.style.strokeDasharray = `${(v / 100) * OV_SWEEP} 100`;
  fill.style.opacity = !has || v <= 0 ? "0" : "1";   // (a round cap at 0 drew a dot)
  const inZone = ovDialZone && v >= ovDialZone.from && v < (ovDialZone.to || 100.01);
  fill.classList.toggle("hot", Boolean(inZone && has));
  // (In a platformer level the time in it, as the sidebar shows; 0% is 0%, not "--".)
  const txt = has ? `${v.toFixed(v >= 10 ? 1 : 2)}%` : platformer ? String(platformer) : "--";
  if ($("ov-dial-pct").textContent !== txt) $("ov-dial-pct").textContent = txt;
}

function ovDial(state, status, audioMode, nApps) {
  const hero = $("ov-hero");
  if (!hero) return;
  const code = status.code || "watching";
  const zone = state.mute_zone && typeof state.mute_zone.from === "number" ? state.mute_zone : null;
  // Watching, but this run won't mute anything: the level isn't switched on (or has no %, or isn't a
  // demon with "only demons"), or there's nothing to mute. The dial still shows your %, and says so.
  const gate = String((state.level_label && state.level_label.mute_gate) || "");
  const nothingToMute = !nApps && !(state.cfg && state.cfg.auto_deafen);
  const notMuting = code === "watching" && (gate.startsWith("Not muting") || !zone || nothingToMute);
  const look = notMuting ? "notmuting" : code;
  if (hero.dataset.state !== look) hero.dataset.state = look;
  ovDialZone = zone;
  const zoneEl = $("ov-dial-zone"), tick = $("ov-dial-tick");
  if (zone) {
    const from = Math.max(0, Math.min(100, zone.from)), to = Math.max(from, Math.min(100, zone.to || 100));
    zoneEl.style.strokeDasharray = `${((to - from) / 100) * OV_SWEEP} 100`;
    zoneEl.style.strokeDashoffset = `${-(from / 100) * OV_SWEEP}`;
    tick.style.transform = `rotate(${from * 2.7 + 90}deg)`;   // (the ring itself is turned 135°: 0% is its own 3 o'clock)
    zoneEl.style.display = tick.style.display = "";
  } else {
    zoneEl.style.display = tick.style.display = "none";
  }
  // "muted" means apps muted or Discord deafened (or both): the flags say which.
  const appsMuted = Boolean(status.apps_muted), appsDucked = Boolean(status.apps_ducked), deaf = Boolean(status.deafened_by_us);
  const words = { watching: "Watching", paused: "Paused", testing: "Testing", closed: "Game closed",
                  muted: appsMuted ? "Muted" : appsDucked ? "Turned down" : deaf ? "Deafened" : "Muted", ducking: "Turned down" };
  addonText("ov-dial-state", notMuting ? "Not muting" : words[code] || "Watching");
  const quiet = audioMode === "duck" ? "turn down" : "go quiet";
  const apps = appsMuted ? "Your apps are muted" : appsDucked ? "Your apps are turned down" : "";
  addonText("ov-hero-big", code === "closed" ? "Geometry Dash isn't open"
    : code === "paused" ? "Watching is paused"
      : code === "muted" || code === "ducking"
        ? (apps && deaf ? `${apps}, and Discord is deafened` : apps || (deaf ? "Discord is deafened" : status.sub || "Muted"))
        : notMuting
          ? (gate.startsWith("Not muting") ? gate : nothingToMute ? "Not muting: no apps picked to mute" : "Not muting: this level has no % of its own")
          : status.sub || "Waiting for a run");
  addonText("ov-hero-sub", notMuting && zone ? (nothingToMute && !gate.startsWith("Not muting")
      ? "Your % still shows here. Pick some apps on Apps to mute first." : "Your % still shows here. Nothing mutes on this run.")
    : !zone ? "Nothing mutes right now: this level has no % of its own."
    : zone.to && zone.to < 100 ? `From ${shortPct(zone.from)}% to ${shortPct(zone.to)}% your apps ${quiet}, then come back.`
      : `Past ${shortPct(zone.from)}% your apps ${quiet}, and come back when the attempt ends.`);
  const level = state.level_label && state.level_label.active_level;
  const chips = [
    [nApps ? `${nApps} app${nApps === 1 ? "" : "s"} picked` : "No apps picked yet", nApps ? "" : "warn"],
    [state.cfg && state.cfg.auto_deafen ? "Discord deafens too" : "", ""],
    [level ? String(level) : "", "lvl"],
  ].filter(([t]) => t);
  const sig = JSON.stringify(chips);
  const box = $("ov-hero-chips");
  if (box.dataset.sig !== sig) {
    box.dataset.sig = sig;
    box.replaceChildren(...chips.map(([t, cls]) => { const c = document.createElement("span"); c.className = `ov-chip ${cls}`; c.textContent = t; return c; }));
  }
  ovDialLast = "";
  // (The newest live reading while it's fresh; otherwise the state's own.)
  if (Date.now() - liveAt > 600) ovDialPct(code === "closed" ? null : (state.reading || {}).percent);
  else ovDialPct(liveLast.pct, liveLast.platformer);
}
