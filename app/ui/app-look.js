// GD Quiet page script: Settings' Look (theme, text size), searching the settings, the
// keyboard shortcuts list, Windows notifications and Troubleshooting.

// ---- Look ----

const lookDark = window.matchMedia ? window.matchMedia("(prefers-color-scheme: light)") : null;
let lookTheme = "";

// The page is drawn bigger with CSS zoom; mouse positions aren't, so menus placed at the
// mouse divide by this.
function uiZoom() {
  return Number(document.documentElement.dataset.zoom || 1) || 1;
}

function renderLook(cfg) {
  // (Booster: a thank-you for boosting the GD Quiet Discord; for anyone else it's Dark.)
  // (Anyone with the supporter perks: boosting, given them, or the team's roles.)
  const booster = Boolean(latestState && (latestState.discord_booster || latestState.discord_gifted || (latestState.discord_perks || []).length));
  const want = ["dark", "light", "system"].includes(cfg.theme) || (cfg.theme === "booster" && booster) ? cfg.theme : "dark";
  const theme = want === "system" ? (lookDark && lookDark.matches ? "light" : "dark") : want;
  const root = document.documentElement;
  if (theme !== lookTheme) {
    const changed = lookTheme !== "";
    lookTheme = theme;
    root.dataset.theme = theme;
    chReadTheme();
    if (changed) {
      // Charts are only redrawn when their numbers change, and some only when they're
      // fetched: forget what's drawn and load the tab you're on again, in the new colors.
      document.querySelectorAll("[data-sig]").forEach((el) => { el.dataset.sig = ""; });
      if (typeof heartHistAt === "number") heartHistAt = 0;   // (Heart rate's history: fetched every 15 s)
      const page = navCurrent();
      if (page) setTimeout(() => showPage(page), 0);
    }
  }
  const size = ["100", "110", "125", "150"].includes(String(cfg.text_size)) ? String(cfg.text_size) : "100";
  const zoom = String(Number(size) / 100);
  if (root.dataset.zoom !== zoom) {
    root.dataset.zoom = zoom;
    root.style.zoom = zoom === "1" ? "" : zoom;
    root.style.setProperty("--zoom", zoom);
    if (typeof sideLevelFit === "function") sideLevelFit(true);
  }
  $("set-theme-booster").hidden = !booster;
  lookAccent(cfg);
  snowRender(cfg);
  const themeSel = $("set-theme");
  if (document.activeElement !== themeSel) themeSel.value = want;
  const sizeSel = $("set-text-size");
  if (document.activeElement !== sizeSel) sizeSel.value = size;
  $("notify-kinds").classList.toggle("off", !cfg.notify_enabled);
  keysRender(cfg);
}

// ---- Searching the settings ----

let searchHits = [];
let searchAt = -1;

const searchFold = (s) => String(s || "").normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();

function searchPageName(page) {
  const b = navButton(page);
  if (!b) return "";
  const span = b.querySelector("span");
  return ((span || b).firstChild || {}).textContent ? (span || b).firstChild.textContent.trim() : "";
}

// Every setting row on every tab you can open, read from the page as it shows now (so
// in your language, and without the ones switched off for your setup).
function searchIndex() {
  const rows = [];
  document.querySelectorAll("section.view .togrow, section.view .setrow, section.view .prow").forEach((row) => {
    const view = row.closest("section.view");
    const page = view.id.replace(/^view-/, "");
    // (Settings' own parts, even folded away; the Staff tab's only for those who have it.)
    if (!navButton(page) || (!navAvailable(page) && !NAV_GROUPS.settings.includes(page))) return;
    for (let el = row; el && el !== view; el = el.parentElement) if (el.hidden) return;
    const labelEl = row.querySelector(":scope > .l, .prow-l, :scope > div > span:first-child, :scope > span:first-child");
    if (!labelEl) return;
    const label = (labelEl.firstChild && labelEl.firstChild.nodeType === 3 ? labelEl.firstChild.textContent : labelEl.textContent).trim();
    if (!label) return;
    const descEl = row.querySelector(".sub-desc, .prow-s");
    rows.push({ row, page, label, desc: descEl ? descEl.textContent.trim() : "", where: searchPageName(page) });
  });
  return rows;
}

function searchRun() {
  const box = $("set-search-results");
  const words = searchFold($("set-search").value).split(/\s+/).filter(Boolean);
  if (!words.length) {
    box.hidden = true;
    searchHits = [];
    return;
  }
  const scored = [];
  searchIndex().forEach((r) => {
    const label = searchFold(r.label), all = `${label} ${searchFold(r.desc)} ${searchFold(r.where)}`;
    if (!words.every((w) => all.includes(w))) return;
    scored.push([words.every((w) => label.includes(w)) ? 0 : 1, r]);   // name matches first
  });
  scored.sort((a, b) => a[0] - b[0]);
  searchHits = scored.slice(0, 8).map((x) => x[1]);
  searchAt = searchHits.length ? 0 : -1;
  box.textContent = "";
  if (!searchHits.length) {
    box.appendChild(hrEl("div", "No settings found.", "set-search-none"));
  }
  searchHits.forEach((r, i) => {
    const b = hrEl("button", undefined, "set-search-hit");
    b.type = "button";
    b.setAttribute("role", "option");
    b.id = `set-search-hit-${i}`;
    b.append(hrEl("b", r.label), hrEl("span", r.desc ? `${r.where} · ${r.desc}` : r.where, "sub-desc"));
    b.addEventListener("mousedown", (e) => e.preventDefault());   // (keeps the box focused)
    b.addEventListener("click", () => searchGo(r));
    box.appendChild(b);
  });
  searchMark();
  box.hidden = false;
}

function searchMark() {
  $("set-search-results").querySelectorAll(".set-search-hit").forEach((b, i) => b.classList.toggle("on", i === searchAt));
  $("set-search").setAttribute("aria-activedescendant", searchAt >= 0 ? `set-search-hit-${searchAt}` : "");
}

function searchGo(r) {
  $("set-search-results").hidden = true;
  if (r.page !== navCurrent()) showPage(r.page);
  requestAnimationFrame(() => {
    r.row.scrollIntoView({ block: "center", behavior: "smooth" });
    r.row.classList.remove("found");
    void r.row.offsetWidth;
    r.row.classList.add("found");
    const control = r.row.querySelector("button, select, input");
    if (control) control.focus({ preventScroll: true });
  });
}

// ---- Keyboard shortcuts ----

function keysRender(cfg) {
  const list = $("keys-hotkeys");
  const rows = [
    ["Pause or resume watching", cfg.watch_toggle_hotkey],
    ["Mute here", cfg.mute_here_hotkey],
    ["Discord deafen (pressed for you)", cfg.deafen_hotkey],
  ];
  const sig = JSON.stringify(rows.map(([, hk]) => (hk && hk.label) || ""));
  if (list.dataset.sig === sig) return;
  list.dataset.sig = sig;
  list.textContent = "";
  rows.forEach(([what, hk]) => {
    const row = hrEl("div", undefined, "keys-row");
    row.appendChild(hrEl("span", what));
    if (hk && hk.label) row.appendChild(hrEl("kbd", hk.label));
    else row.appendChild(hrEl("span", "Not set", "sub-desc"));
    list.appendChild(row);
  });
}

let keysBack = null;
function keysOpen() {
  keysBack = document.activeElement;
  $("keys-modal").hidden = false;
  $("keys-close").focus();
}
function keysClose() {
  if ($("keys-modal").hidden) return;
  $("keys-modal").hidden = true;
  if (keysBack && keysBack.isConnected) keysBack.focus();
}

// ---- Troubleshooting > Why it muted ----

let mutesBack = null;
let mutesTimer = 0;

async function mutesLoad() {
  if (!api() || !api().get_mute_log) return;
  let res = null;
  try {
    res = await api().get_mute_log();
  } catch (_) {
    res = null;
  }
  const entries = res && Array.isArray(res.entries) ? res.entries : [];
  const box = $("mutes-list");
  const sig = JSON.stringify(entries.map((e) => e.at));
  if (box.dataset.sig === sig && box.dataset.shown) return;
  box.dataset.sig = sig;
  box.dataset.shown = "1";
  $("mutes-none").hidden = entries.length > 0;
  box.replaceChildren(...entries.map((e) => {
    const row = document.createElement("div");
    row.className = "mute-row" + (e.muted ? (e.what === "Ducked" ? " duck" : " on") : "");
    row.setAttribute("role", "listitem");
    const dot = document.createElement("span");
    dot.className = "dot";
    const head = document.createElement("span");
    const what = document.createElement("b");
    what.textContent = e.what;
    const why = document.createElement("span");
    why.className = "mute-why";
    why.textContent = e.why;
    head.append(what, why);
    const when = document.createElement("time");
    const d = new Date(e.at * 1000);
    when.textContent = d.toLocaleTimeString();
    when.dateTime = d.toISOString();
    const sub = document.createElement("span");
    sub.className = "mute-sub";
    const bits = [];
    if (typeof e.percent === "number") {
      const pct = Number(e.percent).toFixed(2).replace(/\.?0+$/, "");
      bits.push(e.source === "game memory" ? `Read ${pct}% from game memory` : `Read ${pct}% from the screen`);
    }
    if (e.level) bits.push(e.level);
    if (Array.isArray(e.apps) && e.apps.length) bits.push(e.apps.join(", "));
    sub.replaceChildren(...bits.map((b) => { const s = document.createElement("span"); s.textContent = b; return s; }));
    row.append(dot, head, when);
    if (bits.length) row.append(sub);
    return row;
  }));
}

function mutesOpen() {
  mutesBack = document.activeElement;
  $("mutes-list").dataset.shown = "";
  $("mutes-modal").hidden = false;
  $("mutes-close").focus();
  mutesLoad();
  clearInterval(mutesTimer);
  mutesTimer = setInterval(mutesLoad, 1500);   // (new ones show up while it's open)
}

function mutesClose() {
  if ($("mutes-modal").hidden) return;
  clearInterval(mutesTimer);
  $("mutes-modal").hidden = true;
  if (mutesBack && mutesBack.isConnected) mutesBack.focus();
}

// ---- Troubleshooting ----

let troubleArmed = null;
function troubleSay(text, bad) {
  const el = $("trouble-msg");
  el.textContent = text;
  el.classList.toggle("bad", Boolean(bad));
}

// A supporter's own accent colour (the accent perk): GD Quiet's buttons and highlights in it.
function lookPerk(name) {
  return Boolean(latestState && (latestState.discord_perks || []).includes(name));
}

function lookAccent(cfg) {
  const allowed = lookPerk("accent");
  $("set-accent-row").hidden = !allowed;
  const hex = /^#[0-9a-f]{6}$/i.test(String(cfg.accent_color || "")) ? String(cfg.accent_color).toLowerCase() : "";
  const want = allowed && hex ? hex : "";
  const root = document.documentElement;
  if (root.dataset.accent !== want) {
    root.dataset.accent = want;
    if (!want) {
      ["--accent", "--accent-hover", "--accent-soft", "--accent-ink"].forEach((v) => root.style.removeProperty(v));
    } else {
      const [r, g, b] = [1, 3, 5].map((i) => parseInt(want.slice(i, i + 2), 16));
      const mix = (c, t, f) => Math.round(c + (t - c) * f);
      root.style.setProperty("--accent", want);
      root.style.setProperty("--accent-hover", `rgb(${mix(r, 255, 0.15)},${mix(g, 255, 0.15)},${mix(b, 255, 0.15)})`);
      root.style.setProperty("--accent-soft", `rgba(${r},${g},${b},.14)`);
      root.style.setProperty("--accent-ink", `rgb(${mix(r, 255, 0.45)},${mix(g, 255, 0.45)},${mix(b, 255, 0.45)})`);
    }
  }
  if (document.activeElement !== $("set-accent")) $("set-accent").value = hex || "#2d7e8f";
}

function lookBind() {
  snowBind();
  $("set-accent").addEventListener("change", async () => { await mutate((a) => a.set_setting("accent_color", $("set-accent").value)); flashSaved(); });
  $("set-accent-reset").addEventListener("click", async () => { await mutate((a) => a.set_setting("accent_color", "")); flashSaved(); });
  $("set-theme").addEventListener("change", async () => {
    await mutate((a) => a.set_setting("theme", $("set-theme").value));
    flashSaved();
  });
  $("set-text-size").addEventListener("change", async () => {
    await mutate((a) => a.set_setting("text_size", $("set-text-size").value));
    flashSaved();
  });
  if (lookDark && lookDark.addEventListener) {
    lookDark.addEventListener("change", () => { if (latestState) renderLook(latestState.cfg || {}); });
  }

  const input = $("set-search");
  input.addEventListener("input", searchRun);
  input.addEventListener("focus", () => { if (input.value.trim()) searchRun(); });
  input.addEventListener("blur", () => setTimeout(() => { $("set-search-results").hidden = true; }, 120));
  input.addEventListener("keydown", (e) => {
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      if (!searchHits.length) return;
      e.preventDefault();
      searchAt = (searchAt + (e.key === "ArrowDown" ? 1 : -1) + searchHits.length) % searchHits.length;
      searchMark();
    } else if (e.key === "Enter" && searchAt >= 0) {
      e.preventDefault();
      searchGo(searchHits[searchAt]);
    } else if (e.key === "Escape") {
      input.value = "";
      $("set-search-results").hidden = true;
    }
  });

  $("keys-close").addEventListener("click", keysClose);
  $("keys-modal").addEventListener("click", (e) => { if (e.target === $("keys-modal")) keysClose(); });
  document.querySelectorAll("[data-keys-close]").forEach((b) => b.addEventListener("click", keysClose));
  $("trouble-keys-btn").addEventListener("click", keysOpen);
  $("trouble-mutes-btn").addEventListener("click", mutesOpen);
  $("mutes-close").addEventListener("click", mutesClose);
  $("mutes-modal").addEventListener("click", (e) => { if (e.target === $("mutes-modal")) mutesClose(); });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !$("mutes-modal").hidden) mutesClose();
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !$("keys-modal").hidden) {
      e.preventDefault();
      keysClose();
    } else if (e.ctrlKey && !e.altKey && (e.key === "/" || e.code === "Slash")) {
      e.preventDefault();
      if ($("keys-modal").hidden) keysOpen(); else keysClose();
    } else if (e.ctrlKey && !e.altKey && !e.shiftKey && (e.key === "f" || e.key === "F")) {
      e.preventDefault();
      keysClose();
      if (navCurrent() !== "settings") showPage("settings");
      requestAnimationFrame(() => { $("set-search").focus(); $("set-search").select(); });
    } else if (e.ctrlKey && !e.altKey && !e.shiftKey && e.code === "Backquote" && conOn()) {   // (the key, whatever's on it)
      e.preventDefault();
      keysClose();
      conToggle();
    }
  });

  $("notify-test-btn").addEventListener("click", async () => {
    await mutate((a) => a.test_notification());
    ntLoad();
  });
  $("popup-test-btn").addEventListener("click", () => mutate((a) => a.popup_test()));
  $("set-popup-sound").addEventListener("change", async () => { await mutate((a) => a.set_setting("popup_sound", $("set-popup-sound").value)); flashSaved(); });
  $("nt-recent").addEventListener("toggle", () => { if ($("nt-recent").open) ntLoad(); });
  $("nt-clear").addEventListener("click", async () => {
    if (!api()) return;
    try { ntRender(await api().clear_notifications()); } catch (_) {}
  });

  $("trouble-help-btn").addEventListener("click", () => api() && api().open_url("https://plugtopower.com/gdquiet/help"));
  $("trouble-diag-btn").addEventListener("click", async () => {
    if (!api()) return;
    try {
      const text = await api().get_diagnostics();
      const ok = await api().copy_text(text);
      troubleSay(ok ? "Copied. Paste it into your bug report or message." : "Couldn't copy it.", !ok);
    } catch (_) {
      troubleSay("Couldn't copy it.", true);
    }
  });
  $("trouble-reset-btn").addEventListener("click", async () => {
    const btn = $("trouble-reset-btn");
    if (!troubleArmed) {
      btn.textContent = "Click again to reset";
      troubleArmed = setTimeout(() => { troubleArmed = null; btn.textContent = "Reset"; }, 4000);
      return;
    }
    clearTimeout(troubleArmed);
    troubleArmed = null;
    btn.textContent = "Reset";
    await mutate((a) => a.reset_defaults());
    troubleSay("Settings reset. Undo shows at the bottom for 30 seconds.");
    flashSaved();
  });
}

// ---- Settings > Windows notifications > Recent notifications ----

const NT_WHY = {
  shown: "Shown",
  test: "Test",
  window: "Not shown: GD Quiet was in front",
  playing: "Not shown: you were playing",
  later: "Waiting until you stop playing",
  off: "Not shown: switched off",
  no_tray: "Couldn't show it",
  failed: "Couldn't show it",
};

function ntWhen(at) {
  const s = Date.now() / 1000 - Number(at || 0);
  if (s < 86400) return timeAgo(at);
  return new Date(at * 1000).toLocaleDateString(i18nLocale(), { month: "short", day: "numeric" });
}

function ntRender(d) {
  const rows = (d && d.rows) || [];
  $("nt-count").textContent = rows.length ? `(${rows.length})` : "";
  $("nt-clear").hidden = !rows.length;
  const box = $("nt-list");
  const sig = JSON.stringify(rows.map((r) => [r.at, r.why, r.times]));
  if (box.dataset.sig === sig) return;
  box.dataset.sig = sig;
  box.innerHTML = rows.length ? rows.map((r) => {
    const times = r.times > 1 ? ` ×${r.times}` : "";
    return `<div class="nt-row"><div class="nt-head"><b>${escapeHtml(r.title)}</b><span class="nt-when">${escapeHtml(ntWhen(r.at))}</span></div>`
      + `<div class="nt-text">${escapeHtml(r.text)}</div>`
      + `<span class="nt-why${r.why === "shown" || r.why === "test" ? " shown" : ""}">${escapeHtml(NT_WHY[r.why] || r.why)}${times}</span></div>`;
  }).join("") : '<div class="nt-empty">Nothing yet.</div>';
}

async function ntLoad() {
  if (!api() || !api().get_notifications) return;
  try { ntRender(await api().get_notifications()); } catch (_) {}
}
