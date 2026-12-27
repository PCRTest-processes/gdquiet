// GD Quiet page script: add-ons (addons.py, app_addons.py). The Add-ons tab lists the
// add-ons there are (like Apps to mute lists apps): install, update and remove them. Each
// installed one gets a sub-tab under Add-ons: its page, styles and scripts are put on the
// page here when GD Quiet starts. Its script registers itself in GDQ_ADDONS:
//   GDQ_ADDONS[name] = { bind(), render(state), page(page), preload(), levelBits(level), levelSig() }
// (all optional. preload: fetch and draw its page before the window shows (app-preload.js), so it's
// ready the first time it's opened; levelBits: extra details for a row of the Levels tab, as HTML; levelSig:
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
let addonPreloading = "";   // (the add-on page app-preload.js is getting ready: its loop runs once)
let addonPreloadJobs = [];
function addonLoop(page, load, ms) {
  clearTimeout(addonLoops[page]);
  if (addonPreloading && addonPreloading === page) {
    addonPreloadJobs.push(Promise.resolve().then(load).catch(() => {}));
    return;
  }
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
  btn.append(label);
  if (a.beta) {   // (next to the name, not in it: a long name left "..." where the tag should be)
    const tag = document.createElement("span");
    tag.className = "beta-tag";
    tag.textContent = "Beta";
    btn.append(tag);
  }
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

// The add-ons there are: each one's id, page and name (for the loading window, app-preload.js).
function addonsList() {
  return [...document.querySelectorAll("nav button[data-addon]")].map((b) => {
    const label = b.querySelector("span");
    return { id: b.dataset.addon, page: b.dataset.page, name: label ? label.childNodes[0].textContent.trim() : b.dataset.addon };
  });
}

// One add-on's page made ready before GD Quiet's window shows (app-preload.js), once: with its
// preload hook if it has one, else by running its page hook as if it was opened (its addonLoop
// fetches and draws once, without staying on; add-ons that fetch their own way only do so while
// their tab shows, so for them nothing happens).
async function addonPreloadOne(a) {
  const hooks = GDQ_ADDONS[a.id];
  if (!hooks) return;
  try {
    if (hooks.preload) {
      await hooks.preload();
      return;
    }
    if (!hooks.page || !a.page) return;
    addonPreloading = a.page;
    addonPreloadJobs = [];
    try {
      hooks.page(a.page);
    } finally {
      addonPreloading = "";
    }
    await Promise.all(addonPreloadJobs);
  } catch (err) {
    console.error(`Add-on ${a.id}:`, err);
  }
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
            <button type="button" class="app-name ad-name" data-ad-details title="Details">${escapeHtml(a.name)}</button>${a.beta
              ? ' <button type="button" class="beta-tag ad-beta-btn" data-ad-steps title="How far it is">Beta</button><button type="button" class="ad-why" data-ad-why aria-label="Why it\'s beta and what it needs" title="Why it\'s beta and what it needs">?</button>'
              : ""}
            <span class="app-exe" data-no-i18n>${escapeHtml(ver ? `v${ver}` : "")}</span>
          </div>
          <div class="app-win ad-desc">${bits.map((b) => `<span>${escapeHtml(b)}</span>`).join(" · ")}</div>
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
  addonText("ad-beta-desc", d.beta_on
    ? "On: add-ons still being tried show in the list, marked Beta. They may have bugs or stop working."
    : `Add-ons still being tried. They may have bugs or stop working, and they're marked Beta.${d.beta_hidden ? ` (${d.beta_hidden} hidden)` : ""}`);
  if (adInfoOpen) adInfo(adInfoOpen.id, adInfoOpen.mode, true);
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
    const row = e.target.closest("[data-ad]");
    const which = row && (adData && adData.addons || []).find((a) => a.id === row.dataset.ad);
    if (which && e.target.closest("[data-ad-why]")) { adWhy(which, e.target.closest("[data-ad-why]")); return; }
    if (which && e.target.closest("[data-ad-steps]")) { adInfo(which.id, "steps"); return; }
    if (which && e.target.closest("[data-ad-details]")) { adInfo(which.id, "details"); return; }
    const btn = e.target.closest("[data-ad-act]");
    if (!btn) return;
    const id = btn.closest("[data-ad]").dataset.ad;
    btn.disabled = true;
    try {
      adRender(btn.dataset.adAct === "remove" ? await api().addon_remove(id) : await api().addon_install(id));
    } catch (_) {}
    setTimeout(adLoop, 600);
  });
  // The "?" popup closes when you click anywhere else; the details close with Close, X or Escape.
  document.addEventListener("click", (e) => {
    if (!$("ad-why-pop").hidden && !e.target.closest("#ad-why-pop") && !e.target.closest("[data-ad-why]")) $("ad-why-pop").hidden = true;
  });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") { $("ad-why-pop").hidden = true; adInfoClose(); } });
  $("ad-info-x").addEventListener("click", adInfoClose);
  $("ad-info-close").addEventListener("click", adInfoClose);
  $("ad-info-act").addEventListener("click", async () => {
    const a = adInfoOpen && (adData.addons || []).find((x) => x.id === adInfoOpen.id);
    if (!a) return;
    $("ad-info-act").disabled = true;
    try {
      adRender(a.status === "available" || a.status === "update" || a.status === "removing" ? await api().addon_install(a.id) : await api().addon_remove(a.id));
    } catch (_) {}
    $("ad-info-act").disabled = false;
  });
  $("ad-info-body").addEventListener("click", async (e) => {
    const b = e.target.closest("[data-ad-vote]");
    if (!b || !adInfoOpen) return;
    b.disabled = true;
    try { adRender(await api().addon_confidence(adInfoOpen.id, b.dataset.adVote === "yes")); } catch (_) {}
  });
  $("ad-info-body").addEventListener("click", async (e) => {
    const b = e.target.closest("[data-ad-test]");
    if (!b || !adInfoOpen) return;
    const note = $("ad-info-body").querySelector("[data-ad-test-note]");
    b.disabled = true;
    try { adRender(await api().addon_test(adInfoOpen.id, b.dataset.adTest === "yes", note ? note.value : "")); } catch (_) {}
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

// ---- an add-on's details, why it's beta, and how far it is ----

let adInfoOpen = null;   // {id, mode}: the details window on screen

function adEl(tag, cls, text) {
  const el = document.createElement(tag);
  if (cls) el.className = cls;
  if (text !== undefined) el.textContent = text;
  return el;
}

// The "?" by the Beta tag: why it's beta, and what it needs.
function adWhy(a, anchor) {
  const pop = $("ad-why-pop");
  addonText("ad-why-reason", a.beta_reason || "It's still being tried.");
  $("ad-why-needs").replaceChildren(...(a.requires && a.requires.length ? a.requires : ["Nothing extra"]).map((r) => adEl("li", "", r)));
  pop.hidden = false;
  const r = anchor.getBoundingClientRect(), z = typeof uiZoom === "function" ? uiZoom() : 1;
  pop.style.left = `${Math.min(window.innerWidth / z - 340, r.left / z)}px`;
  pop.style.top = `${r.bottom / z + 6}px`;
}

// The steps a beta add-on goes through before its Beta tag comes off, and the one it's on.
// `who`: { owner, staff } from the store (the owner counts as 3; staff in the GD Quiet Discord, 1 each).
function adSteps(a, who) {
  const box = adEl("div", "ad-steps");
  const list = adEl("ol", "ad-step-list");
  (a.steps || []).forEach((st, i) => {
    const li = adEl("li", st.done ? "done" : i === a.step ? "now" : "todo");
    li.append(adEl("i", "ad-step-dot", st.done ? "✓" : String(i + 1)));
    const t = adEl("span", "ad-step-label", st.label);
    if (st.id === "staff") {
      const c = a.confidence || { total: 0, needed: 3 };
      t.append(adEl("small", "", ` · ${Math.min(c.total, c.needed)} of ${c.needed} staff`));
    }
    if (st.id === "tested" && a.tests && !st.done) {
      t.append(adEl("small", "", ` · ${Math.min(a.tests.works, a.tests.needed)} of ${a.tests.needed} Beta Testers say it works`));
    }
    if (i === a.step) t.append(adEl("small", "ad-step-now", " · it's on this step"));
    li.append(t);
    list.append(li);
  });
  box.append(list);
  if (a.beta) {
    const c = a.confidence || { total: 0, needed: 3, owner: false, mine: false };
    const staff = adEl("div", "ad-staff");
    staff.append(adEl("b", "", "Staff confidence"),
      adEl("span", "sub-desc", `${c.needed} staff have to say they're confident in it before its Beta tag can come off. ` +
        `So far: ${Math.min(c.total, c.needed)} of ${c.needed}. The owner counts as 3, and each staff member in the GD Quiet Discord as 1.`));
    const owner = Boolean(who && who.owner);
    if (owner || (who && who.staff)) {
      const given = owner ? c.owner : c.mine;
      const label = given ? "Take back my confidence" : owner ? "I'm confident in it (counts as 3 staff)" : "I'm confident in it (counts as 1 staff)";
      const b = adEl("button", "btn sm " + (given ? "ghost" : "primary"), label);
      b.type = "button";
      b.dataset.adVote = given ? "no" : "yes";
      staff.append(b);
      if (!owner) staff.append(adEl("span", "sub-desc", "You're staff in the GD Quiet Discord."));
    }
    // Beta Testers (and staff) in the GD Quiet Discord: does it work on this PC? (Installed ones.)
    if ((who && (who.beta_tester || who.staff)) && a.installed) {
      const tst = adEl("div", "ad-test");
      const mine = a.tests ? a.tests.mine : null;
      tst.append(adEl("b", "", "Test it on your PC"),
        adEl("span", "sub-desc", mine === null || mine === undefined
          ? "Does it work for you? Your answer goes to #beta-feedback in the GD Quiet Discord, with your Windows and GD Quiet versions."
          : mine ? "You said it works on your PC. You can change your answer." : "You said it doesn't work on your PC. You can change your answer."));
      const row = adEl("div", "ad-test-row");
      const note = adEl("input", "inp");
      note.placeholder = "What happened? (optional)";
      note.maxLength = 500;
      note.dataset.adTestNote = "1";
      const yes = adEl("button", "btn sm " + (mine === true ? "primary" : "ghost"), "Works on my PC");
      const no = adEl("button", "btn sm " + (mine === false ? "primary" : "ghost"), "Doesn't work");
      yes.type = no.type = "button";
      yes.dataset.adTest = "yes";
      no.dataset.adTest = "no";
      row.append(note, yes, no);
      tst.append(row);
      box.append(tst);
    }
    box.append(staff);
  }
  return box;
}

// "Version 1.0.2 · 12 KB", each part an element of its own (translated one by one).
function adParts(parts) {
  const line = adEl("span", "sub-desc");
  parts.filter(Boolean).forEach((p, i) => { if (i) line.append(" · "); line.append(adEl("span", "", p)); });
  return line;
}

function adInfo(id, mode, refresh) {
  const a = (adData && adData.addons || []).find((x) => x.id === id);
  if (!a) { adInfoClose(); return; }
  if (refresh && $("ad-info-modal").hidden) return;
  adInfoOpen = { id, mode };
  $("ad-info-icon").innerHTML = a.icon || "";   // (a plain drawing only: addons.safe_svg)
  addonText("ad-info-name", a.name);
  $("ad-info-tags").innerHTML = a.beta ? '<span class="beta-tag">Beta</span>' : "";
  const body = $("ad-info-body");
  const parts = [];
  const section = (title, ...kids) => { const s = adEl("div", "ad-info-sec"); s.append(adEl("b", "ad-info-k", title), ...kids); return s; };
  const ver = a.installed ? `Version ${a.installed} on this PC` + (a.latest && a.latest !== a.installed ? `, ${a.latest} out` : "") : a.latest ? `Version ${a.latest}` : "";
  const about = section("About", adEl("p", "", a.description || ""), adParts([ver, a.size ? adSize(a.size) : ""]));
  const needs = adEl("ul", "ad-info-list");
  needs.replaceChildren(...(a.requires && a.requires.length ? a.requires : ["Nothing extra"]).map((r) => adEl("li", "", r)));
  const needsSec = section("It needs", needs);
  const notes = adEl("ul", "ad-info-list");
  notes.replaceChildren(...(a.notes || []).map((n) => adEl("li", "", n)));
  const notesSec = a.notes && a.notes.length ? section("What's new", notes) : null;
  const betaSec = a.beta ? section("Why it's beta", adEl("p", "", a.beta_reason || "It's still being tried.")) : null;
  const stepsSec = a.beta ? section("How far it is", adSteps(a, { owner: adData.owner, staff: adData.staff, beta_tester: adData.beta_tester })) : null;
  if (mode === "steps") parts.push(stepsSec, betaSec, about, needsSec, notesSec);
  else parts.push(about, betaSec, needsSec, stepsSec, notesSec);
  // Drawn again every few seconds: a note being typed stays, with the cursor where it was.
  const typed = refresh ? body.querySelector("[data-ad-test-note]") : null;
  const note = typed ? { text: typed.value, focus: document.activeElement === typed, from: typed.selectionStart, to: typed.selectionEnd } : null;
  body.replaceChildren(...parts.filter(Boolean));
  const field = note ? body.querySelector("[data-ad-test-note]") : null;
  if (field) {
    field.value = note.text;
    if (note.focus) {
      field.focus({ preventScroll: true });
      try { field.setSelectionRange(note.from, note.to); } catch (_) {}
    }
  }
  if (a.reason) body.prepend(adEl("p", "ad-info-warn", `Not in use: ${a.reason}`));
  const act = a.status === "available" ? "Install" : a.status === "update" ? "Update" : a.status === "removing" ? "Keep it" : "Remove";
  addonText("ad-info-act", act);
  $("ad-info-act").className = "btn sm " + (act === "Remove" ? "ghost" : "primary");
  $("ad-info-act").disabled = Boolean(adData.busy);
  $("ad-info-modal").hidden = false;
}

function adInfoClose() {
  adInfoOpen = null;
  $("ad-info-modal").hidden = true;
}
