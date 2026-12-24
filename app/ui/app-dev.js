// GD Quiet page script: Staff > Developer: for the Developer role in the GD Quiet Discord and the
// creator's account (app_staff.py), with nothing to switch on here (see app-staff.js).

let devTimer = null;
let devInspectNow = null; // what this GD Quiet opened with (Inspect is read at start)
function devOn() {
  return Boolean(latestState && latestState.staff && latestState.staff.developer);
}

function devBind() {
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
  $("nav-dev").hidden = !devOn();
  if (!devOn() && navCurrent() === "dev") showPage("overview");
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
