// GD Quiet page script: beta add-ons (addons.py, app_addons.py). A beta feature (now the
// Headphones tab) comes as an add-on with its own files: its tab, styles and scripts are
// put on the page here when GD Quiet starts. Its script registers itself in GDQ_ADDONS:
//   GDQ_ADDONS[id] = { bind(), render(state), page(page) }   (all optional)
// and talks to its part of the app with addonCall(id, method, ...args).

const GDQ_ADDONS = {};
let addonsLoaded = false;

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
      if (a.nav) {
        const after = a.nav_after && document.querySelector(`nav button[data-page="${a.nav_after}"]`);
        if (after) after.insertAdjacentHTML("afterend", a.nav);
        else document.querySelector("nav").insertAdjacentHTML("beforeend", a.nav);
      }
      if (a.view) $("view-overview").parentElement.insertAdjacentHTML("beforeend", a.view);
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
      const view = a.view ? document.querySelector(`[data-addon="${a.id}"].view`) : null;
      (view ? view.querySelectorAll("[data-nav]") : []).forEach((btn) => btn.addEventListener("click", () => showPage(btn.dataset.nav)));
      const hooks = GDQ_ADDONS[a.id];
      if (hooks && hooks.bind) hooks.bind();
    } catch (err) {
      console.error(`Beta add-on ${a.id}:`, err);
    }
  }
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

function addonsPage(page) {
  Object.entries(GDQ_ADDONS).forEach(([id, hooks]) => {
    try {
      if (hooks.page) hooks.page(page);
    } catch (err) {
      console.error(`Beta add-on ${id}:`, err);
    }
  });
}
