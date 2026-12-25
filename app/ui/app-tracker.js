// GD Quiet page script: Tracker tab (your levels in a Google Sheet).

let trackerTimer = null;
let trackerLast = null;

async function trackerCall(fn) {
  try {
    if (!api()) return;
    const t = await fn(api());
    if (t) renderTracker(t);
    if (api().get_state) applyState(await api().get_state(wantPreview(), true));
  } catch (_) {}
}

async function trackerLoop() {
  clearTimeout(trackerTimer);
  if (!$("view-tracker").classList.contains("on")) return;
  tkSpinStart();
  try {
    if (api() && api().get_tracker && !pageHidden()) renderTracker(await api().get_tracker());
  } catch (_) {}
  // Quicker while something's happening (signing in, making or syncing a sheet).
  trackerTimer = setTimeout(trackerLoop, trackerLast && (trackerLast.busy || trackerLast.signing_in) ? 700 : 3000);
}

function tkStep(box, n, title) {
  const head = hrEl("div", undefined, "tk-head");
  head.appendChild(hrEl("span", String(n), "step-n"));
  head.appendChild(hrEl("span", title));
  box.appendChild(head);
}

function tkRow() { return hrEl("div", undefined, "tk-row"); }

function tkInput(placeholder, label, value) {
  const i = hrEl("input", undefined, "inp");
  i.placeholder = placeholder;
  i.setAttribute("aria-label", label);
  if (value) i.value = value;
  return i;
}

function renderTracker(t) {
  trackerLast = t;
  tkHero(t);
  const sig = JSON.stringify([t.configured, t.connected, t.signing_in, t.sheet, t.tabs, t.busy]);
  const google = $("tk-google"), sheet = $("tk-sheet"), sync = $("tk-sync");
  if (google.dataset.sig !== sig) {
    google.dataset.sig = sig;
    // 1. Google account
    google.textContent = "";
    tkStep(google, 1, "Connect Google");
    if (!t.configured) {
      google.appendChild(hrEl("span", "Google sign-in isn't set up in this version of GD Quiet yet.", "sub-desc"));
    } else if (t.signing_in) {
      google.appendChild(hrEl("span", "Finish signing in on Google's page (it opened in your browser).", "sub-desc"));
      google.appendChild(hrButton("Cancel", "btn ghost sm", () => trackerCall((a) => a.tracker_cancel_sign_in())));
    } else if (t.connected) {
      const row = tkRow();
      row.appendChild(hrEl("span", "Connected to your Google account.", "sub-desc"));
      row.appendChild(hrButton("Disconnect", "btn ghost sm", () => trackerCall((a) => a.tracker_disconnect_google())));
      google.appendChild(row);
    } else {
      google.appendChild(hrEl("span", "GD Quiet asks Google for permission to edit your spreadsheets, so it can fill in your levels.", "sub-desc"));
      google.appendChild(hrButton("Connect Google", "btn primary sm", () => trackerCall((a) => a.tracker_connect_google())));
    }

    // 2. The sheet
    sheet.textContent = "";
    tkStep(sheet, 2, "Pick your sheet");
    sheet.classList.toggle("off", !t.connected);
    if (!t.connected) {
      sheet.appendChild(hrEl("span", "Connect Google first.", "sub-desc"));
    } else if (t.sheet.id) {
      const row = tkRow();
      row.appendChild(hrEl("span", `${t.sheet.title || "Your sheet"}${t.sheet.tab ? `, tab "${t.sheet.tab}"` : ""}`, "tk-sheet-name"));
      row.appendChild(hrButton("Open", "btn ghost sm", () => trackerCall((a) => a.tracker_open_sheet())));
      row.appendChild(hrButton("Use a different sheet", "btn ghost sm", () => trackerCall((a) => a.tracker_forget_sheet())));
      sheet.appendChild(row);
      if ((t.tabs || []).length > 1) {
        const wrap = hrEl("div", undefined, "select-sm");
        const sel = hrEl("select", undefined, "inp");
        sel.setAttribute("aria-label", "Tab");
        t.tabs.forEach((name) => { const o = hrEl("option", name); o.value = name; o.selected = name === t.sheet.tab; sel.appendChild(o); });
        sel.addEventListener("change", () => trackerCall((a) => a.tracker_pick_tab(sel.value)));
        wrap.appendChild(sel);
        const r2 = tkRow();
        r2.appendChild(hrEl("span", "Tab:", "sub-desc"));
        r2.appendChild(wrap);
        sheet.appendChild(r2);
      }
    } else {
      sheet.appendChild(hrEl("span", "Make a new sheet from the GD Quiet template (Level, Best from 0, StartPOS best, Attempts, Difficulty, Status and Rated, with its formulas and colors):", "sub-desc"));
      const r1 = tkRow();
      const name = tkInput("GD Quiet levels", "New sheet's name");
      r1.appendChild(name);
      const make = hrButton(t.busy === "Making your sheet" ? "Making..." : "Make sheet", "btn primary sm",
        () => trackerCall((a) => a.tracker_create_sheet(name.value)));
      make.disabled = !!t.busy;
      r1.appendChild(make);
      sheet.appendChild(r1);
      sheet.appendChild(hrEl("span", "Or connect a sheet you already have (it needs a \"Level\" column in its first row):", "sub-desc"));
      const r2 = tkRow();
      const link = tkInput("https://docs.google.com/spreadsheets/d/...", "Link to your sheet");
      r2.appendChild(link);
      const use = hrButton(t.busy === "Connecting the sheet" ? "Connecting..." : "Connect", "btn sm",
        () => { const v = link.value; trackerCall((a) => a.tracker_use_sheet(v, "")); });
      use.disabled = !!t.busy;
      r2.appendChild(use);
      sheet.appendChild(r2);
    }

    // 3. Sync
    sync.textContent = "";
    tkStep(sync, 3, "Sync");
    const ready = t.connected && t.sheet.id;
    sync.classList.toggle("off", !ready);
    const row = tkRow();
    const now = hrButton(t.busy === "Syncing" ? "Syncing..." : "Sync now", "btn primary sm", () => trackerCall((a) => a.tracker_sync_now()));
    now.disabled = !ready || !!t.busy;
    const check = hrButton(t.busy === "Checking" ? "Checking..." : "Check what would change", "btn ghost sm", () => trackerCall((a) => a.tracker_preview()));
    check.disabled = !ready || !!t.busy;
    row.append(now, check);
    sync.appendChild(row);
    sync.appendChild(hrEl("span", "", "sub-desc tk-last"));
  }
  const last = sync.querySelector(".tk-last");
  if (last) {
    last.textContent = `${t.levels_wanted} of your ${t.levels_total} saved levels would get a row.`
      + (t.last_sync ? ` Last synced ${timeAgo(t.last_sync)}.` : "");
  }
  $("tk-status").textContent = t.busy ? `${t.busy}...` : (t.status || "");
  if (document.activeElement !== $("tk-add")) $("tk-add").value = t.add;
  if (document.activeElement !== $("tk-when")) $("tk-when").value = t.when;

  const list = $("tk-changes");
  const csig = JSON.stringify(t.changes);
  if (list.dataset.sig !== csig) {
    list.dataset.sig = csig;
    list.textContent = "";
    if (!(t.changes || []).length) list.appendChild(hrEl("div", "Changes GD Quiet makes to your sheet show here.", "hr-empty"));
    (t.changes || []).slice().reverse().forEach((c) => {
      const r = hrEl("div", undefined, "tk-change");
      r.appendChild(hrEl("span", `Row ${c.row}`, "r"));
      r.appendChild(hrEl("span", c.level, "n"));
      r.appendChild(hrEl("span", c.what.join(", "), "w"));
      list.appendChild(r);
    });
  }
}

function trackerBind() {
  tkBindBoard();
  $("tk-add").addEventListener("change", (e) => trackerCall(async (a) => { await a.set_setting("tracker_add", e.target.value); flashSaved(); return a.get_tracker(); }));
  $("tk-when").addEventListener("change", (e) => trackerCall(async (a) => { await a.set_setting("tracker_when", e.target.value); flashSaved(); return a.get_tracker(); }));
}

// ---- the top: your best levels as 3D bars on a spreadsheet board (drag to turn it) ----

const tkSpin = { rx: 58, rz: -36, vz: 0, drag: null, raf: 0, t0: 0 };
const tkReduce = window.matchMedia ? window.matchMedia("(prefers-reduced-motion: reduce)") : { matches: false };
// Where the bars stand on the board (a 4 x 2 grid of cells): the best four in the back row, so the
// shorter ones in front don't hide behind them.
const TK_SPOTS = [[1, 0], [2, 0], [0, 0], [3, 0], [1, 1], [2, 1], [0, 1], [3, 1]];
const TK_GHOST = [62, 48, 35, 27, 80, 55, 41, 22];
let tkBarsSig = "";

function tkBarColor(lv) {
  if (lv.beaten) return "gold";
  if (lv.best >= 75) return "green";
  if (lv.best >= 40) return "teal";
  return "blue";
}

function tkBars(top) {
  const ghost = !top.length;
  const sig = JSON.stringify(top);
  if (sig === tkBarsSig) return;
  tkBarsSig = sig;
  const box = $("tk-bars");
  const items = ghost ? TK_GHOST.map((best) => ({ best, ghost: true })) : top;
  box.replaceChildren(...items.map((lv, i) => {
    const bar = hrEl("div", undefined, `tk-bar ${lv.ghost ? "ghost" : tkBarColor(lv)}`);
    const [cx, cy] = TK_SPOTS[i];
    bar.style.left = `${20 + cx * 46}px`;
    bar.style.top = `${32 + cy * 60}px`;
    ["top", "front", "back", "left", "right"].forEach((f) => bar.appendChild(hrEl("i", undefined, `tk-f ${f}`)));
    if (!lv.ghost) {
      bar.addEventListener("pointerenter", () => {
        bar.classList.add("hot");
        $("tk-pick").textContent = lv.beaten
          ? `${lv.name}: beaten${lv.attempts ? `, ${lv.attempts.toLocaleString()} attempts` : ""}`
          : `${lv.name}: best ${lv.best}%${lv.attempts ? `, ${lv.attempts.toLocaleString()} attempts` : ""}`;
      });
      bar.addEventListener("pointerleave", () => { bar.classList.remove("hot"); tkPickDefault(); });
    }
    // Grows from the board (the height is a registered CSS number, so it animates).
    requestAnimationFrame(() => requestAnimationFrame(() => bar.style.setProperty("--h", String(Math.round(8 + lv.best * 0.72)))));
    return bar;
  }));
  tkPickDefault();
}

function tkPickDefault() {
  const t = trackerLast || {};
  $("tk-pick").textContent = (t.top || []).length
    ? "Your best levels, as bars: point at one to see it."
    : "Play a level with GD Quiet on and your best ones stand up here.";
}

function tkHero(t) {
  const hero = $("tk-hero");
  if (!hero) return;
  const ready = t.connected && t.sheet && t.sheet.id;
  const cls = t.busy ? "busy" : !ready ? "none" : !t.enabled ? "ready" : "ok";
  hero.className = `tk-hero ${cls}`;
  addonText("tk-hero-k", t.sheet && t.sheet.title ? `Google Sheets · ${t.sheet.title}` : "Your levels in Google Sheets");
  addonText("tk-hero-big", !t.configured ? "Google sign-in isn't set up in this version yet"
    : !t.connected ? "Connect Google to start your sheet"
      : !t.sheet.id ? "Pick a sheet for your levels"
        : t.busy ? `${t.busy}...`
          : !t.enabled ? "Your sheet is ready: turn on Keep my sheet updated"
            : t.last_sync ? "Your sheet is up to date" : "Ready for its first sync");
  const done = [!!t.connected, !!ready, !!(ready && t.last_sync)];
  const now = done.indexOf(false);
  document.querySelectorAll("#tk-rail .tk-node").forEach((n, i) => {
    n.classList.toggle("done", done[i]);
    n.classList.toggle("now", i === now);
  });
  document.querySelectorAll("#tk-rail .tk-link").forEach((l, i) => l.classList.toggle("done", done[i] && done[i + 1]));
  addonText("tk-stat-levels", (t.levels_total || 0).toLocaleString());
  addonText("tk-stat-rows", (t.levels_wanted || 0).toLocaleString());
  addonText("tk-stat-beaten", (t.levels_beaten || 0).toLocaleString());
  addonText("tk-stat-sync", t.last_sync ? timeAgo(t.last_sync) : "never");
  tkBars(t.top || []);
}

function tkApply() {
  const b = $("tk-board");
  if (b) b.style.transform = `rotateX(${tkSpin.rx.toFixed(2)}deg) rotateZ(${tkSpin.rz.toFixed(2)}deg)`;
}

function tkFrame(ts) {
  tkSpin.raf = 0;
  if (!$("view-tracker").classList.contains("on") || pageHidden()) return;
  if (!tkSpin.drag) {
    if (Math.abs(tkSpin.vz) > 0.02) {
      tkSpin.rz += tkSpin.vz;
      tkSpin.vz *= 0.95;   // (a flick spins it, then it slows down)
    } else if (!tkReduce.matches) {
      // At rest it sways gently, so it reads as 3D without turning away from you.
      tkSpin.t0 = tkSpin.t0 || ts;
      const want = -36 + Math.sin((ts - tkSpin.t0) / 2600) * 9;
      tkSpin.rz += (want - tkSpin.rz) * 0.02;
    }
  }
  tkApply();
  tkSpin.raf = requestAnimationFrame(tkFrame);
}

function tkSpinStart() {
  tkApply();
  if (!tkSpin.raf) tkSpin.raf = requestAnimationFrame(tkFrame);
}

function tkBindBoard() {
  const scene = $("tk-scene");
  if (!scene) return;
  scene.addEventListener("pointerdown", (e) => {
    tkSpin.drag = { x: e.clientX, y: e.clientY, t: performance.now() };
    tkSpin.vz = 0;
    scene.setPointerCapture(e.pointerId);
    scene.classList.add("grab");
  });
  scene.addEventListener("pointermove", (e) => {
    const d = tkSpin.drag;
    if (!d) return;
    const dx = e.clientX - d.x, dy = e.clientY - d.y;
    tkSpin.rz += dx * 0.45;
    tkSpin.rx = Math.max(25, Math.min(78, tkSpin.rx - dy * 0.3));
    const dt = Math.max(1, performance.now() - d.t);
    tkSpin.vz = (dx * 0.45) / dt * 16;
    tkSpin.drag = { x: e.clientX, y: e.clientY, t: performance.now() };
    tkApply();
  });
  const end = () => { tkSpin.drag = null; tkSpin.t0 = 0; scene.classList.remove("grab"); };
  scene.addEventListener("pointerup", end);
  scene.addEventListener("pointercancel", end);
  scene.addEventListener("dblclick", () => { tkSpin.rx = 58; tkSpin.rz = -36; tkSpin.vz = 0; tkApply(); });
}
