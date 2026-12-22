// GD Quiet page script: add-ons (addons.py, app_addons.py). The Add-ons tab lists the
// add-ons there are (like Apps to mute lists apps): install, update and remove them. Each
// installed one gets a sub-tab under Add-ons: its page, styles and scripts are put on the
// page here when GD Quiet starts. Its script registers itself in GDQ_ADDONS:
//   GDQ_ADDONS[name] = { bind(), render(state), page(page), levelBits(level), levelSig() }
// (all optional. levelBits: extra details for a row of the Levels tab, as HTML; levelSig:
// text that changes when those should be drawn again) and talks to its part of the app with
// addonCall(id, method, ...args). addonRow, addonText and addonLoop are for its page.

const GDQ_ADDONS = {};
let addonsLoaded = false;
const addonsBound = new Set();
const addonLoops = {};

function addonCall(id, method, ...args) {
  return api().addon_call(id, method, args);
}

// A row of a list on an add-on's page: a name, a detail, and a button (data-* from `data`).
function addonRow(main, sub, btnText, data) {
  const row = document.createElement("div");
  row.className = "ad-row";
  const b = document.createElement("b");
  b.textContent = main;
  b.dataset.noI18n = "";
  const s = document.createElement("span");
  s.className = "sub-desc";
  s.textContent = sub;
  row.append(b, s);
  if (btnText) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "btn ghost sm";
    btn.textContent = btnText;
    Object.entries(data || {}).forEach(([k, v]) => { btn.dataset[k] = v; });
    row.append(btn);
  }
  return row;
}

function addonText(id, text) {
  const el = $(id);
  if (el && el.textContent !== (text || "")) el.textContent = text || "";
}

// `load` now and every `ms` while the add-on's tab `page` is open.
function addonLoop(page, load, ms) {
  clearTimeout(addonLoops[page]);
  if (navCurrent() !== page) return;
  Promise.resolve().then(load).catch(() => {});
  addonLoops[page] = setTimeout(() => addonLoop(page, load, ms), pageHidden() ? Math.max(ms, 10000) : ms);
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

// Its sub-tab under Add-ons in the sidebar.
function addonNavButton(a) {
  const tab = a.tab || {};
  if (!tab.page || navButton(tab.page)) return;
  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "nav-sub";
  btn.dataset.page = tab.page;
  btn.dataset.parent = "addons";
  btn.dataset.addon = a.id;
  btn.innerHTML = tab.icon || "";   // (only a plain drawing: addons.safe_svg)
  const label = document.createElement("span");
  label.textContent = tab.label || a.name || a.id;
  if (a.beta) {
    const tag = document.createElement("span");
    tag.className = "beta-tag";
    tag.textContent = "Beta";
    label.append(" ", tag);
  }
  btn.append(label);
  $("nav-addon-tabs").append(btn);
  NAV_GROUPS.addons.push(tab.page);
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
      addonNavButton(a);
      if (a.view) $("view-overview").parentElement.insertAdjacentHTML("beforeend", a.view);
      (a.css || []).forEach((href) => {
        const link = document.createElement("link");
        link.rel = "stylesheet";
        link.href = href;
        document.head.appendChild(link);
      });
      for (const src of a.js || []) await addonScript(src);
      document.querySelectorAll(`nav button[data-addon="${a.id}"]:not([data-bound])`).forEach((btn) => {
        btn.dataset.bound = "1";
        btn.addEventListener("click", () => showPage(btn.dataset.page));
      });
      document.querySelectorAll(`.view[data-addon="${a.id}"]`).forEach((view) => {
        view.querySelectorAll("[data-nav]").forEach((btn) => btn.addEventListener("click", () => showPage(btn.dataset.nav)));
        bindSettingControls(view);   // (its switches and number boxes, like the page's own)
      });
    } catch (err) {
      console.error(`Add-on ${a.id}:`, err);
    }
  }
  // Each part its scripts registered, bound once.
  Object.entries(GDQ_ADDONS).forEach(([name, hooks]) => {
    if (addonsBound.has(name)) return;
    addonsBound.add(name);
    try {
      if (hooks.bind) hooks.bind();
    } catch (err) {
      console.error(`Add-on ${name}:`, err);
    }
  });
  addonsLoaded = true;
  const tabs = $("side-tabs");
  if (tabs) tabs.dataset.sig = "";   // (Settings > Sidebar lists their tabs too)
  if (latestState) applyState(latestState);
  navRender();
}

function addonsRender(state) {
  if (!addonsLoaded) return;
  Object.entries(GDQ_ADDONS).forEach(([id, hooks]) => {
    try {
      if (hooks.render) hooks.render(state);
    } catch (err) {
      console.error(`Add-on ${id}:`, err);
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
      console.error(`Add-on ${id}:`, err);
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
      console.error(`Add-on ${id}:`, err);
    }
  });
}

// ---- the Add-ons tab ----

let adData = null;
let adTimer = null;
const AD_STATUS = {
  installed: ["active", "Installed"],
  update: ["paused", "Update ready"],
  restart: ["paused", "Restart to finish"],
  removing: ["muted", "Removed at restart"],
  available: ["window", "Not installed"],
};

function adSize(bytes) {
  return bytes >= 1048576 ? `${(bytes / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round(bytes / 1024))} KB`;
}

function adRowHtml(a) {
  const [cls, txt] = AD_STATUS[a.status] || AD_STATUS.available;
  const ver = a.status === "update" ? `${a.installed} → ${a.latest}` : a.waiting ? `${a.waiting} at restart` : a.installed || a.latest;
  const act = a.status === "available" ? ["install", "Install", "on"]
    : a.status === "update" ? ["install", "Update", "on"]
    : a.status === "removing" ? ["install", "Keep it", ""]
    : ["remove", "Remove", ""];
  const icon = a.icon || '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.3"><rect x="2.5" y="2.5" width="11" height="11" rx="2"/></svg>';
  const bits = [a.description, a.size && a.status === "available" ? adSize(a.size) : "", a.reason ? `Not in use: ${a.reason}` : ""].filter(Boolean);
  return `
    <div class="trow${a.installed && a.status !== "removing" ? " is-selected" : ""}" data-ad="${escapeHtml(a.id)}">
      <div class="app-cell">
        <span class="tile ad-tile">${icon}</span>
        <div style="min-width:0">
          <div class="app-title-line">
            <span class="app-name">${escapeHtml(a.name)}${a.beta ? ' <span class="beta-tag">Beta</span>' : ""}</span>
            <span class="app-exe" data-no-i18n>${escapeHtml(ver ? `v${ver}` : "")}</span>
          </div>
          <div class="app-win ad-desc">${escapeHtml(bits.join(" · "))}</div>
        </div>
      </div>
      <div><span class="pill ${cls}"><span class="dot"></span>${txt}</span></div>
      <button type="button" class="act ${act[2]}" data-ad-act="${act[0]}" ${adData && adData.busy ? "disabled" : ""}>${act[1]}</button>
    </div>`;
}

function adRender(d) {
  if (!d) return;
  adData = d;
  const q = ($("ad-search").value || "").trim().toLowerCase();
  const rows = (d.addons || []).filter((a) => !q || `${a.name} ${a.description}`.toLowerCase().includes(q));
  const installed = (d.addons || []).filter((a) => a.installed && a.status !== "removing").length;
  addonText("ad-count", `${(d.addons || []).length} ${(d.addons || []).length === 1 ? "add-on" : "add-ons"}`);
  addonText("ad-installed", installed ? `${installed} installed` : "none installed");
  addonText("ad-busy", d.busy || d.message || "");
  $("ad-restart").hidden = !d.restart;
  $("ad-beta-toggle").classList.toggle("on", Boolean(d.beta_on));
  $("ad-beta-toggle").setAttribute("aria-pressed", String(Boolean(d.beta_on)));
  addonText("ad-beta-desc", d.beta_on
    ? "On: add-ons still being tried show in the list, marked Beta. They may have bugs or stop working."
    : `Add-ons still being tried. They may have bugs or stop working, and they're marked Beta.${d.beta_hidden ? ` (${d.beta_hidden} hidden)` : ""}`);
  const body = $("ad-list-body");
  const sig = JSON.stringify([rows, d.busy, q]);
  if (body.dataset.sig === sig) return;
  body.dataset.sig = sig;
  if (!rows.length) {
    body.innerHTML = `<div class="list-empty">${d.loading ? "Loading add-ons..." : q ? "No add-ons match your search." : "No add-ons for this version of GD Quiet yet. Check again later."}</div>`;
    return;
  }
  body.innerHTML = rows.map(adRowHtml).join("");
}

async function adLoad() {
  const a = api();
  if (!a || !a.get_addon_store) return;
  try {
    adRender(await a.get_addon_store());
  } catch (_) {}
}

function adLoop() {
  clearTimeout(adTimer);
  if (navCurrent() !== "addons") return;
  adLoad();
  const quick = adData && (adData.loading || adData.busy);
  adTimer = setTimeout(adLoop, quick ? 1000 : pageHidden() ? 60000 : 10000);
}

function adBind() {
  $("ad-search").addEventListener("input", () => adRender(adData));
  $("ad-refresh").addEventListener("click", async () => {
    await mutate((a) => a.check_or_install_update());
    setTimeout(adLoad, 1500);
  });
  $("ad-list-body").addEventListener("click", async (e) => {
    const btn = e.target.closest("[data-ad-act]");
    if (!btn) return;
    const id = btn.closest("[data-ad]").dataset.ad;
    btn.disabled = true;
    try {
      adRender(btn.dataset.adAct === "remove" ? await api().addon_remove(id) : await api().addon_install(id));
    } catch (_) {}
    setTimeout(adLoop, 600);
  });
  // Beta add-ons: turned on only after agreeing to the warning; off straight away.
  const betaModal = (open) => {
    $("ad-beta-modal").hidden = !open;
    $("ad-beta-agree").checked = false;
    $("ad-beta-ok").disabled = true;
    if (open) $("ad-beta-agree").focus();
  };
  $("ad-beta-toggle").addEventListener("click", async () => {
    if (adData && adData.beta_on) {
      try { adRender(await api().addon_beta(false, false)); } catch (_) {}
    } else {
      betaModal(true);
    }
  });
  $("ad-beta-agree").addEventListener("change", () => { $("ad-beta-ok").disabled = !$("ad-beta-agree").checked; });
  $("ad-beta-ok").addEventListener("click", async () => {
    const agreed = $("ad-beta-agree").checked;
    betaModal(false);
    try { adRender(await api().addon_beta(true, agreed)); } catch (_) {}
  });
  $("ad-beta-cancel").addEventListener("click", () => betaModal(false));
  $("ad-beta-x").addEventListener("click", () => betaModal(false));
  $("ad-beta-modal").addEventListener("keydown", (e) => { if (e.key === "Escape") betaModal(false); });
  $("ad-restart-btn").addEventListener("click", async () => {
    $("ad-restart-btn").disabled = true;
    try {
      adRender(await api().addon_restart());
    } catch (_) {}
    $("ad-restart-btn").disabled = false;
  });
}
