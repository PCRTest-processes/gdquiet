// GD Quiet page script: beta add-ons (addons.py, app_addons.py). A beta feature (now the
// Headphones tab) comes as an add-on with its own files: its tab, styles and scripts are
// put on the page here when GD Quiet starts. Its script registers itself in GDQ_ADDONS:
//   GDQ_ADDONS[name] = { bind(), render(state), page(page), levelBits(level), levelSig() }
// (all optional; any name, one per tab if it likes. levelBits: extra details for a row of
// the Levels tab, as HTML; levelSig: text that changes when those should be drawn again)
// and talks to its part of the app with addonCall(id, method, ...args).

const GDQ_ADDONS = {};
let addonsLoaded = false;
const addonsBound = new Set();

function addonCall(id, method, ...args) {
  return api().addon_call(id, method, args);
}

function addonScript(src) {
  return new Promise((resolve, reject) => {
    const s = document.createElement("script");
    s.src = src;
    s.onload = resolve;
    s.onerror = () => reject(new Error(`couldn't load ${src}`));
    document.body.appendChild(s);
  });
}

async function addonsLoad() {
  if (!api() || !api().get_addons) return;
  let res = null;
  try {
    res = await api().get_addons();
  } catch (_) {
    return;
  }
  for (const a of (res && Array.isArray(res.addons) ? res.addons : [])) {
    try {
      const tabs = Array.isArray(a.tabs) ? a.tabs : [{ nav: a.nav, view: a.view, nav_after: a.nav_after }];
      tabs.forEach((t) => {
        if (t.nav) {
          const after = t.nav_after && document.querySelector(`nav button[data-page="${t.nav_after}"]`);
          if (after) after.insertAdjacentHTML("afterend", t.nav);
          else document.querySelector("nav").insertAdjacentHTML("beforeend", t.nav);
        }
        if (t.view) $("view-overview").parentElement.insertAdjacentHTML("beforeend", t.view);
      });
      (a.css || []).forEach((href) => {
        const link = document.createElement("link");
        link.rel = "stylesheet";
        link.href = href;
        document.head.appendChild(link);
      });
      for (const src of a.js || []) await addonScript(src);
      // Its sidebar button and its links to other tabs, like the page's own.
      document.querySelectorAll(`nav button[data-page]:not([data-bound])`).forEach((btn) => {
        btn.dataset.bound = "1";
        if (btn.closest("[data-addon]")) btn.addEventListener("click", () => showPage(btn.dataset.page));
      });
      document.querySelectorAll(`.view[data-addon="${a.id}"]`).forEach((view) => {
        view.querySelectorAll("[data-nav]").forEach((btn) => btn.addEventListener("click", () => showPage(btn.dataset.nav)));
        bindSettingControls(view);   // (its switches and number boxes, like the page's own)
      });
    } catch (err) {
      console.error(`Beta add-on ${a.id}:`, err);
    }
  }
  // Each part its scripts registered (any name: one add-on can have one per tab), bound once.
  Object.entries(GDQ_ADDONS).forEach(([name, hooks]) => {
    if (addonsBound.has(name)) return;
    addonsBound.add(name);
    try {
      if (hooks.bind) hooks.bind();
    } catch (err) {
      console.error(`Beta add-on ${name}:`, err);
    }
  });
  addonsLoaded = true;
  const tabs = $("side-tabs");
  if (tabs) tabs.dataset.sig = "";   // (Settings > Sidebar lists its tab too)
  if (latestState) applyState(latestState);
}

function addonsRender(state) {
  if (!addonsLoaded) return;
  Object.entries(GDQ_ADDONS).forEach(([id, hooks]) => {
    try {
      if (hooks.render) hooks.render(state);
    } catch (err) {
      console.error(`Beta add-on ${id}:`, err);
    }
  });
}

// Extra details for a row of the Levels tab, from the add-ons (HTML bits).
function addonsLevelBits(level) {
  const out = [];
  Object.entries(GDQ_ADDONS).forEach(([id, hooks]) => {
    try {
      if (hooks.levelBits) out.push(...(hooks.levelBits(level) || []));
    } catch (err) {
      console.error(`Beta add-on ${id}:`, err);
    }
  });
  return out;
}

// What the add-ons add to the Levels list's signature (it's drawn again when that changes).
function addonsLevelSig() {
  return Object.values(GDQ_ADDONS).map((hooks) => {
    try {
      return hooks.levelSig ? String(hooks.levelSig()) : "";
    } catch (_) {
      return "";
    }
  }).join("|");
}

function addonsPage(page) {
  Object.entries(GDQ_ADDONS).forEach(([id, hooks]) => {
    try {
      if (hooks.page) hooks.page(page);
    } catch (err) {
      console.error(`Beta add-on ${id}:`, err);
    }
  });
}
