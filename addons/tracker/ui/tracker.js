// GD Quiet's Tracker add-on (trk_tracker.py): your levels in a Google Sheet.

let trkTimer = null;
let trkLast = null;

async function trkCall(method, ...args) {
  try {
    if (!api()) return;
    trkRender(await addonCall("tracker", method, ...args));
    applyState(await api().get_state(wantPreview(), true));   // (connecting a sheet turns the switch on)
  } catch (_) {}
}

async function trkLoad() {
  trkRender(await addonCall("tracker", "state"));
}

async function trkLoop() {
  clearTimeout(trkTimer);
  if (navCurrent() !== "tracker") return;
  trkSpinStart();
  try {
    if (!pageHidden()) await trkLoad();
  } catch (_) {}
  // Quicker while something's happening (signing in, making or syncing a sheet).
  trkTimer = setTimeout(trkLoop, trkLast && (trkLast.busy || trkLast.signing_in) ? 700 : 3000);
}

function trkStep(box, n, title) {
  const head = hrEl("div", undefined, "trk-head");
  head.append(hrEl("span", String(n), "step-n"), hrEl("span", title));
  box.append(head);
}

function trkRow() { return hrEl("div", undefined, "trk-row"); }

// A name (a level's, the sheet's) stays as it is in every language.
function trkName(text, cls) {
  const name = hrEl("span", text, cls);
  name.dataset.noI18n = "";
  return name;
}

function trkInput(placeholder, label) {
  const i = hrEl("input", undefined, "inp");
  i.placeholder = placeholder;
  i.setAttribute("aria-label", label);
  return i;
}

function trkGoogle(t) {
  const box = $("trk-google");
  box.textContent = "";
  trkStep(box, 1, "Connect Google");
  if (!t.configured) {
    box.append(hrEl("span", "Google sign-in isn't set up in this version of GD Quiet yet.", "sub-desc"));
  } else if (t.signing_in) {
    box.append(hrEl("span", t.picking ? "Pick your sheet on Google's page (it opened in your browser)."
      : "Finish signing in on Google's page (it opened in your browser).", "sub-desc"),
      hrButton("Cancel", "btn ghost sm", () => trkCall("cancel_sign_in")));
  } else if (t.connected) {
    const row = trkRow();
    row.append(hrEl("span", "Connected to your Google account.", "sub-desc"),
      hrButton("Disconnect", "btn ghost sm", () => trkCall("disconnect")));
    box.append(row);
  } else {
    box.append(hrEl("span", "GD Quiet only asks Google for the sheets it makes or you pick, so it can fill in your levels.", "sub-desc"),
      hrButton("Connect Google", "btn primary sm", () => trkCall("connect")));
  }
}

function trkSheet(t) {
  const box = $("trk-sheet");
  box.textContent = "";
  trkStep(box, 2, "Pick your sheet");
  box.classList.toggle("off", !t.connected);
  if (!t.connected) {
    box.append(hrEl("span", "Connect Google first.", "sub-desc"));
    if (t.sheet.id) {   // (kept from before: Google's page shows just that one to pick)
      const kept = trkRow();
      kept.append(trkName([t.sheet.title, t.sheet.tab].filter(Boolean).join(" › "), "trk-sheet-name"),
        hrButton("Use a different sheet", "btn ghost sm", () => trkCall("forget_sheet")));
      box.append(kept);
    }
    return;
  }
  if (t.sheet.id) {
    const row = trkRow();
    row.append(trkName([t.sheet.title, t.sheet.tab].filter(Boolean).join(" › "), "trk-sheet-name"),
      hrButton("Open", "btn ghost sm", () => trkCall("open_sheet")),
      hrButton("Use a different sheet", "btn ghost sm", () => trkCall("forget_sheet")));
    box.append(row);
    if ((t.tabs || []).length > 1) {
      const wrap = hrEl("div", undefined, "select-sm");
      const sel = hrEl("select", undefined, "inp");
      sel.setAttribute("aria-label", "Tab of the sheet");
      sel.dataset.noI18n = "";
      t.tabs.forEach((name) => { const o = hrEl("option", name); o.value = name; o.selected = name === t.sheet.tab; sel.append(o); });
      sel.addEventListener("change", () => trkCall("pick_tab", sel.value));
      wrap.append(sel);
      const tabs = trkRow();
      tabs.append(hrEl("span", "Tab:", "sub-desc"), wrap);
      box.append(tabs);
    }
    return;
  }
  box.append(hrEl("span", "Make a new sheet from the GD Quiet template (Level, Best from 0, StartPOS best, Attempts, Difficulty, Status and Rated, with its formulas and colors):", "sub-desc"));
  const name = trkInput("GD Quiet levels", "New sheet's name");
  const make = hrButton(t.busy === "Making your sheet" ? "Making..." : "Make sheet", "btn primary sm", () => trkCall("create_sheet", name.value || name.placeholder));   // (the name shown, in the player's language)
  make.disabled = !!t.busy;
  const made = trkRow();
  made.append(name, make);
  const link = trkInput("https://docs.google.com/spreadsheets/d/...", "Link to your sheet");
  const use = hrButton(t.busy === "Connecting the sheet" ? "Connecting..." : "Connect", "btn sm", () => trkCall("use_sheet", link.value));
  use.disabled = !!t.busy;
  const own = trkRow();
  own.append(link, use);
  box.append(made, hrEl("span", "Or connect a sheet you already have (it needs a \"Level\" column in its first row). Paste its link, or leave this empty, and pick it on Google's page:", "sub-desc"), own);
}

function trkSync(t) {
  const box = $("trk-sync");
  box.textContent = "";
  trkStep(box, 3, "Sync");
  const ready = t.connected && t.sheet.id;
  box.classList.toggle("off", !ready);
  const now = hrButton(t.busy === "Syncing" ? "Syncing..." : "Sync now", "btn primary sm", () => trkCall("sync_now"));
  const check = hrButton(t.busy === "Checking" ? "Checking..." : "Check what would change", "btn ghost sm", () => trkCall("preview"));
  now.disabled = check.disabled = !ready || !!t.busy;
  const row = trkRow();
  row.append(now, check);
  const line = hrEl("span", undefined, "sub-desc"), would = hrEl("span"), last = hrEl("span");
  would.id = "trk-would";
  last.id = "trk-last";
  line.append(would, " ", last);
  box.append(row, line);
}

function trkRender(t) {
  if (!t || !t.sheet) return;
  trkLast = t;
  trkHero(t);
  // (The steps are only made again when one of these changes: a name being typed stays.)
  const steps = $("trk-google");
  const sig = JSON.stringify([t.configured, t.connected, t.signing_in, t.picking, t.sheet, t.tabs, t.busy]);
  if (steps.dataset.sig !== sig) {
    steps.dataset.sig = sig;
    trkGoogle(t);
    trkSheet(t);
    trkSync(t);
  }
  addonText("trk-would", `${t.levels_wanted} of your ${t.levels_total} saved levels would get a row.`);
  addonText("trk-last", t.last_sync ? `Last synced ${timeAgo(t.last_sync)}.` : "");
  addonText("trk-status", t.busy ? `${t.busy}...` : t.status);
  if (document.activeElement !== $("trk-add")) $("trk-add").value = t.add;
  if (document.activeElement !== $("trk-when")) $("trk-when").value = t.when;

  const list = $("trk-changes");
  const changes = t.changes || [];
  const csig = JSON.stringify(changes);
  if (list.dataset.sig === csig) return;
  list.dataset.sig = csig;
  list.textContent = "";
  if (!changes.length) list.append(hrEl("div", "Changes GD Quiet makes to your sheet show here.", "hr-empty"));
  changes.slice().reverse().forEach((c) => {
    const row = hrEl("div", undefined, "trk-change");
    const what = hrEl("span");
    c.what.forEach((w, i) => what.append(i ? ", " : "", hrEl("span", w)));
    row.append(hrEl("span", `Row ${c.row}`, "r"), trkName(c.level, "n"), what);
    list.append(row);
  });
}

function trkBind() {
  trkBindBoard();
  for (const [id, key] of [["trk-add", "tracker_add"], ["trk-when", "tracker_when"]]) {
    $(id).addEventListener("change", async (e) => {
      await mutate((a) => a.set_setting(key, e.target.value));
      flashSaved();
      trkLoad().catch(() => {});
    });
  }
}

// ---- the top: your best levels as 3D bars on a spreadsheet board (drag to turn it) ----

const trkSpin = { rx: 58, rz: -36, vz: 0, drag: null, raf: 0, t0: 0 };
const trkReduce = window.matchMedia ? window.matchMedia("(prefers-reduced-motion: reduce)") : { matches: false };
// Where the bars stand on the board (a 4 x 2 grid of cells): the best four in the back row, so the
// shorter ones in front don't hide behind them.
const TRK_SPOTS = [[1, 0], [2, 0], [0, 0], [3, 0], [1, 1], [2, 1], [0, 1], [3, 1]];
const TRK_GHOST = [62, 48, 35, 27, 80, 55, 41, 22];
let trkBarsSig = "";

function trkBarColor(lv) {
  if (lv.beaten) return "gold";
  if (lv.best >= 75) return "green";
  if (lv.best >= 40) return "teal";
  return "blue";
}

function trkBars(top) {
  const ghost = !top.length;
  const sig = JSON.stringify(top);
  if (sig === trkBarsSig) return;
  trkBarsSig = sig;
  const items = ghost ? TRK_GHOST.map((best) => ({ best, ghost: true })) : top;
  $("trk-bars").replaceChildren(...items.map((lv, i) => {
    const bar = hrEl("div", undefined, `trk-bar ${lv.ghost ? "ghost" : trkBarColor(lv)}`);
    const [cx, cy] = TRK_SPOTS[i];
    bar.style.left = `${20 + cx * 46}px`;
    bar.style.top = `${32 + cy * 60}px`;
    ["top", "front", "back", "left", "right"].forEach((f) => bar.append(hrEl("i", undefined, `trk-f ${f}`)));
    if (!lv.ghost) {
      bar.addEventListener("pointerenter", () => {
        bar.classList.add("hot");
        const n = (lv.attempts || 0).toLocaleString();
        $("trk-pick").replaceChildren(trkName(lv.name), lv.beaten
          ? (lv.attempts ? `: beaten, ${n} attempts` : ": beaten")
          : (lv.attempts ? `: best ${lv.best}%, ${n} attempts` : `: best ${lv.best}%`));
      });
      bar.addEventListener("pointerleave", () => { bar.classList.remove("hot"); trkPickDefault(); });
    }
    // Grows from the board (the height is a registered CSS number, so it animates).
    requestAnimationFrame(() => requestAnimationFrame(() => bar.style.setProperty("--trk-h", String(Math.round(8 + lv.best * 0.72)))));
    return bar;
  }));
  trkPickDefault();
}

function trkPickDefault() {
  $("trk-pick").textContent = trkLast && (trkLast.top || []).length
    ? "Your best levels, as bars: point at one to see it."
    : "Play a level with GD Quiet on and your best ones stand up here.";
}

function trkHero(t) {
  const ready = t.connected && t.sheet.id;
  const cls = t.busy ? "busy" : !ready ? "none" : !t.enabled ? "ready" : "ok";
  $("trk-hero").className = `trk-hero ${cls}`;
  $("trk-hero-k").toggleAttribute("data-no-i18n", Boolean(t.sheet.title));   // (a sheet's name stays as it is)
  addonText("trk-hero-k", t.sheet.title ? `Google Sheets · ${t.sheet.title}` : "Your levels in Google Sheets");
  addonText("trk-hero-big", !t.configured ? "Google sign-in isn't set up in this version yet"
    : !t.connected ? (t.sheet.id ? "Connect Google again to go on with your sheet" : "Connect Google to start your sheet")
      : !t.sheet.id ? "Pick a sheet for your levels"
        : t.busy ? `${t.busy}...`
          : !t.enabled ? "Your sheet is ready: turn on Keep my sheet updated"
            : t.last_sync ? "Your sheet is up to date" : "Ready for its first sync");
  const done = [!!t.connected, !!ready, !!(ready && t.last_sync)];
  const now = done.indexOf(false);
  document.querySelectorAll("#trk-rail .trk-node").forEach((n, i) => {
    n.classList.toggle("done", done[i]);
    n.classList.toggle("now", i === now);
  });
  document.querySelectorAll("#trk-rail .trk-link").forEach((l, i) => l.classList.toggle("done", done[i] && done[i + 1]));
  addonText("trk-stat-levels", (t.levels_total || 0).toLocaleString());
  addonText("trk-stat-rows", (t.levels_wanted || 0).toLocaleString());
  addonText("trk-stat-beaten", (t.levels_beaten || 0).toLocaleString());
  addonText("trk-stat-sync", t.last_sync ? timeAgo(t.last_sync) : "never");
  trkBars(t.top || []);
}

function trkApply() {
  $("trk-board").style.transform = `rotateX(${trkSpin.rx.toFixed(2)}deg) rotateZ(${trkSpin.rz.toFixed(2)}deg)`;
}

function trkFrame(ts) {
  trkSpin.raf = 0;
  if (navCurrent() !== "tracker" || pageHidden()) return;
  if (!trkSpin.drag) {
    if (Math.abs(trkSpin.vz) > 0.02) {
      trkSpin.rz += trkSpin.vz;
      trkSpin.vz *= 0.95;   // (a flick spins it, then it slows down)
    } else if (!trkReduce.matches) {
      // At rest it sways gently, so it reads as 3D without turning away from you.
      trkSpin.t0 = trkSpin.t0 || ts;
      const want = -36 + Math.sin((ts - trkSpin.t0) / 2600) * 9;
      trkSpin.rz += (want - trkSpin.rz) * 0.02;
    }
  }
  trkApply();
  trkSpin.raf = requestAnimationFrame(trkFrame);
}

function trkSpinStart() {
  trkApply();
  if (!trkSpin.raf) trkSpin.raf = requestAnimationFrame(trkFrame);
}

function trkBindBoard() {
  const scene = $("trk-scene");
  scene.addEventListener("pointerdown", (e) => {
    trkSpin.drag = { x: e.clientX, y: e.clientY, t: performance.now() };
    trkSpin.vz = 0;
    scene.setPointerCapture(e.pointerId);
    scene.classList.add("grab");
  });
  scene.addEventListener("pointermove", (e) => {
    const d = trkSpin.drag;
    if (!d) return;
    const dx = e.clientX - d.x, dy = e.clientY - d.y;
    trkSpin.rz += dx * 0.45;
    trkSpin.rx = Math.max(25, Math.min(78, trkSpin.rx - dy * 0.3));
    const dt = Math.max(1, performance.now() - d.t);
    trkSpin.vz = (dx * 0.45) / dt * 16;
    trkSpin.drag = { x: e.clientX, y: e.clientY, t: performance.now() };
    trkApply();
  });
  const end = () => { trkSpin.drag = null; trkSpin.t0 = 0; scene.classList.remove("grab"); };
  scene.addEventListener("pointerup", end);
  scene.addEventListener("pointercancel", end);
  scene.addEventListener("dblclick", () => { trkSpin.rx = 58; trkSpin.rz = -36; trkSpin.vz = 0; trkApply(); });
}

GDQ_ADDONS.tracker = { bind: trkBind, preload: trkLoad, page: (page) => { if (page === "tracker") trkLoop(); } };
