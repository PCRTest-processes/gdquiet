// GD Quiet page script: Drawing the pages: apps, account, levels and their pickers.

// ---- Apps list refreshes itself while you look at it ----
let appsRefreshTimer = null;
async function appsRefreshLoop() {
  clearTimeout(appsRefreshTimer);
  const visible = ["view-apps", "view-mixer"].some((id) => $(id).classList.contains("on"));
  if (!visible) return;
  if (!pageHidden() && activeMutations === 0 && api() && api().refresh_windows) {
    try {
      const epoch = mutationEpoch;
      const st = await api().refresh_windows();
      if (activeMutations === 0 && epoch === mutationEpoch) applyState(st);
    } catch (_) {}
  }
  appsRefreshTimer = setTimeout(appsRefreshLoop, 4000);
}

// Which tab's page is up. The box around everything says it too (data-view), for the tabs that fill the
// whole workspace: a style rule that looks inside the page for it (:has) is worked out again, for every
// element there is, each time any text changes.
function showView(page) {
  document.querySelectorAll(".view").forEach((v) => {
    v.classList.toggle("on", v.id === "view-" + page);
  });
  document.querySelector(".app").dataset.view = page;
}

function showPage(page) {
  document.querySelectorAll("nav button[data-page]").forEach((btn) => {
    btn.classList.toggle("on", btn.dataset.page === page);
  });
  showView(page);
  if (page === "processing") perfLoop();
  if (page === "heart") heartLoop();
  if (page === "replay") replayOpen();
  if (page === "rules") rulesLoop();
  if (page === "mixer") mixerLoop();
  if (page === "obs") requestAnimationFrame(ovScale);
  if (latestState) renderOverlay(latestState); // load or unload the preview right away
  clearTimeout(appsRefreshTimer);
  if (page === "apps" || page === "mixer") appsRefreshTimer = setTimeout(appsRefreshLoop, 1500);

  if (page === "levels") {
    deathLoop();
    if (latestState) renderLevels(latestState.levels || []);   // (not drawn while on another tab)
  }
  if (page === "startpos") startposLoop();
  addonsPage(page);   // (a beta add-on's tab: app-addons.js)
  if (page === "practice") practiceLoop();
  if (page === "goals") goalsLoop();
  if (page === "settings") friendsLoop();
  if (page === "overview") ovlLoop();
  if (page === "overview") ptLoop();
  if (page === "deafen") dappFillLoop();
  if (page === "report") communityPage();   // (your questions' answers, fresh: app-community.js)
  staffPage(page);   // (the Staff tab's bug reports: app-staff.js)
  if (page === "rules" || page === "settings") balanceShown();
  if (page === "settings") ntLoad();   // (Recent notifications: its count)
  if (page === "settings" || page === "watcher") bgdLoop();
  if (page === "watcher" && latestState) renderWatcher(latestState);
  if (page === "messages") messagesLoop();
  navRender();
  if (page === "addons") adLoop();
  if (page === "owner") ownerLoad(false);
  conPage(page);   // (the console, and the Staff console: app-console.js)
  if (page === "backup") { snapSig = ""; if (latestState) renderSnapshots(latestState); historyLoad(); }
  if (page === "dev") {
    if (latestState) renderDev(latestState);
    devLoop();
  }
  hidePerfTip();
}

function renderTestChart(testData, threshold) {
  const svg = $("test-svg");
  const empty = $("test-empty");
  const threshLine = $("test-thresh-line");
  const threshLbl = $("test-thresh-lbl");
  const thresh = Math.max(0, Math.min(100, Number(threshold) || 0));

  if (!activeSlider) {
    threshLine.style.bottom = thresh + "%";
    threshLbl.textContent = `${Math.round(thresh)}% threshold`;
  }

  const samples = (testData && testData.samples) || [];
  const duration = Math.max(1, Number((testData && testData.duration_s) || 30));
  const lastSample = samples.length ? samples[samples.length - 1] : null;
  const sig = `${samples.length}:${duration}:${lastSample ? lastSample[0] + "," + lastSample[1] : ""}`;
  if (svg.dataset.sig === sig) return;
  svg.dataset.sig = sig;

  if (!samples.length) {
    svg.innerHTML = "";
    empty.style.display = "grid";
    return;
  }
  empty.style.display = "none";

  const W = 600;
  const H = 210;
  let html = `<defs><linearGradient id="chartFill" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="${CH_ACCENT}" stop-opacity="0.18"/><stop offset="100%" stop-color="${CH_ACCENT}" stop-opacity="0.01"/></linearGradient></defs>`;
  let pts = [];
  const flush = () => {
    if (pts.length >= 2) {
      const d = pts.map((p) => `${p[0].toFixed(1)},${p[1].toFixed(1)}`).join(" ");
      const firstX = pts[0][0].toFixed(1);
      const lastX = pts[pts.length - 1][0].toFixed(1);
      html += `<polygon fill="url(#chartFill)" points="${firstX},${H} ${d} ${lastX},${H}" />`;
      html += `<polyline fill="none" stroke="${CH_ACCENT}" stroke-width="1.9" stroke-linejoin="round" stroke-linecap="round" points="${d}" />`;
    } else if (pts.length === 1) {
      html += `<circle cx="${pts[0][0].toFixed(1)}" cy="${pts[0][1].toFixed(1)}" r="2.4" fill="${CH_ACCENT}" />`;
    }
    pts = [];
  };

  for (const pair of samples) {
    const elapsed = pair[0];
    const pct = pair[1];
    if (pct === null || pct === undefined) {
      flush();
      continue;
    }
    const x = Math.max(0, Math.min(W, (elapsed / duration) * W));
    const y = Math.max(2, Math.min(H - 2, H - (pct / 100) * H));
    pts.push([x, y]);
  }
  flush();
  svg.innerHTML = html;
}

function renderApps(state) {
  const cfg = state.cfg || {};
  const selected = new Set((cfg.selected_apps || []).map((s) => s.toLowerCase()));
  const query = ($("apps-search").value || "").trim().toLowerCase();
  const audioMode = cfg.audio_mode === "duck" ? "duck" : "mute";
  const pct = Math.round(Number(cfg.mute_at_percent ?? 50));

  $("apps-heading").textContent = audioMode === "duck" ? "Apps to duck" : "Apps to mute";
  if ($("apps-lead")) {
    $("apps-lead").textContent = "Geometry Dash is always excluded and will never be muted.";
  }
  const nSel = selected.size;
  $("apps-sum-count").textContent = `${nSel} ${nSel === 1 ? "app" : "apps"} selected`;
  $("apps-sum-desc").textContent = `${audioMode === "duck" ? "Ducked" : "Muted"} past ${pct}% and restored when the attempt ends.`;
  $("apps-sum-thresh").textContent = `${pct}%`;
  $("apps-sum-label").textContent = "Threshold";
  if (document.activeElement !== $("apps-bg-check")) {
    $("apps-bg-check").checked = Boolean(cfg.show_background_audio);
  }

  const targets = (state.targets || []).filter((t) => {
    if (!query) return true;
    return (
      (t.display_name || "").toLowerCase().includes(query) ||
      (t.process_name || "").toLowerCase().includes(query) ||
      (t.window_titles || []).some((w) => w.toLowerCase().includes(query))
    );
  });

  const body = $("apps-list-body");
  $("apps-count-foot").textContent = `${targets.length} ${targets.length === 1 ? "window" : "windows"} found`;

  const mixLevels = {};
  ((state.mixer && state.mixer.channels) || []).forEach((c) => (mixLevels[c.process_name] = c.level));
  const mixPauses = new Set(((state.mixer && state.mixer.channels) || []).filter((c) => c.pause).map((c) => c.process_name));
  const sig = JSON.stringify({
    q: query,
    mode: audioMode,
    mix: mixLevels,
    pause: [...mixPauses].sort(),
    sel: Array.from(selected).sort(),
    rows: targets.map((t) => [t.process_name, t.display_name, t.window_titles, t.has_audio, t.currently_muted, Boolean(t.icon_data_url)]),
  });
  if (body.dataset.sig === sig) {
    return;
  }
  body.dataset.sig = sig;

  if (!targets.length) {
    // (An equalizer, idle, while nothing's playing.)
    body.innerHTML = `<div class="list-empty">${query ? "" : '<span class="eq-idle" aria-hidden="true"><i></i><i></i><i></i><i></i><i></i><i></i><i></i></span>'}<span>${
        query
          ? "No open windows match your search."
          : "No open windows detected. Open an app and click Refresh windows."
      }</span></div>`;
    return;
  }

  body.innerHTML = targets
    .map((t) => {
      const isSel = selected.has((t.process_name || "").toLowerCase());
      const meta = tileMeta(t.process_name, t.display_name, t.icon_data_url);
      const winTxt =
        t.window_titles && t.window_titles.length
          ? t.window_titles.slice(0, 2).join(" · ")
          : "Background audio session";

      let pillCls = "window";
      let pillTxt = "Window only";
      if (t.currently_muted) {
        pillCls = "muted";
        pillTxt = "Muted";
      } else if (t.has_audio) {
        pillCls = "active";
        pillTxt = "Audio active";
      }

      const lvl = mixLevels[(t.process_name || "").toLowerCase()];
      const pauses = mixPauses.has((t.process_name || "").toLowerCase());
      const actTxt = !isSel
        ? "Select"
        : pauses
        ? "Will pause"
        : lvl === undefined
        ? audioMode === "duck" ? "Will duck" : "Will mute"
        : lvl <= 0
        ? "Will mute"
        : lvl >= 100
        ? "Untouched"
        : `To ${lvl}%`;
      return `
          <div class="trow ${isSel ? "is-selected" : ""}" data-proc="${escapeHtml(t.process_name)}">
            <div class="app-cell">
              <span class="tile ${meta.cls}">${meta.svg}</span>
              <div style="min-width:0">
                <div class="app-title-line">
                  <span class="app-name">${escapeHtml(t.display_name)}</span>
                  <span class="app-exe">${escapeHtml(t.process_name)}</span>
                </div>
                <div class="app-win">${escapeHtml(winTxt)}</div>
              </div>
            </div>
            <div><span class="pill ${pillCls}"><span class="dot"></span>${pillTxt}</span></div>
            <button type="button" class="act ${isSel ? "on" : ""}">${actTxt}</button>
          </div>
        `;
    })
    .join("");
}

function applyRegionBoxPosition(cfg) {
  const box = $("cap-region-box");
  const lbl = $("cap-region-box-lbl");
  const mode = cfg.watch_mode;
  const reg = cfg.custom_region;

  if (mode === "custom_region" && reg) {
    if (reg.kind === "window_rel") {
      const x = Math.max(0, Math.min(85, Number(reg.rx || 0) * 100));
      const y = Math.max(0, Math.min(85, Number(reg.ry || 0) * 100));
      const w = Math.max(8, Math.min(100 - x, Number(reg.rw || 0.3) * 100));
      const h = Math.max(8, Math.min(100 - y, Number(reg.rh || 0.12) * 100));
      box.style.left = x + "%";
      box.style.right = "auto";
      box.style.width = w + "%";
      box.style.top = y + "%";
      box.style.height = h + "%";
      lbl.textContent = reg.preset || "Custom region";
    } else {
      box.style.left = "20%";
      box.style.right = "20%";
      box.style.width = "auto";
      box.style.top = "18%";
      box.style.height = "18%";
      lbl.textContent = "Custom screen";
    }
  } else {
    // What Auto really reads: the game window's full width, top 12%.
    box.style.left = "0";
    box.style.right = "0";
    box.style.width = "auto";
    box.style.top = "0";
    box.style.height = "12%";
    lbl.textContent = "Auto · Top 12%";
  }
}

function renderAccount(account) {
  const acct = account || { configured: false, status: "signed_out", message: "", user: null };
  const signedIn = acct.status === "signed_in" && acct.user;
  const waiting = acct.status === "waiting";

  $("acct-in").hidden = !signedIn;
  const btn = $("acct-signin-btn");
  btn.hidden = Boolean(signedIn);
  btn.disabled = !acct.configured;
  btn.classList.toggle("waiting", waiting);
  $("acct-signin-txt").textContent = waiting
    ? "Waiting for browser · Cancel"
    : acct.configured
    ? "Sign in with Discord"
    : "Discord sign-in unavailable";

  if (signedIn) {
    const u = acct.user;
    $("acct-name").textContent = u.display_name || "Discord user";
    $("acct-handle").textContent = u.username && u.username !== u.display_name ? "@" + u.username : "";
    const img = $("acct-avatar");
    if (u.avatar_url) {
      if (img.dataset.src !== u.avatar_url) {
        img.dataset.src = u.avatar_url;
        img.src = u.avatar_url;
      }
      img.hidden = false;
    } else {
      img.hidden = true;
    }
    $("acct-initial").textContent = (u.display_name || "?").trim().charAt(0).toUpperCase();
  }
  renderSideAccount(signedIn ? acct.user : null);

  const msg = $("acct-msg");
  const text = !acct.configured && !signedIn ? "This build has no Supabase settings." : acct.message || "";
  msg.textContent = text;
  msg.hidden = !text || (signedIn && !waiting && text.startsWith("Signed in"));
}

// The sidebar's account row: your Discord name and picture while signed in.
function renderSideAccount(u) {
  const row = $("side-acct");
  row.hidden = !u;
  if (!u) return;
  const name = u.display_name || "Discord user";
  if ($("side-acct-name").textContent !== name) $("side-acct-name").textContent = name;
  // Your rank: your top role in the GD Quiet Discord (Developer, Staff, Beta Tester, Member).
  const rank = (latestState && latestState.discord_rank) || "";
  const rankEl = $("side-acct-rank");
  const rankText = { developer: "Developer", staff: "Staff", beta_tester: "Beta Tester", member: "Member" }[rank] || "";
  rankEl.hidden = !rankText;
  if (rankEl.textContent !== rankText) rankEl.textContent = rankText;
  rankEl.className = "side-rank" + (rank ? " " + rank.replace("_", "-") : "");
  // Boosting the GD Quiet Discord: Booster. Given the booster perks without boosting: Selected.
  // (Its text only while it shows: a hidden badge's text would still read as part of the name.)
  const boost = Boolean(latestState && latestState.discord_booster);
  const gifted = !boost && Boolean(latestState && latestState.discord_gifted);
  const boostEl = $("side-acct-boost");
  const tag = boost ? "Booster" : gifted ? "Selected" : "";
  boostEl.hidden = !tag;
  if (boostEl.textContent !== tag) boostEl.textContent = tag;
  boostEl.className = "side-rank " + (gifted ? "selected" : "booster");
  boostEl.title = gifted ? "Given the booster perks by the GD Quiet team" : "Boosting the GD Quiet Discord";
  const handle = u.username && u.username !== u.display_name ? "@" + u.username : "";
  if ($("side-acct-handle").textContent !== handle) $("side-acct-handle").textContent = handle;
  $("side-acct-initial").textContent = name.trim().charAt(0).toUpperCase();
  const img = $("side-acct-img");
  if (u.avatar_url) {
    if (img.dataset.src !== u.avatar_url) {
      img.dataset.src = u.avatar_url;
      img.hidden = false;
      img.src = u.avatar_url;
    }
  } else {
    img.hidden = true;
  }
}

let levelsSignature = "";
let levelsPreloading = false;   // (app-preload.js draws the list before the window shows)
// Difficulty faces from the player's own Geometry Dash ({} until found).
let diffIcons = {};
let diffIconsWait = 5000;
async function loadDifficultyIcons() {
  try {
    if (api() && api().get_difficulty_icons) {
      const icons = (await api().get_difficulty_icons()) || {};
      if (Object.keys(icons).length > Object.keys(diffIcons).length) {
        diffIcons = icons;
        faceStyles();
        levelsSignature = "";  // redraw the Levels list with the faces
        const box = $("set-diff-pcts");
        if (box) box.dataset.sig = "";
      }
    }
  } catch (_) {}
  // Until all 12 faces and 3 coins are in (the game wasn't open yet): ask again, less and less often.
  if (Object.keys(diffIcons).length < 15) {
    diffIconsWait = Math.min(diffIconsWait * 2, 60000);
    setTimeout(loadDifficultyIcons, diffIconsWait);
  }
}
function faceImg(difficulty, cls, label) {
  const src = diffIcons[difficulty];
  return src ? `<img class="${cls}" src="${escapeHtml(src)}" alt="${escapeHtml(label || "")}" title="${escapeHtml(label || "")}" />` : "";
}
// The faces once in a style sheet, so a long list shows each by name (faceTag) instead of
// carrying the whole picture in every row: hundreds of levels made the Levels list slow.
function faceStyles() {
  let el = document.getElementById("face-styles");
  if (!el) {
    el = document.createElement("style");
    el.id = "face-styles";
    document.head.appendChild(el);
  }
  el.textContent = Object.entries(diffIcons)
    .filter(([key, src]) => /^[a-z_]+$/.test(key) && /^data:image\/[a-z+]+;base64,[A-Za-z0-9+/=]+$/.test(String(src)))
    .map(([key, src]) => `.face-bg.f-${key}{background-image:url("${src}")}`)
    .join("\n");
}
function faceTag(difficulty, cls, label) {
  if (!diffIcons[difficulty] || !/^[a-z_]+$/.test(difficulty)) return "";
  return `<span class="${cls} face-bg f-${difficulty}" role="img" aria-label="${escapeHtml(label || "")}" title="${escapeHtml(label || "")}"></span>`;
}
// A level's coins the way the game shows them: one for each, the ones you don't have dimmed.
// `coins`: [how many you have, how many it has, "gold" / "silver" / "bronze"].
function coinsHtml(coins) {
  if (!coins) return "";
  const [got, total, kind] = coins;
  const label = `${Number(got)} of ${Number(total)} coins`;
  if (!diffIcons["coin_" + kind]) return label;
  const one = (i) => `<i class="coin face-bg f-coin_${escapeHtml(kind)}${i < got ? "" : " none"}"></i>`;
  return `<span class="coins" role="img" aria-label="${label}" title="${label}">${Array.from({ length: total }, (_, i) => one(i)).join("")}</span>`;
}
// The Levels list shows this many rows, and more as you scroll down to the end of it
// (drawing hundreds at once made every change to the list slow).
const LEVELS_BATCH = 100;
const LEVELS_MORE = 40;   // (few enough that making them doesn't hold up the scrolling)
let levelsShown = LEVELS_BATCH;
let levelsShownFor = "";
// The levels a startpos copy can go under (filled into its "Under" menu when it's opened).
let levelParentChoices = [];
let openGroups = new Set(); // levels whose startpos copies are shown
// Levels tab categories: sections you folded (by name, "" is "No category"), "Select"
// mode and the levels ticked in it, the category being renamed, and a remove waiting
// for its second click.
let closedCats = new Set();
// Categories you hid (Hide on a category): not listed and no chip, until you show them
// again from the line under the list. Search still finds their levels. Kept on this PC.
let hiddenCats = new Set();
function saveHiddenCats() {
  prefSet("gdq-hidden-categories", JSON.stringify([...hiddenCats]));
}
// The Levels tab's remembered choices (see prefsLoad).
function levelPrefsRead() {
  openGroups = new Set(prefJson("gdq-open-startpos", []));
  closedCats = new Set(prefJson("gdq-closed-categories", []));
  hiddenCats = new Set(prefJson("gdq-hidden-categories", []));
}
let levelSelectMode = false;
const pickedLevels = new Set();
let renamingCat = null;
let armedCatDelete = null;
let armedCatTimer = null;
let pendingCatKeys = null; // levels to put in the category being made ("New category...")
const catSettingsOpen = new Set(); // categories whose settings (% and apps) are shown
let editingAppsKey = null; // level whose app picker is open
let appsDraft = new Set(); // apps ticked in the open picker
let armedDeleteKey = null;
let armedResetKey = null;
let levelMenuKey = null;   // the level whose ⋯ menu (Reset stats, Remove) is open
let armedResetTimer = null;
let armedDeleteTimer = null;

function renderLevelLabel(state) {
  const cfg = state.cfg || {};
  const info = state.level_label || {};
  const on = Boolean(cfg.level_label_enabled);

  // The Levels tab (and its settings) only exist while the beta setting is on.
  $("nav-levels").hidden = !on;
  // Start positions (beta) comes with the Levels tab. Practice and Goals: only with
  // Settings > Sidebar > UI tabs on Expanded, and (runs are kept per level) with level detection on.
  $("nav-startpos").hidden = !on;
  $("nav-platformer").hidden = !on;   // (it needs level reading too)
  const extra = on && uiTabsExpanded(cfg);
  $("nav-practice").hidden = !extra;
  $("nav-goals").hidden = !extra;
  $("set-auto-add-row").hidden = !on;
  $("set-demons-only-row").hidden = !on;
  $("set-diff-start-row").hidden = !on;
  $("set-online-lookup-row").hidden = !on;
  renderDifficultyPercents(state, on);
  const gate = info.mute_gate || "";
  $("lvl-gate").hidden = !gate;
  $("lvl-gate").textContent = gate;
  $("lvl-gate").classList.toggle("bad", gate.startsWith("Not muting"));
  if (!on && $("view-levels").classList.contains("on")) showPage("overview");

  $("lvl-region-desc").textContent = info.region_description || "Default · left 30% of the game window";
  $("lvl-active").textContent = info.active_level || "None yet";
  const scan = info.scan_status || "Off";
  $("lvl-status-txt").textContent = scan;
  $("lvl-status-dot").className =
    "dot " + (scan.startsWith("Scanning") ? "ok" : scan.startsWith("Scan error") ? "bad" : "wait");
  renderLevelTest(info.test);
  const find = info.find;
  const findMsg = $("lvl-find-msg");
  const showFind = Boolean(find && Date.now() / 1000 - find.at < 30);
  findMsg.hidden = !showFind;
  if (showFind) {
    findMsg.textContent = find.message;
    findMsg.classList.toggle("bad", !find.ok);
  }
  const raw = (info.last_raw || "").replace(/\s+/g, " ").trim();
  $("lvl-raw").textContent = "Raw OCR: " + (raw ? raw.slice(0, 120) : on ? "(nothing read yet)" : "(off)");
  renderLevels(state.levels || []);
  renderLevelSync(state);
}

// Copy text: Windows' own clipboard through GD Quiet first (the web view's can
// fail without saying so), then the web view's. True if it was copied.
async function copyText(text) {
  try {
    if (api() && (await api().copy_text(text))) return true;
  } catch (_) {
    /* fall through to the web view's clipboard */
  }
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch (_) {
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.select();
    const ok = document.execCommand("copy");
    ta.remove();
    return ok;
  }
}

function timeAgo(unixSeconds) {
  const s = Math.max(0, Math.round(Date.now() / 1000 - unixSeconds));
  if (s < 10) return "just now";
  if (s < 60) return `${s}s ago`;
  if (s < 3600) return `${Math.floor(s / 60)}m ago`;
  return `${Math.floor(s / 3600)}h ago`;
}

function renderLevelSync(state) {
  const sync = state.level_sync || {};
  const account = state.account || {};
  const signedIn = account.status === "signed_in" || (account.status === "waiting" && account.user);
  let text;
  let dot = "wait";
  if (!signedIn) {
    text = "Sign in with Discord to sync your levels between PCs.";
  } else if (sync.status === "error") {
    text = "Sync problem: " + (sync.message || "unknown error");
    dot = "bad";
  } else if (sync.status === "syncing" && !sync.last_sync_at) {
    text = "Syncing your levels…";
  } else if (sync.last_sync_at) {
    text = `Synced to your Discord account · ${timeAgo(sync.last_sync_at)}`;
    dot = "ok";
  } else {
    text = "Waiting to sync your levels…";
  }
  $("lvl-sync-txt").textContent = text;
  $("lvl-sync-dot").className = "dot " + dot;
  $("lvl-sync-btn").hidden = !signedIn;
  $("lvl-sync-signin").hidden = signedIn || !account.configured;   // (the sign-in is on Settings)
  // The Eclipse label steps: open until there are levels (then folded, unless you open them).
  const setup = $("lvl-setup");
  if (!setup.dataset.touched) setup.open = !(state.levels || []).length;
}

function renderLevelTest(test) {
  const box = $("lvl-test");
  if (!test) {
    box.hidden = true;
    return;
  }
  box.hidden = false;
  box.classList.toggle("ok", Boolean(test.ok));
  box.classList.toggle("bad", !test.ok);
  let head;
  if (!test.ok) head = test.problem || "Nothing detected.";
  else if (test.matched_name && test.matched_enabled === false)
    head = `Detected — matches "${test.matched_name}", but that level is switched off.`;
  else if (test.matched_name) head = `Detected — this will load your "${test.matched_name}" settings.`;
  else head = "Detected — not in your levels yet. It'll be added when you play it, or add it on the left.";
  $("lvl-test-head").textContent = head;

  const img = $("lvl-test-img");
  if (test.preview) {
    if (img.dataset.src !== test.preview) {
      img.dataset.src = test.preview;
      img.src = test.preview;
    }
    img.hidden = false;
  } else {
    img.hidden = true;
  }
  $("lvl-test-read").textContent = test.name
    ? test.level_id
      ? `${test.name} · ID ${test.level_id}`
      : `${test.name} · no ID in label (matching by name)`
    : test.level_id
    ? `ID ${test.level_id}`
    : "—";
  $("lvl-test-match-row").hidden = !test.ok;
  $("lvl-test-match").textContent = test.matched_name || "No saved level";
  $("lvl-test-raw").textContent = "Raw OCR: " + (test.raw || "(no text)");
}

// Levels tab order. Favorites always come first, then the chosen order, then the name.
const DIFFICULTY_ORDER = ["auto", "easy", "normal", "hard", "harder", "insane",
  "easy_demon", "medium_demon", "hard_demon", "insane_demon", "extreme_demon"];
const LEVEL_SORTS = {
  name: () => 0,
  recent: (a, b) => (b.last_played || 0) - (a.last_played || 0),
  best: (a, b) => (b.best || 0) - (a.best || 0),
  attempts: (a, b) => (b.attempts || 0) - (a.attempts || 0),
  difficulty: (a, b) => DIFFICULTY_ORDER.indexOf(b.difficulty) - DIFFICULTY_ORDER.indexOf(a.difficulty),
  threshold: (a, b) => {
    const av = a.threshold === null || a.threshold === undefined ? Infinity : Number(a.threshold);
    const bv = b.threshold === null || b.threshold === undefined ? Infinity : Number(b.threshold);
    return av === bv ? 0 : av < bv ? -1 : 1;
  },
};
// Filter chips above the list. Counts show how many levels each one keeps.
const LEVEL_FILTERS = [
  ["all", "All", () => true],
  ["favorites", "Favorites", (l) => l.favorite],
  ["demons", "Demons", (l) => (l.difficulty || "").endsWith("_demon")],
  ["on", "Switched on", (l) => l.enabled],
  ["off", "Switched off", (l) => !l.enabled],
  ["coins", "Coins missing", (l) => Boolean(l.coins) && l.coins[0] < l.coins[1]],
  ["zone", "Mute zone", (l) => l.until !== null && l.until !== undefined && l.until < 100],
];
let levelFilter = null; // set from settings on first render
let savedLevelFilter = null; // the saved setting last seen (follows Reset to defaults)
function levelCategories() {
  return (latestState && latestState.level_categories) || [];
}

// The filters, then one per category (its name is yours: never translated).
function levelFilterList() {
  return LEVEL_FILTERS.concat(levelCategories()
    .filter((c) => !hiddenCats.has(c) || levelFilter === "cat:" + c)
    .map((c) => ["cat:" + c, c, (l) => l.category === c, true]));
}

function renderLevelChips(allLevels) {
  const box = $("lvl-chips");
  const filters = levelFilterList();
  const sig = levelFilter + "|" + filters.map(([id, , fn]) => id + ":" + allLevels.filter(fn).length).join(",");
  if (box.dataset.sig === sig) return;
  box.dataset.sig = sig;
  box.hidden = allLevels.length === 0;
  box.innerHTML = filters.map(([id, label, fn, own]) => {
    const n = allLevels.filter(fn).length;
    if (id !== "all" && id !== levelFilter && n === 0) return "";
    const text = own ? `<span data-no-i18n>${escapeHtml(label)}</span>` : label;
    return `<button type="button" class="lvl-chip${own ? " cat" : ""}${id === levelFilter ? " on" : ""}" data-level-filter="${escapeHtml(id)}" aria-pressed="${id === levelFilter}">${text}<span class="n">${n}</span></button>`;
  }).join("");
}

// "Move to" choices: no category, each category, or a new one.
function categoryOptions(current) {
  const own = levelCategories()
    .map((c) => `<option value="${escapeHtml(c)}" data-no-i18n${c === current ? " selected" : ""}>${escapeHtml(c)}</option>`)
    .join("");
  return `<option value=""${current ? "" : " selected"}>No category</option>${own}<option value="__new__">New category...</option>`;
}

function renderLevelMoveBar() {
  $("lvl-select-btn").classList.toggle("on", levelSelectMode);
  $("lvl-move").hidden = !levelSelectMode;
  if (!levelSelectMode) return;
  $("lvl-move-n").textContent = `Selected: ${pickedLevels.size}`;
  $("lvl-move-btn").disabled = pickedLevels.size === 0;
  const sel = $("lvl-move-cat");
  const sig = JSON.stringify(levelCategories());
  if (sel.dataset.sig !== sig) {
    const keep = sel.value;
    sel.dataset.sig = sig;
    sel.innerHTML = categoryOptions(keep);
  }
}

// (One for all: localeCompare makes its own for every two names, on every refresh.)
const levelNames = new Intl.Collator(undefined, { sensitivity: "base" });
function sortLevels(levels, how) {
  const by = LEVEL_SORTS[how] || LEVEL_SORTS.name;
  return [...levels].sort(
    (a, b) =>
      (b.favorite ? 1 : 0) - (a.favorite ? 1 : 0) ||
      by(a, b) ||
      levelNames.compare(a.name, b.name)
  );
}

// Pointercrate and AREDL positions (Level settings > Show demon list positions): one
// detail each in the row's line.
function levelListTxt(lists) {
  if (!lists) return [];
  const out = [];
  if (typeof lists.pc === "number") {
    const what = lists.pc_part === "legacy" ? "Pointercrate legacy"
      : lists.pc_part === "extended" ? `#${lists.pc} Pointercrate (extended)` : `#${lists.pc} Pointercrate`;
    const title = typeof lists.pc_req === "number" ? `Pointercrate takes records from ${lists.pc_req}%` : "Pointercrate";
    out.push(`<span class="lvl-rank" title="${escapeHtml(title)}">${escapeHtml(what)}</span>`);
  }
  if (typeof lists.aredl === "number") {
    const what = lists.aredl_legacy ? "AREDL legacy" : `#${lists.aredl} AREDL`;
    out.push(`<span class="lvl-rank" title="All Rated Extreme Demons List">${escapeHtml(what)}</span>`);
  }
  return out;
}

function renderDemonLists(state) {
  const d = state.demon_lists || {};
  let text = "";
  if (d.enabled) {
    if (d.error) text = d.error;
    else if (d.busy && !d.at) text = "Downloading the lists…";
    else if (d.at) text = `Lists updated ${timeAgo(d.at)}.`;
  }
  const el = $("lists-status");
  if (el.textContent !== text) el.textContent = text;
  el.classList.toggle("bad", Boolean(d.enabled && d.error));
}

function renderLevels(allLevels) {
  const list = $("lvl-list");
  // Not on the Levels tab: drawn when it's opened (showPage), not on every refresh behind it. What
  // was drawn last is kept: opening the tab only draws again if something changed (the signature).
  if (!$("view-levels").classList.contains("on") && !levelsPreloading) return;
  const query = ($("lvl-search").value || "").trim().toLowerCase();
  const sortSel = $("lvl-sort");
  const how = (latestState && latestState.cfg && latestState.cfg.levels_sort) || "name";
  if (document.activeElement !== sortSel && sortSel.value !== how) sortSel.value = how;
  const savedFilter = (latestState && latestState.cfg && latestState.cfg.levels_filter) || "all";
  if (levelFilter === null || savedFilter !== savedLevelFilter) levelFilter = savedFilter;
  savedLevelFilter = savedFilter;
  const chip = (levelFilterList().find(([id]) => id === levelFilter) || LEVEL_FILTERS[0])[2];
  renderLevelMoveBar();
  renderLevelChips(allLevels);
  const filtered = allLevels.filter(
    (l) => chip(l) && (!query || l.name.toLowerCase().includes(query) || String(l.level_id || "").includes(query))
  );
  const levels = sortLevels(filtered, sortSel.value || how);
  // A new search, filter or order starts from the top again, with the first rows.
  const shownFor = query + "|" + levelFilter + "|" + (sortSel.value || how);
  if (shownFor !== levelsShownFor) {
    levelsShownFor = shownFor;
    levelsShown = LEVELS_BATCH;
  }
  // Startpos copies go under the level they're a copy of (when it's in the list too).
  const shownKeys = new Set(levels.map((l) => l.key));
  const kids = {};
  const top = [];
  const parentOf = {};
  levels.forEach((l) => (parentOf[l.key] = l.parent));
  levels.forEach((l) => {
    // One level of grouping: a copy whose level is itself under another stays at the top (never hidden).
    if (l.parent && shownKeys.has(l.parent) && !parentOf[l.parent]) (kids[l.parent] = kids[l.parent] || []).push(l);
    else top.push(l);
  });
  const rows = [];
  top.forEach((l) => {
    const mine = kids[l.key] || [];
    // Open when you chose to, while searching, or while you're playing one of them.
    const open = mine.length > 0 && (openGroups.has(l.key) || Boolean(query) || mine.some((c) => c.active));
    rows.push({ l, child: false, count: mine.length, open });
    if (open) mine.forEach((c) => rows.push({ l: c, child: true, count: 0, open: false }));
  });
  $("lvl-empty").hidden = allLevels.length > 0;
  $("lvl-cols").hidden = levels.length === 0;
  $("lvl-nomatch").hidden = !(allLevels.length > 0 && levels.length === 0);
  // Only rebuild when something changed, and never while the user is typing in a row.
  const targets = (latestState && latestState.targets) || [];
  const cats = levelCategories();
  const sig =
    JSON.stringify(levels) +
    "|" + armedDeleteKey + "|" + armedResetKey + "|" + query + "|" + levelFilter + "|" + (sortSel.value || how) + "|" + editingAppsKey + "|" + [...appsDraft].sort().join(",") +
    "|" + targets.map((t) => t.process_name).join(",") + "|" + [...openGroups].sort().join(",") +
    "|" + JSON.stringify(cats) + "|" + [...closedCats].sort().join(",") + "|" + [...hiddenCats].sort().join(",") + "|" + levelSelectMode + "|" + [...pickedLevels].sort().join(",") +
    "|" + renamingCat + "|" + armedCatDelete + "|" + JSON.stringify((latestState && latestState.level_category_settings) || {}) +
    "|" + [...catSettingsOpen].sort().join(",") + "|" + levelMenuKey + "|" + addonsLevelSig() + "|" + levelsShown;
  const typing =
    document.activeElement && list.contains(document.activeElement) &&
    document.activeElement.matches("input[data-level-threshold], input[data-level-until], input[data-cat-rename-inp], input[data-cat-threshold]");
  if (sig === levelsSignature || typing) return;
  levelsSignature = sig;
  // Levels a startpos copy can go under: every level that isn't a copy itself.
  levelParentChoices = allLevels
    .filter((p) => !p.startpos)
    .sort((a, b) => levelNames.compare(a.name, b.name))
    .map((p) => [p.key, p.name]);
  // Only so many rows (the one being played always): "Show more" (or scrolling to it) adds more.
  let budget = levelsShown;
  let cut = 0;
  const take = (items) => items.filter((r) => {
    if (budget > 0 || r.l.active) {
      budget -= 1;
      return true;
    }
    cut += 1;
    return false;
  });
  const moreRows = () => cut
    ? `<button type="button" class="lvl-more-rows" data-level-more-rows>Show more levels <span class="n">${cut} more</span></button>`
    : "";
  const rowHtml = ({ l, child, count, open }) => {
      const key = escapeHtml(l.key);
      const group = count
        ? `<button type="button" class="lvl-group-btn${open ? " open" : ""}" data-level-group aria-expanded="${open}" title="${open ? "Hide" : "Show"} its startpos copies"><svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 4l4 4-4 4"/></svg>${count} startpos</button>`
        : "";
      const spTag = l.startpos ? '<span class="lvl-sp-tag" title="A startpos copy of a level">Startpos</span>' : "";
      // "Group under": on startpos copies (and anything put under a level by hand).
      let groupPick = "";
      if (l.startpos || l.parent_choice) {
        const choice = l.parent_choice || "";
        // Only the chosen level for now: the rest are put in when the menu is opened (levelParentMenu).
        const chosen = choice && choice !== "none" ? levelParentChoices.find(([k]) => k === choice) : null;
        const opts = chosen ? `<option value="${escapeHtml(chosen[0])}" selected>${escapeHtml(chosen[1])}</option>` : "";
        const autoName = !choice && l.parent ? (allLevels.find((p) => p.key === l.parent) || {}).name : "";
        // Its own line: inline, a long level name pushed the list out of the row.
        groupPick = `<label class="lvl-under" title="Which level this startpos copy is listed under"><span>Under</span><select data-level-parent aria-label="Group ${escapeHtml(l.name)} under">
            <option value=""${choice ? "" : " selected"}>${autoName ? `${escapeHtml(autoName)} (auto)` : "Automatic"}</option>
            <option value="none"${choice === "none" ? " selected" : ""}>Nothing (on its own)</option>${opts}</select></label>`;
      }
      const armed = armedDeleteKey === l.key;
      const apps = l.has_apps
        ? l.app_count === 1 ? "1 app" : `${l.app_count} apps`
        : l.cat_apps !== null && l.cat_apps !== undefined
        ? l.cat_apps === 1 ? "1 app from its category" : `${l.cat_apps} apps from its category`
        : "Current apps";
      const catPct = l.cat_threshold !== null && l.cat_threshold !== undefined ? Number(l.cat_threshold) : null;
      const catTitle = catPct === null ? "" : `${catPct}% from its category. Type a % to give it its own.`;
      // A line of details: each item stays in one piece, lines only break between
      // items, and the CSS hides the dot in front of whichever item starts a line.
      const bits = (items, cls = "") =>
        `<span class="lvl-line${cls ? " " + cls : ""}"><span class="lvl-bits">${items
            .filter(Boolean)
            .map((html) => `<span class="bit">${html}</span>`)
            .join("")}</span></span>`;
      const idTxt = l.level_id ? `ID ${escapeHtml(l.level_id)}` : "No ID";
      const listTxt = levelListTxt(l.lists);
      const isDemon = (l.difficulty || "").endsWith("_demon");
      const diffBits = [
        l.stars !== null && l.stars !== undefined && l.stars > 0 ? `★${Number(l.stars)}` : "",
        l.difficulty_name ? escapeHtml(l.difficulty_name) : "",
      ].filter(Boolean);
      const diffTxt = diffBits.length
        ? `<span class="lvl-diff${isDemon ? " demon" : ""}" title="Difficulty and stars, from game memory or the online level lookup">${diffBits.join(" ")}</span>`
        : "";
      // Rounded down, so 99.99% never reads "100%" (it isn't a completion).
      const bestTxt = (v) => { const n = Math.floor(Number(v) * 100 + 1e-6) / 100; return `${Number.isInteger(n) ? n : n.toFixed(2)}%`; };
      const statsTxt =
        l.best || l.attempts || l.practice_best || l.coins
          ? bits(
              [
                l.best || l.attempts || l.practice_best
                  ? `<span${l.stats_from_game ? ' title="From Geometry Dash"' : ""}>Best ${bestTxt(l.best)}</span>` : "",
                l.attempts ? `${l.attempts} ${l.attempts === 1 ? "attempt" : "attempts"}` : "",
                l.practice_best ? `Practice ${bestTxt(l.practice_best)}` : "",
                coinsHtml(l.coins),
              ],
              "lvl-stats",
            )
          : "";
      const face = l.difficulty ? faceTag(l.difficulty, "lvl-face", l.difficulty_name) : "";
      const fav = `<button type="button" class="lvl-fav${l.favorite ? " on" : ""}" data-level-fav aria-pressed="${l.favorite ? "true" : "false"}" title="${l.favorite ? "Remove from favorites" : "Favorite: keep at the top"}" aria-label="${l.favorite ? "Remove" : "Add"} ${escapeHtml(l.name)} ${l.favorite ? "from" : "to"} favorites"><svg viewBox="0 0 16 16" stroke="currentColor" stroke-width="1.3" stroke-linejoin="round" fill="none"><path d="M8 1.8l1.9 3.9 4.3.6-3.1 3 .7 4.3L8 11.6l-3.8 2 .7-4.3-3.1-3 4.3-.6z"/></svg></button>`;
      const pick = levelSelectMode
        ? `<input type="checkbox" class="lvl-pick" data-level-pick${pickedLevels.has(l.key) ? " checked" : ""} aria-label="Select ${escapeHtml(l.name)}" />`
        : "";
      const catPick = cats.length
        ? `<label class="lvl-under lvl-cat-pick" title="The category this level is listed under"><span>Category</span><select data-level-cat aria-label="Category for ${escapeHtml(l.name)}">${categoryOptions(l.category || "")}</select></label>`
        : "";
      return `<div class="lvl-row${l.enabled ? "" : " off"}${l.active ? " active" : ""}${l.favorite ? " fav" : ""}${child ? " child" : ""}${open ? " group-open" : ""}${levelMenuKey === l.key ? " menu-open" : ""}" data-key="${key}">
          ${pick}${fav}${face}<div class="lvl-main">
            <b title="${escapeHtml(l.name)}">${spTag}<span class="lvl-name">${escapeHtml(l.name)}</span>${group}</b>
            ${bits([
              l.active ? "<em>Playing now</em>" : "",
              diffTxt,
              idTxt,
              ...listTxt,
              ...addonsLevelBits(l),
              `<button type="button" class="lvl-apps-btn" data-level-apps title="Choose which apps this level mutes">${apps}</button>`,
            ])}
            ${statsTxt}${groupPick}${child ? "" : catPick}
          </div>
          <div class="lvl-zone" title="Mute from the first % until the second. 100 keeps it muted to the end; empty uses your overall setting.">
            <div class="val lvl-pct"><input class="inp" data-level-threshold value="${l.threshold === null || l.threshold === undefined ? "" : Number(l.threshold)}" placeholder="${catPct === null ? "—" : catPct}"${catTitle ? ` title="${escapeHtml(catTitle)}"` : ""} aria-label="Threshold for ${escapeHtml(l.name)}" /><span class="unit">%</span></div>
            <span class="to">to</span>
            <div class="val lvl-pct"><input class="inp" data-level-until value="${l.until === null || l.until === undefined ? "" : Number(l.until)}" placeholder="end" aria-label="Unmute again at, for ${escapeHtml(l.name)}" /><span class="unit">%</span></div>
          </div>
          <button type="button" class="toggle${l.enabled ? " on" : ""}" data-level-toggle aria-label="Use settings for ${escapeHtml(l.name)}"></button>
          <div class="lvl-more-wrap">
            <button type="button" class="lvl-more${levelMenuKey === l.key ? " on" : ""}" data-level-menu aria-haspopup="menu" aria-expanded="${levelMenuKey === l.key}" aria-label="More for ${escapeHtml(l.name)}" title="More"><svg viewBox="0 0 16 16" fill="currentColor" aria-hidden="true"><circle cx="3.5" cy="8" r="1.3"/><circle cx="8" cy="8" r="1.3"/><circle cx="12.5" cy="8" r="1.3"/></svg></button>
            ${levelMenuKey === l.key ? `<div class="lvl-menu" role="menu">
              ${l.best || l.attempts || l.practice_best ? `<button type="button" role="menuitem" class="${armedResetKey === l.key ? "armed" : ""}" data-level-reset title="Clear this level's best % and attempts">${armedResetKey === l.key ? "Click again to reset" : "Reset stats"}</button>` : ""}
              <button type="button" role="menuitem" class="danger${armed ? " armed" : ""}" data-level-delete>${armed ? "Click again to remove" : "Remove level"}</button>
            </div>` : ""}
          </div>
        </div>${editingAppsKey === l.key ? renderAppsPicker(l, targets) : ""}`;
  };

  // Hidden categories: a line under the list to show each one again.
  const hiddenNow = cats.filter((c) => hiddenCats.has(c));
  const hidBox = $("lvl-hidden-cats");
  hidBox.hidden = !hiddenNow.length;
  hidBox.innerHTML = hiddenNow.length
    ? `<span>${hiddenNow.length === 1 ? "1 hidden category:" : `${hiddenNow.length} hidden categories:`}</span>` +
      hiddenNow.map((c) => `<button type="button" class="lvl-chip cat" data-cat-unhide="${escapeHtml(c)}" title="Show it again"><span data-no-i18n>${escapeHtml(c)}</span><span class="n">Show</span></button>`).join("")
    : "";

  // With categories (and not one category's filter): a section per category, folded
  // or open, then "No category". Startpos copies stay with their level.
  if (!cats.length || levelFilter.startsWith("cat:")) {
    fillLevelList(list, [...take(rows).map(rowHtml), moreRows()]);
    watchMoreRows();
    return;
  }
  const sections = new Map([...cats, ""].map((c) => [c, []]));
  let section = "";
  rows.forEach((r) => {
    if (!r.child) section = sections.has(r.l.category || "") ? r.l.category || "" : "";
    sections.get(section).push(r);
  });
  const allShown = levelFilter === "all" && !query;
  const parts = [...sections.entries()]
    .flatMap(([name, items]) => {
      if (!items.length && !(name && allShown)) return [];
      if (name && hiddenCats.has(name) && !query) return [];   // hidden (search still finds its levels)
      const open = !closedCats.has(name) || Boolean(query) || items.some((r) => r.l.active);
      const label = name ? `<span class="lvl-cat-name" data-no-i18n>${escapeHtml(name)}</span>` : `<span class="lvl-cat-name">No category</span>`;
      let acts = "";
      if (name && renamingCat === name) {
        acts = `<input class="inp lvl-cat-rename" data-cat-rename-inp value="${escapeHtml(name)}" maxlength="40" aria-label="New name for ${escapeHtml(name)}" />`;
      } else if (name) {
        const armed = armedCatDelete === name;
        const at = cats.indexOf(name);
        acts = `<button type="button" class="lvl-cat-act" data-cat-hide title="Hide this category from the list (its levels still mute)">Hide</button><button type="button" class="lvl-cat-act lvl-cat-move" data-cat-up title="Move up"${at <= 0 ? " disabled" : ""} aria-label="Move ${escapeHtml(name)} up"><svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 10l4-4 4 4"/></svg></button><button type="button" class="lvl-cat-act lvl-cat-move" data-cat-down title="Move down"${at >= cats.length - 1 ? " disabled" : ""} aria-label="Move ${escapeHtml(name)} down"><svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 6l4 4 4-4"/></svg></button><button type="button" class="lvl-cat-act${catSettingsOpen.has(name) ? " on" : ""}" data-cat-settings title="A % and apps for this category's levels">Settings</button><button type="button" class="lvl-cat-act" data-cat-rename>Rename</button><button type="button" class="lvl-cat-act${armed ? " armed" : ""}" data-cat-delete title="Its levels stay, with no category">${armed ? "Click again to remove" : "Remove"}</button>`;
      }
      let settings = "";
      if (name && catSettingsOpen.has(name)) {
        const set = ((latestState && latestState.level_category_settings) || {})[name] || {};
        const pct = typeof set.mute_at_percent === "number" ? set.mute_at_percent : "";
        const appList = Array.isArray(set.selected_apps) ? set.selected_apps : null;
        const appsLabel = appList === null ? "Current apps" : appList.length === 1 ? "1 app" : `${appList.length} apps`;
        const ckey = "cat:" + name;
        settings = `<div class="lvl-cat-set" data-cat="${escapeHtml(name)}">
            <span class="lvl-cat-set-l">Levels here with no % or apps of their own use:</span>
            <span class="lvl-cat-set-f"><span>Mute at</span><span class="val lvl-pct"><input class="inp" data-cat-threshold value="${pct}" placeholder="—" aria-label="Mute % for ${escapeHtml(name)}" /><span class="unit">%</span></span></span>
            <button type="button" class="lvl-apps-btn" data-cat-apps title="Choose which apps this category's levels mute">${appsLabel}</button>
          </div>${editingAppsKey === ckey ? renderAppsPicker({ key: ckey, name, apps: appList || [] }, targets) : ""}`;
      }
      if (levelSelectMode && items.length) acts += `<button type="button" class="lvl-cat-act" data-cat-pickall>Select all</button>`;
      const counted = items.filter((r) => !r.child).length;   // levels, not their startpos copies
      return [`<div class="lvl-cat-head${open ? " open" : ""}" data-cat="${escapeHtml(name)}">
          <button type="button" class="lvl-cat-toggle" data-cat-toggle aria-expanded="${open}"><svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 4l4 4-4 4"/></svg>${label}<span class="n">${counted}</span></button>
          <span class="lvl-cat-acts">${acts}</span>
        </div>${settings}`, ...(open ? take(items).map(rowHtml) : []), open && !items.length ? '<div class="lvl-cat-empty">No levels here yet. Pick this category on a level, or use Select to move several.</div>' : ""];
    });
  fillLevelList(list, [...parts, moreRows()]);
  watchMoreRows();
}

// The list's parts (a level's row, a category's heading...) as they were put on the page. Only the
// ones that say something else now are made again: making hundreds of rows for a change to one of
// them (or to add more at the end) stopped the scrolling for a moment.
let levelParts = [];   // [{ html, nodes }]
const levelTouched = new WeakSet();   // parts clicked or typed in: they may not show what their html says any more
function levelTouch(e) {
  let el = e.target;
  while (el && el.parentNode !== e.currentTarget) el = el.parentNode;
  if (el) levelTouched.add(el);
}
function fillLevelList(list, htmls) {
  const have = new Map();
  levelParts.forEach((p) => {
    if (p.nodes.every((n) => n.parentNode === list && !levelTouched.has(n))) have.set(p.html, p);
  });
  const next = htmls.filter(Boolean).map((html) => {
    const same = have.get(html);
    if (same) {
      have.delete(html);
      return same;
    }
    const box = document.createElement("template");
    box.innerHTML = html;
    return { html, nodes: [...box.content.children] };
  });
  const keep = new Set(next.flatMap((p) => p.nodes));
  [...list.childNodes].forEach((n) => {
    if (!keep.has(n)) n.remove();
  });
  let at = list.firstChild;
  keep.forEach((n) => {
    if (n === at) at = at.nextSibling;
    else list.insertBefore(n, at);
  });
  levelParts = next;
}

// More rows of the Levels list as "Show more levels" scrolls into view (or is clicked).
let moreRowsWatch = null;
function showMoreLevels() {
  levelsShown += LEVELS_MORE;
  if (latestState) renderLevels(latestState.levels || []);
}
function watchMoreRows() {
  if (moreRowsWatch) moreRowsWatch.disconnect();
  const btn = document.querySelector("#lvl-list [data-level-more-rows]");
  if (!btn || typeof IntersectionObserver === "undefined") return;
  moreRowsWatch = new IntersectionObserver((seen) => {
    if (seen.some((e) => e.isIntersecting)) {
      moreRowsWatch.disconnect();
      setTimeout(showMoreLevels, 0);
    }
  }, { root: btn.closest(".main-scroll"), rootMargin: "1500px" });   // (well before you get there)
  moreRowsWatch.observe(btn);
}
// A startpos copy's "Under" menu, when it's opened: every level it can go under.
function levelParentMenu(sel) {
  if (sel.dataset.filled) return;
  sel.dataset.filled = "1";
  const row = sel.closest("[data-key]");
  const own = row ? row.dataset.key : "";
  const keep = sel.value;
  [...sel.options].slice(2).forEach((o) => o.remove());   // (after "Automatic" and "Nothing")
  const opts = levelParentChoices
    .filter(([k]) => k !== own)
    .map(([k, name]) => { const o = document.createElement("option"); o.value = k; o.textContent = name; return o; });
  sel.append(...opts);
  sel.value = keep;
}

// Game memory tab: what's being read right now.
function renderMemoryLive(mem) {
  const live = mem.accepted ? mem.live : null;
  $("mem-live").classList.toggle("locked", !mem.accepted);
  $("mem-live-empty").hidden = Boolean(live);
  $("mem-live-body").hidden = !live;
  if (!live) return;
  const sig = JSON.stringify(live) + "|" + Object.keys(diffIcons).length;
  if ($("mem-live-body").dataset.sig === sig) return;
  $("mem-live-body").dataset.sig = sig;
  $("mem-live-name").textContent = live.name || "(no name)";
  const sub = [];
  if (live.level_id) sub.push(`ID ${live.level_id}`);
  if (live.difficulty_name) sub.push(live.difficulty_name);
  if (live.stars) sub.push(`★${live.stars}`);
  $("mem-live-sub").textContent = sub.join(" · ");
  const src = live.difficulty ? diffIcons[live.difficulty] : "";
  $("mem-live-face").hidden = !src;
  if (src) $("mem-live-face").src = src;
  const cell = (label, value) =>
    `<div class="mem-live-cell"><span>${escapeHtml(label)}</span><b>${value === null || value === undefined ? "—" : escapeHtml(String(value))}</b></div>`;
  const pct = (v) => (v === null || v === undefined ? null : `${v}%`);
  $("mem-live-grid").innerHTML = [
    cell("Now", live.percent === null || live.percent === undefined ? null : `${Number(live.percent).toFixed(2)}%`),
    cell("Best", pct(live.best)),
    cell("Practice best", pct(live.practice_best)),
    cell("Attempts", live.attempts),
    cell("Stars", live.stars),
    cell("Difficulty", live.difficulty_name || null),
  ].join("");
}

// Starting % for each difficulty (Settings), used when a level is auto-added.
function renderDifficultyPercents(state, levelsOn) {
  const box = $("set-diff-pcts");
  const cfg = state.cfg || {};
  box.hidden = !levelsOn;
  box.classList.toggle("off", !cfg.level_difficulty_start);
  if (box.contains(document.activeElement)) return;  // don't overwrite what's being typed
  const rows = state.difficulties || [];
  const sig = JSON.stringify(rows);
  if (box.dataset.sig === sig) return;
  box.dataset.sig = sig;
  box.innerHTML = rows
    .map((d) => {
      const v = d.start_pct === null || d.start_pct === undefined ? "" : Number(d.start_pct);
      return `<label class="diff-pct"><span>${faceImg(d.id, "diff-face", d.name)}${escapeHtml(d.name)}</span><span class="val"><input class="inp" data-diff-key="${escapeHtml(d.id)}" value="${v}" placeholder="—" inputmode="decimal" aria-label="Starting % for ${escapeHtml(d.name)}" /><span class="unit">%</span></span></label>`;
    })
    .join("");
}

function renderAppsPicker(level, targets) {
  const names = new Map();
  targets.forEach((t) => names.set(t.process_name.toLowerCase(), t.display_name || t.process_name));
  // Keep apps the level already has even if they aren't open right now.
  (level.apps || []).forEach((a) => {
    if (!names.has(a)) names.set(a, a + " (not open)");
  });
  const items = [...names.entries()].sort((a, b) => a[1].localeCompare(b[1]));
  const rows = items.length
    ? items
        .map(
          ([proc, label]) =>
            `<label class="lvl-app"><input type="checkbox" data-app-proc="${escapeHtml(proc)}"${
                appsDraft.has(proc) ? " checked" : ""
              } /><span>${escapeHtml(label)}</span></label>`
        )
        .join("")
    : '<div class="lvl-apps-empty">No apps with open windows found. Open the apps you want muted, then try again.</div>';
  return `<div class="lvl-apps" data-key="${escapeHtml(level.key)}">
      <div class="lvl-apps-head">Apps muted for <b>${escapeHtml(level.name)}</b></div>
      <div class="lvl-apps-list">${rows}</div>
      <div class="lvl-apps-actions">
        <button type="button" class="btn primary sm" data-apps-save>Save apps</button>
        <button type="button" class="btn ghost sm" data-apps-clear title="This level won't change which apps are selected">Use my current apps</button>
        <button type="button" class="btn ghost sm" data-apps-cancel>Cancel</button>
      </div>
    </div>`;
}

