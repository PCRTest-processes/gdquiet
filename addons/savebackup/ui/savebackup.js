// GD Quiet's Save backup add-on (svb_backup.py): backups of Geometry Dash's save, putting one back,
// filling in what the game forgot, and online copies for boosters.

let svbData = null;
let svbPreviewSig = "";

function svbWhen(at) {
  if (!at) return "?";
  const d = new Date(at * 1000);
  const loc = typeof i18nLocale === "function" ? i18nLocale() : undefined;
  return d.toLocaleString(loc || [], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
}

function svbSize(n) {
  return n >= 1048576 ? `${(n / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1024))} KB`;
}

const SVB_REASONS = { auto: "After playing", manual: "Backed up by hand", "before-restore": "Before a restore", "before-merge": "Before filling in", "before-clean": "Before a clean-up", online: "Online copy", drive: "From Google Drive", damaged: "Damaged" };
const SVB_KEYS = { best: "Best %", attempts: "Attempts", practice: "Practice best %" };

// ---- What's in your save (a supporter perk) ----

const SVB_PARTS = {
  GLM_01: "Official levels", GLM_03: "Saved online levels", GLM_10: "Daily and weekly levels", GLM_16: "Gauntlet levels",
  MDLM_001: "Songs and sounds list", GS_value: "Your stats", GS_completed: "Levels completed", valueKeeper: "Unlocked icons and colours",
  unlockValueKeeper: "Unlocks", customObjectDict: "Your saved custom objects", reportedAchievements: "Achievements",
  KBM_001: "Keybinds", KBM_002: "Keybinds", LLM_01: "Your own levels", LLM_02: "Your own levels (info)", LLM_03: "Your own lists",
};
const SVB_COLORS = ["#82d1e0", "#f0c870", "#ff9cf3", "#7fdc9c", "#a78bfa", "#f59e8b"];

function svbPartName(key) {
  if (SVB_PARTS[key]) return SVB_PARTS[key];
  if (/^GS_/.test(key)) return "Other progress";
  if (/^GJA_/.test(key)) return "Your Geometry Dash account";
  return "Other";
}

function svbInsFile(title, info) {
  const card = document.createElement("div");
  card.className = "svb-ins-file";
  const head = document.createElement("div");
  head.className = "svb-ins-head";
  const t = document.createElement("b");
  t.textContent = title;
  const size = document.createElement("span");
  size.textContent = info && info.file ? svbSize(info.file) : "";
  head.append(t, size);
  card.append(head);
  if (!info || info.error) {
    const none = document.createElement("span");
    none.className = "sub-desc";
    none.textContent = info && info.error ? `Couldn't read it: ${info.error}` : "Not on this PC.";
    card.append(none);
    return card;
  }
  // The parts, the same names put together, the biggest few and "everything else".
  const merged = new Map();
  for (const p of info.parts || []) merged.set(svbPartName(p.key), (merged.get(svbPartName(p.key)) || 0) + p.bytes);
  let rows = [...merged.entries()].sort((a, b) => b[1] - a[1]);
  if (rows.length > 6) rows = [...rows.slice(0, 5), ["Everything else", rows.slice(5).reduce((n, r) => n + r[1], 0)]];
  const total = Math.max(1, info.total || rows.reduce((n, r) => n + r[1], 0));
  const bar = document.createElement("div");
  bar.className = "svb-ins-bar";
  const legend = document.createElement("div");
  legend.className = "svb-ins-legend";
  rows.forEach(([name, bytes], i) => {
    const pct = (bytes * 100) / total;
    const seg = document.createElement("span");
    seg.style.width = `${Math.max(pct, 0.6)}%`;
    seg.style.background = SVB_COLORS[i % SVB_COLORS.length];
    seg.title = `${name}: ${svbSize(bytes)} (${pct.toFixed(1)}%)`;
    bar.append(seg);
    const row = document.createElement("div");
    row.innerHTML = '<i></i><span class="n"></span><span class="v"></span>';
    row.querySelector("i").style.background = SVB_COLORS[i % SVB_COLORS.length];
    row.querySelector(".n").textContent = name;
    row.querySelector(".v").textContent = `${svbSize(bytes)} · ${pct < 1 ? pct.toFixed(1) : Math.round(pct)}%`;
    legend.append(row);
  });
  card.append(bar, legend);
  // The biggest levels.
  if ((info.levels || []).length) {
    const k = document.createElement("span");
    k.className = "svb-ins-k";
    k.textContent = `Biggest levels (of ${info.level_count})`;
    const list = document.createElement("ol");
    list.className = "svb-ins-levels";
    for (const lv of info.levels.slice(0, 6)) {
      const li = document.createElement("li");
      const name = document.createElement("b");
      name.textContent = lv.name || `Level ${lv.id}`;
      name.dataset.noI18n = "";
      const where = document.createElement("span");
      where.textContent = `${svbPartName(lv.list)} · ${svbSize(lv.bytes)}`;
      li.append(name, where);
      list.append(li);
    }
    card.append(k, list);
  }
  return card;
}

let svbInsSig = "";
function svbInsRender(d) {
  const ins = (d && d.allowed !== undefined) ? d : null;
  if (!ins) return;
  svbInsUnknown = ins.allowed === null;
  // Still finding out (the perk check is running, or couldn't reach GD Quiet's helper): no boost
  // note for someone who may well have the perk; asked again with the page's refresh.
  $("svb-ins-lock").hidden = ins.allowed !== false;
  $("svb-ins").classList.toggle("locked", ins.allowed === false);
  $("svb-clean").hidden = ins.allowed !== true;
  const sig = JSON.stringify(ins);
  if (sig === svbInsSig) return;
  svbInsSig = sig;
  if (svbInsUnknown) {
    const wait = document.createElement("span");
    wait.className = "sub-desc";
    wait.textContent = "Checking your Discord perks…";
    $("svb-ins-body").replaceChildren(wait);
    return;
  }
  if (!ins.allowed) {
    // A blurred look at what it would show, behind the note.
    const fake = { file: 6300000, total: 6600000, level_count: 400,
                   parts: [{ key: "GLM_10", bytes: 4000000 }, { key: "GLM_03", bytes: 2000000 }, { key: "MDLM_001", bytes: 400000 }, { key: "GS_value", bytes: 200000 }], levels: [] };
    $("svb-ins-body").replaceChildren(svbInsFile("Your progress", fake));
    return;
  }
  $("svb-ins-body").replaceChildren(svbInsFile("Your progress", ins.progress), svbInsFile("Your own levels", ins.levels));
  svbCleanRender(ins);
}

// ---- cleaning up: the levels' data out of the save (svb_save.cleaned), backed up first, undoable ----
const SVB_CLEAN = [["GLM_03", "Saved online levels"], ["GLM_10", "Daily and weekly levels"]];
function svbCleanRender(ins) {
  const can = (ins.progress && ins.progress.cleanable) || {};
  const ticked = new Set([...document.querySelectorAll("[data-svb-clean]:checked")].map((b) => b.dataset.svbClean));
  let any = false;
  $("svb-clean-opts").replaceChildren(...SVB_CLEAN.map(([key, label]) => {
    const c = can[key] || { levels: 0, bytes: 0 };
    const row = document.createElement("label");
    row.className = "svb-clean-opt";
    const box = document.createElement("input");
    box.type = "checkbox";
    box.dataset.svbClean = key;
    box.disabled = !c.levels;
    box.checked = !!c.levels && ticked.has(key);
    const name = document.createElement("span");
    name.textContent = label;
    const size = document.createElement("span");
    size.className = "svb-clean-size";
    size.textContent = c.levels ? `${c.levels} level${c.levels === 1 ? "" : "s"}, about ${svbSize(c.bytes)}` : "Nothing to clean up";
    if (c.levels) any = true;
    row.append(box, name, size);
    return row;
  }));
  $("svb-clean-go").hidden = !any;
  $("svb-clean-undo").hidden = !ins.undo;
  addonText("svb-clean-msg", ins.message || "");
}

let svbInsUnknown = false;
async function svbInsLoad(fresh) {
  try { svbInsRender(await addonCall("savebackup", "insights", !!fresh)); } catch (_) { /* (shown next time) */ }
}

// ---- the top: the 3D vault (drag to spin it), how protected the save is, the timeline ----

const svbSpin = { rx: -18, ry: 30, vx: 0, vy: 0.18, drag: null, raf: 0, count: -1 };
let svbAll = false;   // (the backups list: the newest SVB_SHORT, or all of them)
let svbSel = "";      // (the backup picked on the timeline: kept picked when the page redraws)
const SVB_SHORT = 5;

function svbAgo(at) {
  const s = Math.max(0, Date.now() / 1000 - at);
  if (s < 90) return "just now";
  if (s < 3600) return `${Math.round(s / 60)} minutes ago`;
  if (s < 86400 * 2) return `${Math.round(s / 3600)} hour${Math.round(s / 3600) === 1 ? "" : "s"} ago`;
  return `${Math.round(s / 86400)} days ago`;
}

function svbFrame() {
  svbSpin.raf = 0;
  if (!$("view-savebackup") || !$("view-savebackup").classList.contains("on")) return;   // (only while the tab shows)
  const still = window.matchMedia && matchMedia("(prefers-reduced-motion: reduce)").matches;
  if (!svbSpin.drag) {
    // Let go: it slows down to its own gentle turn.
    svbSpin.vy += ((still ? 0 : 0.18) - svbSpin.vy) * 0.04;
    svbSpin.vx += (0 - svbSpin.vx) * 0.06;
    svbSpin.ry += svbSpin.vy;
    svbSpin.rx = Math.max(-70, Math.min(70, svbSpin.rx + svbSpin.vx + (-18 - svbSpin.rx) * 0.01));
  }
  const cube = $("svb-cube");
  cube.style.setProperty("--rx", `${svbSpin.rx}deg`);
  cube.style.setProperty("--ry", `${svbSpin.ry}deg`);
  svbSpin.raf = requestAnimationFrame(svbFrame);
}

function svbSpinStart() {
  if (!svbSpin.raf) svbSpin.raf = requestAnimationFrame(svbFrame);
}

function svbBindCube() {
  const stage = $("svb-stage");
  stage.addEventListener("pointerdown", (e) => {
    stage.setPointerCapture(e.pointerId);
    svbSpin.drag = { x: e.clientX, y: e.clientY, t: performance.now() };
  });
  stage.addEventListener("pointermove", (e) => {
    const d = svbSpin.drag;
    if (!d) return;
    const dx = e.clientX - d.x, dy = e.clientY - d.y, dt = Math.max(8, performance.now() - d.t);
    svbSpin.ry += dx * 0.6;
    svbSpin.rx = Math.max(-70, Math.min(70, svbSpin.rx - dy * 0.6));
    svbSpin.vy = (dx * 0.6) / dt * 16;   // (its speed when let go: a flick keeps it spinning)
    svbSpin.vx = (-dy * 0.6) / dt * 16;
    svbSpin.drag = { x: e.clientX, y: e.clientY, t: performance.now() };
  });
  const up = () => { svbSpin.drag = null; };
  stage.addEventListener("pointerup", up);
  stage.addEventListener("pointercancel", up);
  // Double-click: a spin, for fun.
  stage.addEventListener("dblclick", () => { svbSpin.vy = 24; });
}

function svbHero(d) {
  const backups = (d.backups || []).filter((b) => b.reason !== "damaged" && b.at);
  const newest = backups.length ? Math.max(...backups.map((b) => b.at)) : 0;
  const hero = $("svb-hero");
  const age = newest ? Date.now() / 1000 - newest : Infinity;
  hero.classList.toggle("ok", age < 86400);
  hero.classList.toggle("old", age >= 86400 && Number.isFinite(age));
  hero.classList.toggle("none", !Number.isFinite(age));
  addonText("svb-hero-big", !d.save_found ? "No Geometry Dash save on this PC yet"
    : newest ? `Backed up ${svbAgo(newest)}` : "Not backed up yet");
  addonText("svb-hero-k", !newest ? "Your Geometry Dash save" : age < 86400 ? "Your Geometry Dash save is protected" : "Time for a fresh backup");
  const dr = d.drive || {}, on = d.online || {};
  const places = { pc: backups.length > 0, drive: Boolean(dr.connected && (dr.copies || []).length),
                   online: Boolean(on.allowed && d.online_on && (on.backups || []).length) };
  for (const [k, lit] of Object.entries(places)) {
    $(`svb-place-${k}`).classList.toggle("on", lit);
    $(`svb-moon-${k}`).classList.toggle("on", lit);
  }
  addonText("svb-stat-count", String(backups.length));
  addonText("svb-stat-levels", d.save && d.save.levels ? d.save.levels.toLocaleString() : "—");
  addonText("svb-stat-size", d.save && d.save.size ? svbSize(d.save.size) : "—");
  // A new backup: the vault lights up.
  if (svbSpin.count >= 0 && backups.length > svbSpin.count) {
    const cube = $("svb-cube");
    cube.classList.remove("pulse");
    void cube.offsetWidth;
    cube.classList.add("pulse");
    svbSpin.vy = 14;
  }
  svbSpin.count = backups.length;
  // The timeline: the last 14 days, a dot for each backup (click one to find it in the list).
  const span = 14 * 86400, start = Date.now() / 1000 - span;
  const line = $("svb-timeline");
  line.querySelectorAll(".svb-dot").forEach((x) => x.remove());
  for (const b of backups) {
    if (b.at < start) continue;
    const dot = document.createElement("button");
    dot.type = "button";
    dot.className = `svb-dot ${b.reason}${b.name === svbSel ? " sel" : ""}`;
    dot.style.left = `${Math.min(99, Math.max(1, ((b.at - start) / span) * 100))}%`;
    dot.title = `${svbWhen(b.at)} · ${SVB_REASONS[b.reason] || b.reason}`;
    dot.dataset.svbName = b.name;
    line.appendChild(dot);
  }
}

function svbRender(d) {
  if (!d) return;
  svbData = d;
  svbHero(d);
  // (Clean up: the game open means it would save over the file, so the buttons wait and the note stands out.)
  $("svb-clean-gd").classList.toggle("on", !!d.game_running);
  $("svb-clean-go").disabled = !!d.game_running;
  $("svb-clean-undo").disabled = !!d.game_running;
  $("svb-folder").textContent = d.folder || "";
  $("svb-folder").hidden = !d.folder;
  $("svb-folder-default").hidden = !!d.folder;
  $("svb-folder-own").hidden = !d.folder;
  $("svb-folder-gone").hidden = !d.folder_missing;
  addonText("svb-folder-msg", d.folder_message);
  addonText("svb-game", !d.save_found ? "No Geometry Dash save file on this PC yet." : d.game_running ? "Geometry Dash is open: backing up happens when it closes." : "");
  if (!document.querySelector("[data-svb-sure='1']")) {
    const all = d.backups || [];
    const shown = svbAll || svbSel ? all : all.slice(0, SVB_SHORT);
    const rows = shown.map((b) => {
      const row = addonRow(svbWhen(b.at), `${SVB_REASONS[b.reason] || b.reason} · ${svbSize(b.size)}`, b.reason === "damaged" ? "" : "Restore", { svbRestore: b.name });
      row.classList.add("svb-row", `svb-r-${b.reason}`);
      if (b.name === svbSel) row.classList.add("svb-sel");
      return row;
    });
    if (all.length > SVB_SHORT) {
      const more = document.createElement("button");
      more.type = "button";
      more.className = "link-btn svb-more";
      more.textContent = svbAll ? "Show fewer" : `Show all ${all.length}`;
      more.addEventListener("click", () => {
        svbAll = !svbAll;
        if (!svbAll) svbSel = "";   // (showing fewer lets go of the one picked on the timeline)
        svbRender(svbData);
      });
      rows.push(more);
    }
    $("svb-list").replaceChildren(...rows);
  }
  if (!(d.backups || []).length) {
    const none = document.createElement("p");
    none.className = "sub-desc svb-none";
    none.textContent = "No backups yet. One is made when Geometry Dash closes, or with Back up now.";
    $("svb-list").replaceChildren(none);
  }
  // Geometry Dash's own spare copy (CCGameManager2.dat).
  const spare = d.spare || {};
  $("svb-spare-note").hidden = !spare.at;
  if (!document.querySelector("[data-svb-sure='1']")) {
    $("svb-spare").replaceChildren(...(spare.at ? [addonRow(svbWhen(spare.at),
      `Geometry Dash's spare copy · ${spare.ok ? `${spare.levels} levels` : "Damaged: can't be restored"}`, spare.ok ? "Restore" : "", { svbSpare: "1" })] : []));
  }
  // Fill in: the list (kept as it is while you tick).
  const sig = JSON.stringify(d.preview || []);
  if (sig !== svbPreviewSig) {
    svbPreviewSig = sig;
    $("svb-merge").hidden = !(d.preview || []).length;
    $("svb-merge-list").replaceChildren(...(d.preview || []).map((c) => {
      const label = document.createElement("label");
      label.className = "svb-merge-row";
      const box = document.createElement("input");
      box.type = "checkbox";
      box.dataset.svbPick = `${c.id}:${c.key}`;
      const name = document.createElement("b");
      name.textContent = c.name || `Level ${c.id}`;
      name.dataset.noI18n = "";
      const what = document.createElement("span");
      what.textContent = `${SVB_KEYS[c.key] || c.key}: ${c.old.toLocaleString()} → ${c.new.toLocaleString()}`;
      label.append(box, name, what);
      return label;
    }));
  }
  const on = d.online || {};
  addonText("svb-online-why", !d.signed_in ? "Sign in with Discord (Settings) to use online copies."
    : on.allowed === false ? on.reason : on.allowed === null && on.reason ? on.reason : "");
  $("svb-online-list").replaceChildren(...(on.backups || []).map((b) => addonRow(svbWhen(b.at), `Online · ${svbSize(b.size)}`, "Download", { svbGet: b.id })));
  addonText("svb-msg", d.message);
  // Google Drive (everyone).
  const dr = d.drive || {};
  $("svb-drive-row").hidden = !dr.connected;
  $("svb-drive-off").hidden = !dr.connected;
  const btn = $("svb-drive-connect");
  btn.hidden = Boolean(dr.connected) || dr.available === false;
  btn.textContent = dr.signing_in ? "Waiting for Google... (cancel)" : "Connect Google Drive";
  addonText("svb-drive-msg", dr.message || (dr.available === false ? "Google isn't set up in this copy of GD Quiet." : dr.signing_in ? "Finish on Google's page in your browser." : ""));
  $("svb-drive-list").replaceChildren(...(dr.copies || []).map((c) => addonRow(svbWhen(c.at), `Google Drive · ${svbSize(c.size)}`, "Download", { svbDrive: c.id })));
  // A new PC with copies online: offered back.
  $("svb-offer").hidden = !d.offer;
  if (d.offer) addonText("svb-offer-when", `Newest online copy: ${svbWhen(d.offer.at)} · ${svbSize(d.offer.size)}`);
}

// Where the backups are kept: "pick_folder" (Windows' own folder window) or "own_folder", then they move.
async function svbFolder(method) {
  const btns = [$("svb-folder-pick"), $("svb-folder-own")];
  btns.forEach((b) => { b.disabled = true; });
  try { svbRender(await addonCall("savebackup", method)); } finally { btns.forEach((b) => { b.disabled = false; }); }
}

let svbAsking = false;   // (one look at a time: a folder on a network drive that's off can take a while to say no)

GDQ_ADDONS.savebackup = {
  bind() {
    if (!$("view-savebackup")) return;
    $("svb-folder-pick").addEventListener("click", () => svbFolder("pick_folder"));
    $("svb-folder-own").addEventListener("click", () => svbFolder("own_folder"));
    $("svb-now").addEventListener("click", async () => svbRender(await addonCall("savebackup", "backup_now")));
    $("svb-hero-now").addEventListener("click", async () => svbRender(await addonCall("savebackup", "backup_now")));
    $("svb-ins-refresh").addEventListener("click", () => { svbInsSig = ""; svbInsLoad(true); });
    // (Asked twice, like a restore: the first click only asks "Sure?" for a few seconds.)
    const svbSure = (btn, label) => {
      if (btn.dataset.svbSure === "1") return true;
      btn.dataset.svbSure = "1";
      btn.textContent = "Sure? Click again";
      setTimeout(() => { btn.dataset.svbSure = ""; btn.textContent = label; }, 4000);
      return false;
    };
    $("svb-clean-go").addEventListener("click", async (e) => {
      const picked = [...document.querySelectorAll("[data-svb-clean]:checked")].map((b) => b.dataset.svbClean);
      if (!picked.length) { addonText("svb-clean-msg", "Pick what to clean up first."); return; }
      if (!svbSure(e.currentTarget, "Clean up")) return;
      e.currentTarget.dataset.svbSure = "";
      e.currentTarget.textContent = "Clean up";
      svbInsRender(await addonCall("savebackup", "clean", picked));
    });
    $("svb-clean-undo").addEventListener("click", async (e) => {
      if (!svbSure(e.currentTarget, "Undo the clean-up")) return;
      e.currentTarget.dataset.svbSure = "";
      e.currentTarget.textContent = "Undo the clean-up";
      svbInsRender(await addonCall("savebackup", "clean_undo"));
    });
    svbBindCube();
    $("svb-timeline").addEventListener("click", (e) => {
      const dot = e.target.closest(".svb-dot");
      if (!dot) return;
      // Click the picked one again to let go of it.
      svbSel = svbSel === dot.dataset.svbName ? "" : dot.dataset.svbName;
      svbAll = svbAll || Boolean(svbSel);   // (it may be further down than the newest few)
      svbRender(svbData);
      if (!svbSel) return;
      const btn = document.querySelector(`[data-svb-restore="${CSS.escape(svbSel)}"]`);
      const row = btn && btn.closest(".ad-row");
      if (row) row.scrollIntoView({ block: "center", behavior: "smooth" });
    });
    $("svb-open").addEventListener("click", async () => svbRender(await addonCall("savebackup", "open_folder")));
    $("svb-preview").addEventListener("click", async () => svbRender(await addonCall("savebackup", "merge_preview")));
    $("svb-offer-yes").addEventListener("click", async () => svbRender(await addonCall("savebackup", "online_bring_back")));
    $("svb-offer-no").addEventListener("click", async () => svbRender(await addonCall("savebackup", "offer_dismiss")));
    $("svb-all").addEventListener("click", () => document.querySelectorAll("[data-svb-pick]").forEach((b) => { b.checked = true; }));
    $("svb-apply").addEventListener("click", async () => {
      const picked = [...document.querySelectorAll("[data-svb-pick]:checked")].map((b) => b.dataset.svbPick);
      svbPreviewSig = "";
      svbRender(await addonCall("savebackup", "merge_apply", picked));
    });
    $("svb-list").addEventListener("click", async (e) => {
      const btn = e.target.closest("[data-svb-restore]");
      if (!btn) return;
      // (Asked twice: the first click only asks "Sure?" for a few seconds.)
      if (btn.dataset.svbSure !== "1") {
        btn.dataset.svbSure = "1";
        btn.textContent = "Sure? Click again";
        setTimeout(() => { btn.dataset.svbSure = ""; btn.textContent = "Restore"; }, 4000);
        return;
      }
      btn.dataset.svbSure = "";   // (the list waits while a button asks: now it can show the copy made just before)
      svbRender(await addonCall("savebackup", "restore", btn.dataset.svbRestore));
    });
    $("svb-spare").addEventListener("click", async (e) => {
      const btn = e.target.closest("[data-svb-spare]");
      if (!btn) return;
      if (btn.dataset.svbSure !== "1") {
        btn.dataset.svbSure = "1";
        btn.textContent = "Sure? Click again";
        setTimeout(() => { btn.dataset.svbSure = ""; btn.textContent = "Restore"; }, 4000);
        return;
      }
      btn.dataset.svbSure = "";
      svbRender(await addonCall("savebackup", "restore_spare"));
    });
    $("svb-drive-connect").addEventListener("click", async () => {
      const signing = svbData && svbData.drive && svbData.drive.signing_in;
      svbRender(await addonCall("savebackup", signing ? "drive_cancel" : "drive_connect"));
    });
    $("svb-drive-off").addEventListener("click", async () => svbRender(await addonCall("savebackup", "drive_disconnect")));
    $("svb-drive-list").addEventListener("click", async (e) => {
      const b = e.target.closest("[data-svb-drive]");
      if (b) svbRender(await addonCall("savebackup", "drive_get", b.dataset.svbDrive));
    });
    $("svb-online-list").addEventListener("click", async (e) => {
      const btn = e.target.closest("[data-svb-get]");
      if (btn) svbRender(await addonCall("savebackup", "online_get", btn.dataset.svbGet));
    });
  },
  // GD Quiet draws each tab before its window shows (app-preload.js, 8.7.1 and later): the page with
  // what's here (no online calls: those wait for it to be opened), ready the first time it's opened.
  async preload() {
    if (!$("view-savebackup")) return;
    svbRender(await addonCall("savebackup", "state"));
    await svbInsLoad();
  },
  page(page) {
    if (page !== "savebackup") return;
    svbSpinStart();
    svbInsLoad();
    addonCall("savebackup", "online_refresh").then(svbRender).catch(() => {});
    addonCall("savebackup", "drive_refresh").then(svbRender).catch(() => {});
    addonLoop("savebackup", async () => {
      if (svbAsking) return;
      svbAsking = true;
      try { svbRender(await addonCall("savebackup", "state")); } finally { svbAsking = false; }
      if (svbInsUnknown) svbInsLoad();   // (until the perk check has an answer)
    }, 3000);
  },
};
