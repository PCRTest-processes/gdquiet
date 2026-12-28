// GD Quiet page script: Shared state and small helpers. The other app-*.js files share these (classic
// scripts share one scope); index.html loads them in order and app-start.js starts it all.

let apiWatched = null;   // (the same calls, counted: while app-preload.js opens every tab)
const api = () => apiWatched || (window.pywebview && window.pywebview.api ? window.pywebview.api : null);

let latestState = null;
let recordingTarget = null; // 'watch' | 'deafen' | 'here' | null
let resetArmed = false;
let resetTimer = null;
let pollTimer = null;
let mutationEpoch = 0;
let activeMutations = 0;
let activeSlider = null;

const $ = (id) => document.getElementById(id);

// A % as it's saved, without needless digits: 62.5, 63, 33.333.
function shortPct(value) {
  return Number(Number(value).toFixed(3));
}

function setSliderFill(el, value) {
  if (!el || activeSlider === el) return;
  const pct = Math.max(0, Math.min(100, Number(value) || 0));
  if (Number(el.value) !== pct) {
    el.value = pct;
  }
  el.style.setProperty("--fill", pct + "%");
}

// The page's small choices (folded and hidden level categories, open sidebar groups...).
// WebView2 runs in private mode, so localStorage is emptied at every start: GD Quiet
// keeps a copy in its settings, put back by prefsLoad before anything is drawn.
function prefGet(key) {
  try {
    return localStorage.getItem(key);
  } catch (_) {
    return null;
  }
}

function prefJson(key, fallback) {
  try {
    const value = JSON.parse(prefGet(key) || "null");
    return value === null ? fallback : value;
  } catch (_) {
    return fallback;
  }
}

function prefSet(key, value) {
  try {
    localStorage.setItem(key, value);
  } catch (_) {}
  try {
    const a = api();
    if (a && a.set_page_pref) Promise.resolve(a.set_page_pref(key, value)).catch(() => {});
  } catch (_) {}
}

async function prefsLoad() {
  try {
    const a = api();
    const prefs = a && a.get_page_prefs ? await a.get_page_prefs() : null;
    if (prefs && typeof prefs === "object") {
      for (const [key, value] of Object.entries(prefs)) {
        if (typeof value === "string") {
          try {
            localStorage.setItem(key, value);
          } catch (_) {}
        }
      }
    }
  } catch (_) {}
  levelPrefsRead();
  navPrefsRead();
  spPrefsRead();
}

let savedHideTimer = null;

let mutateRefused = false;   // the change just sent wasn't taken (the bar at the bottom says why)
function flashSaved() {
  if (mutateRefused) return;
  document.querySelectorAll(".saved").forEach((el) => el.classList.add("show"));
  clearTimeout(savedHideTimer);
  savedHideTimer = setTimeout(() => {
    document.querySelectorAll(".saved").forEach((el) => el.classList.remove("show"));
  }, 1800);
}

// GD Quiet minimized or in the tray (from get_live, the window's real state: a
// hidden WebView2 can still report "visible"). Every refresh loop slows right down.
let windowHidden = false;
function pageHidden() {
  return windowHidden || document.visibilityState === "hidden";
}

function escapeHtml(s) {
  return String(s || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

// Minimal, safe Markdown for release notes: headings, "-"/"*" bullet lists,
// **bold** and `code`. Text is HTML-escaped before any formatting is added.
function renderNotesMarkdown(md) {
  const inline = (text) =>
    escapeHtml(text)
      .replace(/`([^`]+)`/g, "<code>$1</code>")
      .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
  const out = [];
  let inList = false;
  const closeList = () => {
    if (inList) {
      out.push("</ul>");
      inList = false;
    }
  };
  for (const rawLine of String(md || "").split(/\r?\n/)) {
    const line = rawLine.trim();
    if (!line || /^(-{3,}|\*{3,}|_{3,})$/.test(line)) {
      closeList();
      continue;
    }
    const heading = line.match(/^#{1,6}\s+(.*)$/);
    const bullet = line.match(/^[-*•]\s+(.*)$/);
    if (heading) {
      closeList();
      out.push(`<div class="pn-head">${inline(heading[1])}</div>`);
    } else if (bullet) {
      if (!inList) {
        out.push("<ul>");
        inList = true;
      }
      out.push(`<li>${inline(bullet[1])}</li>`);
    } else {
      closeList();
      out.push(`<p>${inline(line)}</p>`);
    }
  }
  closeList();
  return out.join("");
}

// Where a setting's Apply button was: "edit" (typed, not saved yet), "saved" (for a
// moment), "bad" (not a number), or "" (nothing to say).
const applyTimers = {};
function setApplyState(key, kind) {
  const el = document.querySelector(`.apply-state[data-state-for="${key}"]`);
  if (!el) return;
  clearTimeout(applyTimers[key]);
  el.className = "apply-state" + (kind ? " " + kind : "");
  el.textContent = kind === "edit" ? "Enter to save" : kind === "saved" ? "Saved" : kind === "bad" ? "Not a number" : "";
  if (kind === "saved") applyTimers[key] = setTimeout(() => setApplyState(key, ""), 1800);
}

async function mutate(fn) {
  if (!api()) return null;
  mutationEpoch += 1;
  const myEpoch = mutationEpoch;
  const refusals = (latestState && latestState.refusals) || 0;
  mutateRefused = false;
  activeMutations += 1;
  try {
    const st = await fn(api());
    if (st && st.refusals > refusals) {
      mutateRefused = true;
      setTimeout(() => { mutateRefused = false; }, 0);   // (only for what comes right after this)
    }
    if (st && myEpoch === mutationEpoch) {
      applyState(st);
    }
    return st;
  } finally {
    activeMutations = Math.max(0, activeMutations - 1);
  }
}

function tileMeta(procName, displayName, iconDataUrl) {
  if (iconDataUrl) {
    return {
      cls: "has-img",
      svg: `<img class="tile-img" src="${iconDataUrl}" alt="" />`,
    };
  }
  const p = (procName || "").toLowerCase();
  if (p.includes("discord")) {
    return {
      cls: "t-discord",
      svg: '<svg viewBox="0 0 24 24" fill="currentColor"><path d="M19.54 5.33A16.5 16.5 0 0 0 15.42 4a11.3 11.3 0 0 0-.52 1.07 15.2 15.2 0 0 0-5.8 0A11.3 11.3 0 0 0 8.58 4a16.5 16.5 0 0 0-4.12 1.33C1.86 9.35 1.15 13.27 1.5 17.13a16.6 16.6 0 0 0 5.04 2.57c.41-.56.77-1.15 1.08-1.78-.59-.22-1.16-.5-1.7-.82.14-.11.28-.22.42-.33 3.28 1.53 6.84 1.53 10.08 0 .14.11.28.22.42.33-.54.32-1.11.6-1.7.82.31.63.67 1.22 1.08 1.78a16.6 16.6 0 0 0 5.04-2.57c.41-4.47-.7-8.35-2.72-11.8ZM8.98 14.77c-.98 0-1.78-.91-1.78-2.02s.78-2.02 1.78-2.02c1 0 1.8.91 1.78 2.02 0 1.11-.78 2.02-1.78 2.02Zm6.04 0c-.98 0-1.78-.91-1.78-2.02s.78-2.02 1.78-2.02c1 0 1.8.91 1.78 2.02 0 1.11-.78 2.02-1.78 2.02Z"/></svg>',
    };
  }
  if (p.includes("chrome")) {
    return {
      cls: "t-chrome",
      svg: '<svg viewBox="0 0 24 24" fill="none"><circle cx="12" cy="12" r="9" stroke="#60a5fa" stroke-width="1.8"/><circle cx="12" cy="12" r="3.5" fill="#60a5fa"/><path d="M12 8.5h8.29M15.03 13.75l-4.15 7.18M8.97 13.75L4.82 6.57" stroke="#60a5fa" stroke-width="1.7" stroke-linecap="round"/></svg>',
    };
  }
  if (p.includes("obs")) {
    return {
      cls: "t-obs",
      svg: '<svg viewBox="0 0 24 24" fill="currentColor"><circle cx="12" cy="12" r="10" fill="none" stroke="currentColor" stroke-width="1.6"/><path d="M12 12C9.3 11.6 7.9 9.7 8.3 7.6 8.7 5.5 10.6 4.3 12.9 4.6 15.9 5 17.9 7.2 18.3 10 16.9 8.4 15.2 7.9 13.7 8.5 12.2 9.1 11.6 10.4 12 12Z"/><path d="M12 12C9.3 11.6 7.9 9.7 8.3 7.6 8.7 5.5 10.6 4.3 12.9 4.6 15.9 5 17.9 7.2 18.3 10 16.9 8.4 15.2 7.9 13.7 8.5 12.2 9.1 11.6 10.4 12 12Z" transform="rotate(120 12 12)"/><path d="M12 12C9.3 11.6 7.9 9.7 8.3 7.6 8.7 5.5 10.6 4.3 12.9 4.6 15.9 5 17.9 7.2 18.3 10 16.9 8.4 15.2 7.9 13.7 8.5 12.2 9.1 11.6 10.4 12 12Z" transform="rotate(240 12 12)"/></svg>',
    };
  }
  if (p.includes("explorer")) {
    return {
      cls: "t-explorer",
      svg: '<svg viewBox="0 0 24 24" fill="none" stroke="#e5b93b" stroke-width="1.7" stroke-linejoin="round"><path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/></svg>',
    };
  }
  if (p.includes("spotify")) {
    return {
      cls: "t-spotify",
      svg: '<svg viewBox="0 0 24 24" fill="none" stroke="#3fb950" stroke-width="1.9" stroke-linecap="round"><circle cx="12" cy="12" r="9"/><path d="M7.5 9.8c3.2-.9 6.6-.6 9.2.7M8.3 12.8c2.6-.7 5.2-.4 7.4.6M9.2 15.7c1.9-.5 3.8-.3 5.4.4"/></svg>',
    };
  }
  const letter = escapeHtml((displayName || procName || "?").charAt(0).toUpperCase());
  return { cls: "", svg: `<span>${letter}</span>` };
}

// Every on/off switch says whether it's on to a screen reader, not only by its color: kept
// here for all of them (add-ons' too), whichever script turns one on or draws it.
function switchSays(el) {
  const on = String(el.classList.contains("on"));
  if (el.getAttribute("role") !== "switch") el.setAttribute("role", "switch");
  if (el.getAttribute("aria-checked") !== on) el.setAttribute("aria-checked", on);
}

function switchesWatch() {
  document.querySelectorAll("button.toggle").forEach(switchSays);
  new MutationObserver((changes) => {
    for (const c of changes) {
      if (c.type === "attributes") {
        if (c.target.matches("button.toggle")) switchSays(c.target);
        continue;
      }
      c.addedNodes.forEach((n) => {
        if (n.nodeType !== 1) return;
        if (n.matches("button.toggle")) switchSays(n);
        n.querySelectorAll("button.toggle").forEach(switchSays);
      });
    }
  }).observe(document.body, { subtree: true, childList: true, attributes: true, attributeFilter: ["class"] });
}
