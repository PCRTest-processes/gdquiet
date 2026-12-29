// GD Quiet page script: sub-tabs in the sidebar. A tab with sub-tabs gets an arrow that
// opens or closes them (closed unless you open it; remembered on this PC). A sub-tab
// you're on always shows. Detection has no page of its own: it opens Screen capture or
// Game memory, whichever reads your %.

const NAV_GROUPS = {
  apps: ["mixer"],
  detection: ["capture", "memory"],
  levels: ["startpos", "practice", "goals", "platformer"],
  addons: [],   // (the installed add-ons' tabs: app-addons.js)
  settings: ["recording", "messages", "preload", "winter", "watcher", "backup", "report", "console"],   // (messages, watcher and console: while they're turned on)
  staff: ["staffbugs", "staffapps", "stafftests", "staffstatus", "dev", "staffconsole", "owner"],   // (by the role in the GD Quiet Discord: app-staff.js)
};
// Parts of Settings, and the Staff tab (by role): not in Settings > Sidebar's show/hide list.
const NAV_SETTINGS_PARTS = [...NAV_GROUPS.settings, "staff", ...NAV_GROUPS.staff];

let navOpen = new Set();
function navPrefsRead() {
  navOpen = new Set(prefJson("gdq-nav-open", []));
}

function navSaveOpen() {
  prefSet("gdq-nav-open", JSON.stringify([...navOpen]));
}

function navButton(page) {
  return document.querySelector(`nav button[data-page="${page}"]`);
}

function navCurrent() {
  const on = document.querySelector("nav button[data-page].on");
  return on ? on.dataset.page : "";
}

// Shown at all: not switched off (Levels needs level detection, Developer needs
// developer settings...) and not hidden in Settings > Sidebar.
function navAvailable(page) {
  const b = navButton(page);
  return !!b && !b.hidden && !b.classList.contains("user-hidden");
}

function navSetOpen(group, open) {
  if (open) navOpen.add(group); else navOpen.delete(group);
  navSaveOpen();
  // Closing the group you're in: the tab you're on stays until you leave it.
  navRender();
}

// Detection: the page that reads your % (Game memory if it's picked, else the screen).
function navDetectionPage() {
  const cfg = (latestState && latestState.cfg) || {};
  const pick = cfg.memory_read_percent && navAvailable("memory") ? "memory" : "capture";
  return navAvailable(pick) ? pick : NAV_GROUPS.detection.find(navAvailable);
}

// 7.8.0's one-time "Some tabs moved" note: gone once closed or once any arrow is used.
let navNoteDone = false;
async function navNoteClose() {
  if (navNoteDone || $("nav-note").hidden) return;
  navNoteDone = true;
  $("nav-note").hidden = true;
  await mutate((a) => a.set_setting("subtabs_note", false));
}

function navBind() {
  document.querySelectorAll("nav button[data-caret]").forEach((caret) => {
    caret.addEventListener("click", () => {
      const group = caret.dataset.caret;
      navSetOpen(group, !navOpen.has(group));
      navNoteClose();
    });
  });
  $("nav-note-x").addEventListener("click", navNoteClose);
  window.addEventListener("resize", sideLevelFit);
  $("nav-detection").addEventListener("click", () => {
    navNoteClose();
    const page = navDetectionPage();
    navOpen.add("detection");
    navSaveOpen();
    if (page) showPage(page);
    else navRender();
  });
}

function navRender() {
  const current = navCurrent();
  const cfg = (latestState && latestState.cfg) || {};
  $("nav-note").hidden = navNoteDone || !cfg.subtabs_note;
  Object.entries(NAV_GROUPS).forEach(([group, kids]) => {
    const parent = group === "detection" ? $("nav-detection") : navButton(group);
    const caret = document.querySelector(`nav button[data-caret="${group}"]`);
    const available = kids.filter(navAvailable);
    const inside = kids.includes(current);
    const open = navOpen.has(group);
    // Detection shows while one of its tabs does.
    if (group === "detection") parent.closest(".nav-group").hidden = !available.length;
    const parentShown = !parent.hidden && !parent.classList.contains("user-hidden");
    kids.forEach((page) => {
      const b = navButton(page);
      if (!b) return;
      // A tab hidden in Settings > Sidebar leaves its sub-tabs on their own: shown as tabs.
      b.classList.toggle("nav-orphan", !parentShown);
      b.classList.toggle("nav-folded", parentShown && !open && page !== current);
    });
    caret.hidden = !parentShown || !available.length;
    caret.classList.toggle("open", open);
    caret.setAttribute("aria-expanded", String(open));
    parent.classList.toggle("has-on", inside);
  });
  sideLevelFit();   // (opening a group can leave no room for the level card)
}
