// GD Quiet page script: Developer settings. Right-click Settings in the sidebar to turn
// them on or off; on, the Developer tab is one of Settings' sub-tabs (see app-nav.js).

let devTimer = null;
let devInspectNow = null; // what this GD Quiet opened with (Inspect is read at start)
function devOn(cfg) {
  return !!(cfg || (latestState && latestState.cfg) || {}).dev_settings;
}

function devCloseMenu() {
  $("nav-ctx").hidden = true;
}

async function devSet(on) {
  devCloseMenu();
  await mutate((a) => a.set_setting("dev_settings", on));
  flashSaved();
  if (on) showPage("dev");
}

function devBind() {
  const navBtn = document.querySelector('nav button[data-page="settings"]');
  const menu = $("nav-ctx");
  const item = $("nav-ctx-dev");
  navBtn.addEventListener("contextmenu", (e) => {
    e.preventDefault();
    item.textContent = devOn() ? "Turn off developer settings" : "Turn on developer settings";
    menu.hidden = false;
    // Shift+F10 / the menu key has no mouse position: open it by the button.
    const r = navBtn.getBoundingClientRect();
    const x = e.clientX || e.clientY ? e.clientX : r.left + 24;
    const y = e.clientX || e.clientY ? e.clientY : r.bottom - 4;
    const m = menu.getBoundingClientRect();
    menu.style.left = Math.max(4, Math.min(x, innerWidth - m.width - 4)) / uiZoom() + "px";
    menu.style.top = Math.max(4, Math.min(y, innerHeight - m.height - 4)) / uiZoom() + "px";
    item.focus();
  });
  item.addEventListener("click", () => devSet(!devOn()));
  document.addEventListener("pointerdown", (e) => {
    if (!menu.hidden && !menu.contains(e.target)) devCloseMenu();
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !menu.hidden) {
      devCloseMenu();
      navBtn.focus();
    }
  });
  window.addEventListener("blur", devCloseMenu);
  window.addEventListener("resize", devCloseMenu);

  $("dev-off").addEventListener("click", () => devSet(false));
  $("dev-reload").addEventListener("click", () => location.reload());
  $("dev-log-copy").addEventListener("click", () => devCopy("dev-log", "dev-log-copy"));
  $("dev-settings-copy").addEventListener("click", () => devCopy("dev-settings", "dev-settings-copy"));
  $("dev-open-folder").addEventListener("click", () => api() && api().open_config_folder());
  $("dev-log-open").addEventListener("click", async () => {
    if (!api()) return;
    const res = await api().open_log_file();
    if (res && !res.ok && res.message) $("dev-log-open").textContent = res.message;
  });
}

async function devCopy(boxId, btnId) {
  const btn = $(btnId);
  const old = btn.dataset.label || (btn.dataset.label = btn.textContent);
  const copied = await copyText($(boxId).textContent);
  btn.textContent = copied ? "Copied" : "Couldn't copy";
  setTimeout(() => { btn.textContent = old; }, 1600);
}

async function devLoop() {
  clearTimeout(devTimer);
  if (!$("view-dev").classList.contains("on")) return;
  if (!pageHidden()) await devLoad();
  devTimer = setTimeout(devLoop, 2000);
}

async function devLoad() {
  if (!api() || !api().get_dev_info) return;
  let info;
  try {
    info = await api().get_dev_info();
  } catch (_) {
    return;
  }
  if (!info || !info.ok) return;
  devInspectNow = !!info.inspect_now;
  devInspectNote();
  const log = $("dev-log");
  const atEnd = log.scrollHeight - log.scrollTop - log.clientHeight < 24;
  const text = (info.log || []).join("\n") || "(nothing logged yet)";
  if (log.textContent !== text) {
    log.textContent = text;
    if (atEnd) log.scrollTop = log.scrollHeight;
  }
  const set = $("dev-settings");
  // Not while you're selecting text in it.
  const sel = window.getSelection();
  const selecting = sel && !sel.isCollapsed && set.contains(sel.anchorNode);
  if (!selecting && set.textContent !== info.settings) set.textContent = info.settings || "";
}

function devInspectNote() {
  const cfg = (latestState && latestState.cfg) || {};
  const want = !!cfg.dev_inspect;
  const note = $("dev-inspect-note");
  if (devInspectNow === null) {
    note.textContent = "";
  } else if (want !== devInspectNow) {
    note.textContent = want ? "Turns on the next time GD Quiet opens." : "Turns off the next time GD Quiet opens.";
  } else {
    note.textContent = want ? "On: right-click anywhere on the page and pick Inspect." : "";
  }
  note.hidden = !note.textContent;
}

function devSetText(id, text) {
  const el = $(id);
  if (el.textContent !== text) el.textContent = text;
}

function renderDev(state) {
  const cfg = state.cfg || {};
  $("nav-dev").hidden = !devOn(cfg);
  if (!$("view-dev").classList.contains("on")) return;
  const reading = state.reading || {};
  const status = state.status || {};
  const label = state.level_label || {};
  const pct = reading.percent;
  devSetText("dev-version", state.app_version + (state.is_beta_build ? " (beta)" : ""));
  devSetText("dev-status", status.code || "");
  devSetText("dev-pct", pct === null || pct === undefined ? "none" : `${Number(pct).toFixed(1)}%`);
  devSetText("dev-read", reading.status_text || "");
  devSetText("dev-scan", `${Math.round(Number(reading.scan_ms) || 0)} ms`);
  devSetText("dev-raw", reading.diagnostic || "");
  devSetText("dev-level", label.active_level || "none");
  const muted = (state.targets || []).filter((t) => t.currently_muted).map((t) => t.display_name || t.process_name);
  devSetText("dev-muted", muted.length ? muted.join(", ") : "none");
  devSetText("dev-deafened", status.deafened_by_us ? "yes" : "no");
  devSetText("dev-watching", cfg.watch_enabled === false ? "paused" : "on");
  devInspectNote();
}
