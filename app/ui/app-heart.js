// GD Quiet page script: Heart rate tab.

// ---- Heart rate (Pulsoid) ----
let heartTimer = null;
let heartLevel = "";          // the level picked in "By level" ("" = the latest)
let heartDeleteArmed = false;
let heartDeleteTimer = null;
let heartLast = null;

function hrEl(tag, text, cls) {
  const e = document.createElement(tag);
  if (text !== undefined && text !== null) e.textContent = String(text);
  if (cls) e.className = cls;
  return e;
}
const hrNum = (v, d = 0) => (v === null || v === undefined ? "-" : Number(v).toFixed(d));

async function heartCall(fn) {
  try {
    if (!api()) return;
    const h = await fn(api());
    if (h) renderHeart(h);
    if (api().get_state) applyState(await api().get_state(wantPreview(), true));   // footer messages
  } catch (_) {}
}

async function heartLoop() {
  clearTimeout(heartTimer);
  if (!$("view-heart").classList.contains("on")) return;
  try {
    if (api() && api().get_heart && !pageHidden()) {
      renderHeart(await api().get_heart(heartLevel));
      if (heartLast && heartLast.accepted) heartHistoryTick();
    }
  } catch (_) {}
  heartTimer = setTimeout(heartLoop, pageHidden() ? 2000 : 1000);
}

function hrChart(points) {
  const box = $("hr-chart");
  if (!hrOnScreen("hr-chart") && box.firstChild) return;   // (scrolled away: drawn again when it's back)
  const [wide, high] = chSize(box);
  box.textContent = "";
  if (!points || points.length < 2) {
    box.appendChild(hrEl("div", "Your heart rate shows here once it's reading.", "hr-empty"));
    return;
  }
  const W = wide || 480, H = high || 150, L = 30, R = 6, T = 6, B = 18;
  const bpms = points.map((p) => p[1]);
  const lo = Math.max(30, Math.min(...bpms) - 8), hi = Math.max(...bpms) + 8;
  const X = (t) => L + (W - L - R) * (t + 600) / 600, Y = (v) => T + (H - T - B) * (1 - (v - lo) / Math.max(1, hi - lo));
  const NS = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(NS, "svg");
  svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
  const add = (tag, attrs, text) => {
    const n = document.createElementNS(NS, tag);
    for (const k in attrs) n.setAttribute(k, attrs[k]);
    if (text !== undefined) n.textContent = text;
    svg.appendChild(n);
    return n;
  };
  // In-level stretches, shaded (the legend names them).
  let runStart = null;
  points.forEach((p, i) => {
    const playing = p[2] === 1;
    if (playing && runStart === null) runStart = p[0];
    const last = i === points.length - 1;
    if (runStart !== null && (!playing || last)) {
      add("rect", { x: X(runStart), y: T, width: Math.max(1, X(playing ? p[0] : points[i - 1][0]) - X(runStart)), height: H - T - B,
        fill: "rgba(236,111,105,.10)" });
      runStart = null;
    }
  });
  [lo, (lo + hi) / 2, hi].forEach((v) => {
    add("line", { x1: L, x2: W - R, y1: Y(v), y2: Y(v), stroke: CH_GRID, "stroke-width": 1 });
    add("text", { x: L - 5, y: Y(v) + 3, "text-anchor": "end", fill: CH_TEXT, "font-size": 10 }, Math.round(v));
  });
  [["10 min ago", -600, "start"], ["5 min", -300, "middle"], ["now", 0, "end"]].forEach(([t, x, a]) =>
    add("text", { x: X(x), y: H - 4, "text-anchor": a, fill: CH_TEXT, "font-size": 10 }, t));
  // Gaps over 10 s (no readings) break the line instead of joining across them.
  let d = "";
  points.forEach((p, i) => {
    const gap = i === 0 || p[0] - points[i - 1][0] > 10;
    d += `${gap ? "M" : "L"}${X(p[0]).toFixed(1)} ${Y(p[1]).toFixed(1)} `;
  });
  add("path", { d, fill: "none", stroke: "#ec6f69", "stroke-width": 2, "stroke-linejoin": "round", "stroke-linecap": "round" });
  const dot = add("circle", { r: 4, fill: "#ec6f69", stroke: CH_BG, "stroke-width": 2, visibility: "hidden" });
  box.appendChild(svg);
  const tip = hrEl("div", "", "tip");
  box.appendChild(tip);
  svg.addEventListener("pointermove", (e) => {
    const r = svg.getBoundingClientRect(), px = (e.clientX - r.left) * W / r.width;
    let best = points[0];
    for (const p of points) if (Math.abs(X(p[0]) - px) < Math.abs(X(best[0]) - px)) best = p;
    dot.setAttribute("cx", X(best[0])); dot.setAttribute("cy", Y(best[1])); dot.setAttribute("visibility", "visible");
    const ago = Math.round(-best[0]);
    tip.textContent = `${best[1]} BPM · ${ago < 60 ? ago + " s" : Math.round(ago / 60) + " min"} ago${best[2] === 1 ? " · in a level" : ""}`;
    tip.style.display = "block";
    const w = r.width / uiZoom();   // (the page's own px: Settings > Text size zooms the screen ones)
    tip.style.left = Math.min(w - tip.offsetWidth - 4, X(best[0]) * w / W + 8) + "px";
    tip.style.top = "2px";
  });
  svg.addEventListener("pointerleave", () => { tip.style.display = "none"; dot.setAttribute("visibility", "hidden"); });
}

let heartScanning = false;

function hrButton(text, cls, onClick) {
  const b = hrEl("button", text, cls);
  b.type = "button";
  b.addEventListener("click", onClick);
  return b;
}

function hrConnect(h) {
  const box = $("hr-connect");
  const sig = JSON.stringify([h.source, h.device, h.widget, h.scan, heartScanning, h.connected, h.can_oauth, h.login]);
  if (box.dataset.sig === sig) return;
  box.dataset.sig = sig;
  box.textContent = "";
  // Where the heart rate comes from: Bluetooth (free), an OBS widget link (free), or Pulsoid (its BRO plan).
  const pick = hrEl("div", undefined, "hr-source");
  [["bluetooth", "Bluetooth (free)"], ["widget", "OBS widget link (free)"], ["pulsoid", "Pulsoid (BRO)"]].forEach(([id, label]) =>
    pick.appendChild(hrButton(label, "hr-src" + (h.source === id ? " on" : ""), () => heartCall((a) => a.heart_set_source(id)))));
  box.appendChild(pick);
  if (h.source === "pulsoid") return hrPulsoid(h, box);
  if (h.source === "widget") return hrWidget(h, box);
  const dev = h.device || {};
  if (dev.address) {
    box.appendChild(hrEl("span", `Using ${dev.name || "your heart-rate monitor"}.`, "sub-desc"));
    box.appendChild(hrButton("Use another monitor", "btn ghost sm", () => heartCall((a) => a.heart_forget_device())));
    return;
  }
  box.appendChild(hrEl("span", "Wear your heart-rate monitor and turn it on. Chest straps and watches that broadcast heart rate over Bluetooth work (on a watch, turn on its heart-rate broadcast). Many monitors only allow one connection: close other apps using it first.", "sub-desc"));
  const search = hrButton(heartScanning ? "Searching..." : "Search for monitors", "btn primary sm", async () => {
    heartScanning = true;
    hrConnect(heartLast || h);
    await heartCall((a) => a.heart_scan());
    heartScanning = false;
    if (heartLast) hrConnect(heartLast);
  });
  search.disabled = heartScanning;
  box.appendChild(search);
  const scan = h.scan;
  if (scan && !heartScanning) {
    if (scan.error) box.appendChild(hrEl("span", scan.error, "sub-desc"));
    else if (!scan.devices.length) box.appendChild(hrEl("span", "No heart-rate monitor found. Make sure it's on, worn, close to the PC, and not connected to another app or phone.", "sub-desc"));
    const list = hrEl("div", undefined, "hr-devices");
    scan.devices.forEach((d) => list.appendChild(hrButton(`${d.name}${d.rssi ? ` (${d.rssi} dBm)` : ""}`, "hr-device",
      () => heartCall((a) => a.heart_use_device(d.address, d.name)))));
    box.appendChild(list);
  }
}

function hrWidget(h, box) {
  const w = h.widget || {};
  if (w.set) {
    box.appendChild(hrEl("span", `Reading the heart rate your widget shows${w.host ? ` (${w.host})` : ""}, the same way OBS does. The link is kept encrypted on this PC.`, "sub-desc"));
    box.appendChild(hrButton("Use another link", "btn ghost sm", () => heartCall((a) => a.heart_forget_widget())));
    return;
  }
  box.appendChild(hrEl("span", "Paste the heart-rate widget link you add to OBS as a browser source (Pulsoid, HypeRate, Stromno and others; free plans work). GD Quiet opens it in the background and reads the number it shows. Your phone or watch app must be sending your heart rate.", "sub-desc"));
  const row = hrEl("div", undefined, "hr-token");
  const input = hrEl("input", undefined, "inp");
  input.type = "password";
  input.placeholder = "https://pulsoid.net/widget/view/...";
  input.setAttribute("aria-label", "Heart-rate widget link");
  row.appendChild(input);
  row.appendChild(hrButton("Use link", "btn sm", () => { const v = input.value; input.value = ""; heartCall((a) => a.heart_set_widget(v)); }));
  box.appendChild(row);
}

function hrPulsoid(h, box) {
  box.appendChild(hrEl("span", "Pulsoid only lets other apps connect directly on its BRO plan (it has a free trial). Without BRO, use your Pulsoid widget link or Bluetooth.", "sub-desc"));
  if (h.connected) {
    box.appendChild(hrEl("span", "Connected to Pulsoid. Your token is kept encrypted on this PC.", "sub-desc"));
    box.appendChild(hrButton("Disconnect", "btn ghost sm", () => heartCall((a) => a.heart_disconnect())));
    return;
  }
  if (h.login && h.login.status === "waiting") {
    box.appendChild(hrEl("span", "Approve GD Quiet on Pulsoid's page (it opened in your browser). If it asks for a code:", "sub-desc"));
    box.appendChild(hrEl("div", h.login.code || "", "hr-code"));
    return;
  }
  if (h.login && h.login.message) box.appendChild(hrEl("span", h.login.message, "sub-desc"));
  if (h.can_oauth) {
    box.appendChild(hrButton("Connect with Pulsoid", "btn primary sm", () => heartCall((a) => a.heart_connect())));
    box.appendChild(hrEl("span", "Or paste a Pulsoid token (pulsoid.net, Keys):", "sub-desc"));
  } else {
    box.appendChild(hrEl("span", "Paste a Pulsoid token: on pulsoid.net open Keys, create one that can read heart rate, and paste it here.", "sub-desc"));
  }
  const row = hrEl("div", undefined, "hr-token");
  const input = hrEl("input", undefined, "inp");
  input.type = "password";
  input.placeholder = "Pulsoid token";
  input.setAttribute("aria-label", "Pulsoid token");
  row.appendChild(input);
  row.appendChild(hrButton("Connect", "btn sm", () => { const v = input.value; input.value = ""; heartCall((a) => a.heart_set_token(v)); }));
  box.appendChild(row);
  box.appendChild(hrButton("Open Pulsoid's Keys page", "lvl-apps-btn", () => api() && api().open_url && api().open_url(h.keys_page)));
}

function hrLevels(h) {
  const box = $("hr-levels");
  const levels = h.levels || [];
  const chosen = h.level ? h.level.key : "";
  const sig = JSON.stringify([levels, chosen]);
  if (box.dataset.sig !== sig) {
    box.dataset.sig = sig;
    box.textContent = "";
    if (!levels.length) {
      box.appendChild(hrEl("div", "Play a level with your heart rate connected: each attempt's heart rate shows here.", "hr-empty"));
    } else {
      const head = hrEl("div", undefined, "hr-level head");
      ["Level", "Average", "Peak", "At deaths"].forEach((t, i) => head.appendChild(hrEl("span", t, i ? "v" : "n")));
      box.appendChild(head);
      levels.forEach((l) => {
        const row = hrEl("button", undefined, "hr-level" + (l.key === chosen ? " on" : ""));
        row.type = "button";
        row.appendChild(hrEl("span", `${l.name} (${l.attempts} ${l.attempts === 1 ? "attempt" : "attempts"})`, "n"));
        row.appendChild(hrEl("span", hrNum(l.avg_bpm), "v"));
        row.appendChild(hrEl("span", hrNum(l.max_bpm), "v"));
        row.appendChild(hrEl("span", hrNum(l.death_bpm), "v"));
        row.addEventListener("click", () => { heartLevel = l.key; heartLoop(); });
        box.appendChild(row);
      });
    }
  }
  const detail = h.level;
  $("hr-detail").hidden = !detail;
  if (!detail) return;
  const info = levels.find((l) => l.key === detail.key);
  addonText("hr-detail-head", info ? info.name : "");
  hrDetailBars(detail.by_pct || []);          // (new with every reading while you play)
  hrDetailAttempts(detail.attempts || []);    // (new when an attempt ends)
}

function hrDetailBars(by) {
  const bars = $("hr-bars");
  const sig = JSON.stringify(by);
  if (bars.dataset.sig === sig) return;
  bars.dataset.sig = sig;
  bars.textContent = "";
  const vals = by.map((b) => b.avg);
  const lo = vals.length ? Math.min(...vals) - 5 : 0, hi = vals.length ? Math.max(...vals) : 1;
  for (let i = 0; i < 20; i++) {
    const b = by.find((x) => Math.round(x.from / 5) === i);
    const bar = hrEl("div", undefined, "b" + (b ? "" : " none"));
    if (b) {
      bar.style.height = `${8 + 82 * (b.avg - lo) / Math.max(1, hi - lo)}px`;
      bar.title = `${b.from}-${b.to}%: ${b.avg} BPM average, ${b.max} peak (${b.readings} readings)`;
    }
    bars.appendChild(bar);
  }
  if (!by.length) bars.appendChild(hrEl("div", "", ""));
  const axis = $("hr-axis") || hrEl("div", undefined, "hr-axis");
  axis.id = "hr-axis";
  axis.textContent = "";
  ["0%", "25%", "50%", "75%", "100%"].forEach((t) => axis.appendChild(hrEl("span", t)));
  bars.after(axis);
}

function hrDetailAttempts(attempts) {
  const list = $("hr-attempts");
  const sig = JSON.stringify([attempts, i18nLocale()]);
  if (list.dataset.sig === sig) return;
  list.dataset.sig = sig;
  list.textContent = "";
  attempts.forEach((a) => {
    const row = hrEl("div", undefined, "hr-attempt");
    row.appendChild(hrEl("span", new Date(a.ended * 1000).toLocaleString(i18nLocale(), { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" })));
    const what = hrEl("span");
    what.appendChild(hrEl("b", a.completed ? "Completed" : `Died at ${hrNum(a.peak_pct, a.peak_pct % 1 ? 1 : 0)}%`));
    if (a.start_pct !== null && a.start_pct > 3) what.appendChild(document.createTextNode(` (from ${hrNum(a.start_pct)}%)`));
    row.appendChild(what);
    row.appendChild(hrEl("span", `avg ${hrNum(a.avg_bpm)}`));
    row.appendChild(hrEl("span", `peak ${hrNum(a.max_bpm)}`));
    list.appendChild(row);
  });
  if (!attempts.length) list.appendChild(hrEl("div", "No attempts with heart rate yet.", "hr-empty"));
}

function renderHeart(h) {
  heartLast = h;
  $("hr-terms").hidden = !!h.accepted;
  $("hr-body").hidden = !h.accepted;
  if (!h.accepted) return;
  $("hr-enabled").classList.toggle("on", !!h.enabled);
  const live = h.bpm !== null && h.bpm !== undefined;
  $("hr-bpm").textContent = live ? String(h.bpm) : "--";
  const heart = $("hr-heart");
  heart.classList.toggle("live", live && h.enabled);
  if (live) heart.style.setProperty("--beat", `${(60 / Math.max(30, h.bpm)).toFixed(2)}s`);
  // Each source in its own words (a widget link said "Live over Bluetooth").
  const src = h.source === "pulsoid" ? "pulsoid" : h.source === "widget" ? "widget" : "bluetooth";
  const ready = src === "bluetooth" ? !!(h.device && h.device.address) : src === "widget" ? !!(h.widget && h.widget.set) : h.connected;
  const words = { off: ready ? "Switched off" : ({ bluetooth: "Pick your monitor", widget: "Paste your widget link", pulsoid: "Not connected" })[src],
                  connecting: src === "pulsoid" ? "Connecting to Pulsoid..." : (h.message || (src === "widget" ? "Opening your widget link..." : "Connecting to your monitor...")),
                  live: ({ bluetooth: "Live over Bluetooth", widget: "Live from your widget link", pulsoid: "Live from Pulsoid" })[src],
                  lost: h.message || (src === "widget" ? "Your widget isn't showing a heart rate" : "Monitor disconnected"),
                  no_data: h.message || "No heart rate right now", error: h.message || "Can't reach Pulsoid", auth: h.message || "Connect again" };
  const st = $("hr-status");
  st.textContent = h.enabled || h.status !== "off" ? words[h.status] || "" : words.off;
  st.classList.toggle("bad", ["error", "auth", "no_data", "lost"].includes(h.status));
  hrConnect(h);
  hr3dHero(h, live);
  hrChart(h.recent || []);
  const s = h.session || {};
  const tiles = $("hr-session");
  const now = [["Average", s.avg], ["Peak", s.max], ["In levels", s.playing_avg], ["In menus", s.menus_avg]].map(([k, v]) => [k, hrNum(v)]);
  if (tiles.dataset.sig !== JSON.stringify(now)) {
    tiles.dataset.sig = JSON.stringify(now);
    tiles.textContent = "";
    now.forEach(([k, v]) => {
      const t = hrEl("div", undefined, "hr-tile");
      t.appendChild(hrEl("div", k, "k"));
      const val = hrEl("div", v, "v");
      if (v !== "-") val.appendChild(hrEl("small", "BPM"));
      t.appendChild(val);
      tiles.appendChild(t);
    });
  }
  hrLevels(h);
  const online = h.online || {};
  $("hr-open-online").hidden = !online.url;
  $("hr-delete-online").hidden = !online.url;
  $("hr-save-online").textContent = online.url ? "Update online copy" : "Save online";
  $("hr-online").textContent = online.url ? `Online copy: ${online.url}` : "";
}

function heartBind() {
  hr3dBind();
  $("hr-agree").addEventListener("change", (e) => { $("hr-accept").disabled = !e.target.checked; });
  $("hr-accept").addEventListener("click", () => heartCall((a) => a.heart_accept(true)));
  $("hr-enabled").addEventListener("click", () => heartCall((a) => a.heart_set_enabled(!(heartLast && heartLast.enabled))));
  $("hr-save-online").addEventListener("click", () => heartCall((a) => a.heart_save_online()));
  $("hr-open-online").addEventListener("click", () => heartLast && heartLast.online && heartLast.online.url && api().open_url && api().open_url(heartLast.online.url));
  $("hr-delete-online").addEventListener("click", () => heartCall((a) => a.heart_delete_online()));
  $("hr-delete-local").addEventListener("click", () => {
    const b = $("hr-delete-local");
    clearTimeout(heartDeleteTimer);   // an earlier arm's timer disarmed this one early
    if (!heartDeleteArmed) {
      heartDeleteArmed = true;
      b.textContent = "Click again to delete everything";
      heartDeleteTimer = setTimeout(() => { heartDeleteArmed = false; b.textContent = "Delete all heart-rate data on this PC"; }, 4000);
      return;
    }
    heartDeleteArmed = false;
    b.textContent = "Delete all heart-rate data on this PC";
    heartCall((a) => a.heart_delete_local());
  });
  $("hr-withdraw").addEventListener("click", () => heartCall((a) => a.heart_accept(false)));
  heartHistoryBind();
}

// ---- Heart rate: History and the picked level's charts (charts in app-charts.js) ----
let heartSpan = "24h";
let heartHistAt = 0;          // when the history was last asked for
let heartHistAsked = "";      // and for what (level + range), to ask again on a change
const hrTables = new Set();   // charts switched to their table
const HR_SPAN_S = { "1h": 3600, "24h": 86400, "7d": 7 * 86400, "30d": 30 * 86400 };

function hrMinutes(m) {
  if (m === null || m === undefined) return "-";
  if (m < 60) return `${Math.round(m)} min`;
  const h = Math.floor(m / 60), r = Math.round(m % 60);
  return r ? `${h} h ${r} min` : `${h} h`;
}

function hrTiles(id, tiles) {
  const box = $(id);
  box.textContent = "";
  tiles.forEach(([k, v, unit, sub]) => {
    const t = hrEl("div", undefined, "hr-tile");
    t.appendChild(hrEl("div", k, "k"));
    const val = hrEl("div", v === null || v === undefined ? "-" : String(v), "v");
    if (unit && v !== null && v !== undefined && v !== "-") val.appendChild(hrEl("small", unit));
    t.appendChild(val);
    if (sub) t.appendChild(hrEl("div", sub, "s"));
    box.appendChild(t);
  });
}

// Draws a chart card, or its table when "Table" is on. Skips it when nothing changed.
function hrCard(id, data, draw, table) {
  const box = $(id);
  const sig = JSON.stringify([data, hrTables.has(id), chSize(box)[0]]);
  if (box.dataset.sig === sig) return;
  box.dataset.sig = sig;
  if (hrTables.has(id)) table(box);
  else draw(box);
}

function hrDayLabel(day) {   // "2026-12-06" -> "Dec 6"
  const [y, m, d] = day.split("-").map(Number);
  return new Date(y, m - 1, d).toLocaleDateString(i18nLocale(), { month: "short", day: "numeric" });
}

function hrLast30Days(daily) {
  const by = new Map(daily.map((d) => [d.day, d]));
  const out = [];
  const now = new Date();
  for (let i = 29; i >= 0; i--) {
    const t = new Date(now.getFullYear(), now.getMonth(), now.getDate() - i);
    const key = `${t.getFullYear()}-${String(t.getMonth() + 1).padStart(2, "0")}-${String(t.getDate()).padStart(2, "0")}`;
    out.push(by.get(key) || { day: key, avg: null, max: null, level_minutes: 0, menu_minutes: 0, attempts: 0 });
  }
  return out;
}

function renderHeartHistory(hh) {
  if (!hh || !hh.accepted) return;
  document.querySelectorAll("#view-heart .hr-cbox").forEach(chSize);   // (all at once, before anything changes)
  document.querySelectorAll("#hr-spans button").forEach((b) => b.classList.toggle("on", b.dataset.span === hh.span));
  const o = hh.overview || {};
  const top = o.top || null;
  hrTiles("hrh-tiles", [
    ["Time tracked", hrMinutes(o.minutes), "", `${hrMinutes(o.level_minutes)} in levels`],
    ["Attempts", o.attempts ?? "-", "", `in ${o.levels ?? 0} ${o.levels === 1 ? "level" : "levels"}`],
    ["Levels beaten", o.levels_beaten ?? "-", "", `${o.completions ?? 0} ${o.completions === 1 ? "completion" : "completions"}`],
    ["Highest BPM", top ? top.bpm : null, "BPM", top ? (top.level || "in menus") : ""],
    ["Average in levels", o.playing_avg !== null && o.playing_avg !== undefined ? hrNum(o.playing_avg) : null, "BPM", ""],
    ["Average in menus", o.menus_avg !== null && o.menus_avg !== undefined ? hrNum(o.menus_avg) : null, "BPM", ""],
  ]);

  // Heart rate over time: the line is red in levels and blue in menus.
  const span = HR_SPAN_S[hh.span] || 86400;
  const tl = hh.timeline || [];
  const fmtAgo = (x) => new Date(Date.now() + x * 1000).toLocaleString(i18nLocale(),
    span > 86400 ? { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" } : { hour: "2-digit", minute: "2-digit" });
  chLegend($("hrh-timeline-legend"), [[CH_LEVEL, "In a level"], [CH_MENU, "Menus"]]);
  hrCard("hrh-timeline", tl, (box) => {
    const lvl = tl.map((p) => [p[0], p[1]]);
    const menu = tl.map((p) => [p[0], p[2]]);
    const ticks = { "1h": [[-3600, "1 hour ago", "start"], [-1800, "30 min"], [0, "now", "end"]],
      "24h": [[-86400, "24 hours ago", "start"], [-43200, "12 hours"], [0, "now", "end"]],
      "7d": [[-7 * 86400, "7 days ago", "start"], [-3.5 * 86400, "3.5 days"], [0, "now", "end"]],
      "30d": [[-30 * 86400, "30 days ago", "start"], [-15 * 86400, "15 days"], [0, "now", "end"]] }[hh.span];
    chLine(box, { label: "Heart rate over time", empty: "No heart rate in this time range yet.", xmin: -span, xmax: 0,
      xTicks: ticks, gap: Math.max(30, span / 360 * 3), valueFmt: (v) => `${hrNum(v)} BPM`, xLabel: fmtAgo,
      series: [{ name: "In a level", color: CH_LEVEL, points: lvl }, { name: "Menus", color: CH_MENU, points: menu }],
      extra: (x) => { const p = tl.find((q) => q[0] === x); return p ? [`Peak: ${p[3]} BPM`] : []; } });
  }, (box) => chTable(box, ["Time", "In a level (BPM)", "Menus (BPM)", "Peak BPM"],
    tl.map((p) => [fmtAgo(p[0]), p[1] === null ? "-" : hrNum(p[1]), p[2] === null ? "-" : hrNum(p[2]), p[3]]), "No heart rate in this time range yet."));

  const days = hrLast30Days(hh.daily || []);
  const dayTicks = [[0, hrDayLabel(days[0].day), "start"], [15, hrDayLabel(days[15].day)], [29, hrDayLabel(days[29].day), "end"]];
  chLegend($("hrh-daily-legend"), [[CH_LEVEL, "Average (line)"], [CH_LEVEL, "Peak (open dots)", true]]);
  hrCard("hrh-daily", days, (box) => chLine(box, { label: "Average and peak BPM each day", empty: "No days with levels played yet.",
    xmin: -0.5, xmax: 29.5, xTicks: dayTicks.map(([x, l, a]) => [x, l, a]), valueFmt: (v) => `${hrNum(v)} BPM`,
    xLabel: (i) => hrDayLabel(days[i].day),
    series: [{ name: "Average", color: CH_LEVEL, points: days.map((d, i) => [i, d.avg]) },
      { name: "Peak", color: CH_LEVEL, points: days.map((d, i) => [i, d.max]), dots: true, hollow: true, line: false }],
    extra: (i) => [`${days[i].attempts} ${days[i].attempts === 1 ? "attempt" : "attempts"}`] }),
  (box) => chTable(box, ["Day", "Average BPM", "Peak BPM", "Attempts"],
    days.filter((d) => d.avg !== null).map((d) => [hrDayLabel(d.day), hrNum(d.avg), d.max, d.attempts]), "No days with levels played yet."));

  chLegend($("hrh-minutes-legend"), [[CH_LEVEL, "In a level"], [CH_MENU, "Menus"]]);
  hrCard("hrh-minutes", days, (box) => chBars(box, { label: "Minutes played each day", empty: "Nothing recorded in the last 30 days.",
    yFmt: (v) => `${v}`, xTicks: dayTicks.map(([x, l, a]) => [x + 0.5, l, a]),
    series: [{ color: CH_LEVEL }, { color: CH_MENU }],
    rows: days.map((d) => ({ values: [d.level_minutes, d.menu_minutes], tip: [hrDayLabel(d.day),
      [CH_LEVEL, `In a level: ${hrMinutes(d.level_minutes)}`], [CH_MENU, `Menus: ${hrMinutes(d.menu_minutes)}`]] })) }),
  (box) => chTable(box, ["Day", "In a level", "Menus"],
    days.filter((d) => d.level_minutes || d.menu_minutes).map((d) => [hrDayLabel(d.day), hrMinutes(d.level_minutes), hrMinutes(d.menu_minutes)]),
    "Nothing recorded in the last 30 days."));

  const hist = hh.histogram || [];
  chLegend($("hrh-hist-legend"), [[CH_LEVEL, "In a level"], [CH_MENU, "Menus"]]);
  hrCard("hrh-hist", hist, (box) => {
    const every = Math.max(1, Math.ceil(hist.length / 6));
    chBars(box, { label: "Minutes at each heart rate", empty: "No heart rate recorded yet.", yFmt: (v) => `${v}`,
      xTicks: hist.map((b, i) => [i + 0.5, String(b.from)]).filter((_t, i) => i % every === 0),
      series: [{ color: CH_LEVEL }, { color: CH_MENU }],
      rows: hist.map((b) => ({ values: [b.level_minutes, b.menu_minutes], tip: [`${b.from}-${b.to - 1} BPM`,
        [CH_LEVEL, `In a level: ${hrMinutes(b.level_minutes)}`], [CH_MENU, `Menus: ${hrMinutes(b.menu_minutes)}`]] })) });
  }, (box) => chTable(box, ["BPM", "In a level", "Menus"],
    hist.map((b) => [`${b.from}-${b.to - 1}`, hrMinutes(b.level_minutes), hrMinutes(b.menu_minutes)]), "No heart rate recorded yet."));

  const levels = hh.levels || [];
  const chosen = hh.level ? hh.level.key : "";
  chLegend($("hrh-compare-legend"), [[CH_LEVEL, "Average"], [CH_INK, "Peak (tick)"]]);
  hrCard("hrh-compare", [levels, chosen], (box) => chHBars(box, { empty: "Play a level with your heart rate on to compare levels.",
    color: CH_LEVEL, markColor: CH_INK,
    rows: levels.filter((l) => l.avg_bpm !== null).map((l) => ({ label: l.name, value: l.avg_bpm, mark: l.max_bpm,
      valueText: hrNum(l.avg_bpm), on: l.key === chosen,
      tip: [l.name, `Average ${hrNum(l.avg_bpm)} BPM, peak ${hrNum(l.max_bpm)}`, `At deaths ${hrNum(l.death_bpm)} BPM`, `${l.attempts} attempts`],
      onClick: () => { heartLevel = l.key; heartHistAt = 0; heartLoop(); } })) }),
  (box) => chTable(box, ["Level", "Attempts", "Average BPM", "Peak BPM", "At deaths"],
    levels.map((l) => [l.name, l.attempts, hrNum(l.avg_bpm), hrNum(l.max_bpm), hrNum(l.death_bpm)]), "No levels yet."));

  renderHeartLevel(hh, levels);
}

function renderHeartLevel(hh, levels) {
  const lv = hh.level;
  $("hrl-section").hidden = !lv;
  if (!lv) return;
  hrRunFollow(lv);
  const info = (heartLast && (heartLast.levels || []).find((l) => l.key === lv.key)) || levels.find((l) => l.key === lv.key);
  $("hrl-title").textContent = info ? info.name : "Level";
  const t = lv.totals || {};
  hrTiles("hrl-tiles", [
    ["Attempts", t.attempts ?? "-", "", `${hrMinutes(t.minutes)} played`],
    ["Completions", t.completions ?? "-", "", ""],
    ["Best from 0", t.best_pct !== null && t.best_pct !== undefined ? hrNum(t.best_pct, t.best_pct % 1 ? 1 : 0) : null, "%", ""],
    ["Average BPM", t.avg_bpm !== null && t.avg_bpm !== undefined ? hrNum(t.avg_bpm) : null, "BPM", "in attempts"],
    ["Peak BPM", t.max_bpm, "BPM", ""],
    ["At deaths", t.death_bpm !== null && t.death_bpm !== undefined ? hrNum(t.death_bpm) : null, "BPM",
      t.complete_bpm !== null && t.complete_bpm !== undefined ? `${hrNum(t.complete_bpm)} when you beat it` : ""],
  ]);
  const att = lv.attempts || [];
  const when = (a) => new Date(a.ended * 1000).toLocaleString(i18nLocale(), { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
  const result = (a) => (a.completed ? "Completed" : `Died at ${hrNum(a.peak_pct, a.peak_pct % 1 ? 1 : 0)}%`)
    + (a.start_pct !== null && a.start_pct > 3 ? ` (from ${hrNum(a.start_pct)}%)` : "");
  const n = att.length;
  const ticksN = n > 1 ? [[0, "1", "start"], [n - 1, String(n), "end"]] : [[0, "1"]];

  chLegend($("hrl-trend-legend"), [[CH_LEVEL, "Average (line)"], [CH_LEVEL, "Peak (open dots)", true]]);
  hrCard("hrl-trend", att, (box) => chLine(box, { label: "Average and peak BPM in each attempt", empty: "No attempts with heart rate yet.",
    xmin: n > 1 ? 0 : -1, xmax: n > 1 ? n - 1 : 1, xTicks: ticksN, valueFmt: (v) => `${hrNum(v)} BPM`,
    xLabel: (i) => `Attempt ${i + 1} · ${when(att[i])}`,
    series: [{ name: "Average", color: CH_LEVEL, points: att.map((a, i) => [i, a.avg_bpm]) },
      { name: "Peak", color: CH_LEVEL, points: att.map((a, i) => [i, a.max_bpm]), dots: true, hollow: true, line: false }],
    extra: (i) => [result(att[i])] }),
  (box) => chTable(box, ["#", "When", "Result", "Average BPM", "Peak BPM", "At the end"],
    att.map((a, i) => [i + 1, when(a), result(a), hrNum(a.avg_bpm), a.max_bpm, a.end_bpm]).reverse(), "No attempts with heart rate yet."));

  chLegend($("hrl-reach-legend"), [[CH_LEVEL, "Died"], [CH_GOOD, "✓ Completed"]]);
  hrCard("hrl-reach", att, (box) => chBars(box, { label: "How far each attempt got", empty: "No attempts yet.", ymax: 100,
    yFmt: (v) => `${v}%`, xTicks: n > 1 ? [[0.5, "1", "start"], [n - 0.5, String(n), "end"]] : [],
    series: [{ color: CH_LEVEL }],
    rows: att.map((a, i) => ({ values: [a.completed ? 100 : (a.peak_pct || 0)], colors: [a.completed ? CH_GOOD : CH_LEVEL],
      tip: [`Attempt ${i + 1} · ${when(a)}`, a.completed ? "✓ Completed" : result(a), `Average ${hrNum(a.avg_bpm)} BPM, peak ${hrNum(a.max_bpm)}`] })) }),
  (box) => chTable(box, ["#", "When", "Result"], att.map((a, i) => [i + 1, when(a), a.completed ? "✓ Completed" : result(a)]).reverse(), "No attempts yet."));

  const deaths = att.map((a, i) => ({ a, i })).filter(({ a }) => !a.completed && a.end_bpm !== null && a.peak_pct !== null);
  hrCard("hrl-deaths", deaths.map(({ a }) => [a.peak_pct, a.end_bpm]), (box) => chScatter(box, {
    label: "BPM at each death by where you died", empty: "No deaths with heart rate yet.", xmin: 0, xmax: 100,
    xTicks: [[0, "0%", "start"], [25, "25%"], [50, "50%"], [75, "75%"], [100, "100%", "end"]],
    points: deaths.map(({ a, i }) => ({ x: a.peak_pct, y: a.end_bpm, color: CH_LEVEL,
      tip: [`Attempt ${i + 1} · ${when(a)}`, `Died at ${hrNum(a.peak_pct, a.peak_pct % 1 ? 1 : 0)}%`, `${a.end_bpm} BPM`] })) }),
  (box) => chTable(box, ["#", "Died at", "BPM"], deaths.map(({ a, i }) => [i + 1, `${hrNum(a.peak_pct, a.peak_pct % 1 ? 1 : 0)}%`, a.end_bpm]).reverse(),
    "No deaths with heart rate yet."));
}

async function heartHistoryTick() {
  const asked = `${heartLevel}|${heartSpan}`;
  if (asked === heartHistAsked && Date.now() - heartHistAt < 15000) return;
  heartHistAt = Date.now();
  heartHistAsked = asked;
  try {
    if (api() && api().get_heart_history) renderHeartHistory(await api().get_heart_history(heartLevel, heartSpan));
  } catch (_) {}
}

function heartHistoryBind() {
  document.querySelectorAll("#hr-spans button").forEach((b) => b.addEventListener("click", () => {
    heartSpan = b.dataset.span;
    heartHistAt = 0;
    heartHistoryTick();
  }));
  document.querySelectorAll(".ch-tbl").forEach((b) => b.addEventListener("click", () => {
    const id = b.dataset.chart;
    if (hrTables.has(id)) hrTables.delete(id); else hrTables.add(id);
    b.setAttribute("aria-pressed", String(hrTables.has(id)));
    b.textContent = hrTables.has(id) ? "Chart" : "Table";
    heartHistAt = 0;
    heartHistAsked = "";
    heartHistoryTick();
  }));
  window.addEventListener("resize", () => { heartHistAsked = ""; });
  hrRunBind();
}

// ---- One run: picked by best % or attempt number, its heart rate through the run ----

let hrRun = { level: "", by: "pct", id: null, data: null, total: -1, asked: null, pin: null };
const CH_PIN = CH_MENU;   // the run kept on the graph to compare with

const hrPct = (v) => (v === null || v === undefined ? "-" : `${hrNum(v, v % 1 ? 1 : 0)}%`);
const hrClock = (sec) => `${Math.floor(sec / 60)}:${String(Math.floor(sec % 60)).padStart(2, "0")}`;

// The level shown below History changed, or got new runs: show its run (the furthest one at first).
function hrRunFollow(lv) {
  const total = (lv.totals || {}).attempts;
  if (hrRun.level !== lv.key) {
    hrRun = { level: lv.key, by: hrRun.by, id: null, data: null, total, asked: null, pin: null };
    hrRunLoad();
  } else if (total !== hrRun.total) {
    hrRun.total = total;   // the same run stays up; its place in the list may move
    hrRunLoad();
  } else {
    hrRunRender();          // (a resize redraws the chart)
  }
}

async function hrRunLoad(opts = {}) {
  if (!hrRun.level || !api() || !api().get_heart_run) return;
  const { level, by } = hrRun;
  hrRun.asked = opts.value === undefined ? null : opts.value;
  try {
    const res = await api().get_heart_run(level, by, hrRun.id, opts.value === undefined ? null : opts.value, opts.step || 0);
    if (level !== hrRun.level || by !== hrRun.by) return;   // changed while asking
    hrRun.data = res && res.ok ? res.run : null;
    hrRun.id = hrRun.data ? hrRun.data.id : null;
  } catch (_) {
    return;
  }
  hrRunRender();
}

function hrRunRender() {
  const r = hrRun.data;
  const byPct = hrRun.by === "pct";
  document.querySelectorAll("#hrr-by button").forEach((b) => b.classList.toggle("on", b.dataset.by === hrRun.by));
  const inp = $("hrr-value");
  inp.max = byPct ? "100" : "";
  inp.placeholder = byPct ? "67" : "1234";
  inp.setAttribute("aria-label", byPct ? "Best %" : "Attempt number");
  $("hrr-prev").setAttribute("aria-label", byPct ? "Further run" : "Earlier attempt");
  $("hrr-next").setAttribute("aria-label", byPct ? "Not as far" : "Later attempt");
  $("hrr-prev").title = $("hrr-prev").getAttribute("aria-label");
  $("hrr-next").title = $("hrr-next").getAttribute("aria-label");
  const note = $("hrr-note");
  if (!r) {
    $("hrr-pos").textContent = "";
    $("hrr-prev").disabled = $("hrr-next").disabled = $("hrr-go").disabled = $("hrr-pin").disabled = true;
    $("hrr-cmp").hidden = $("hrr-legend").hidden = true;
    note.hidden = true;
    $("hrr-tiles").textContent = "";
    $("hrr-table").textContent = "";
    $("hrr-chart").dataset.sig = "";
    chEmpty($("hrr-chart"), "No runs with heart rate on this level yet.");
    return;
  }
  $("hrr-go").disabled = $("hrr-pin").disabled = false;
  $("hrr-pos").textContent = `${r.position} of ${r.count}`;
  $("hrr-prev").disabled = r.position <= 1;
  $("hrr-next").disabled = r.position >= r.count;

  // What the picker found, and how attempt numbers work for older runs.
  let text = "";
  const n = r.numbered || {};
  if (!byPct && !n.count) {
    text = "Runs saved before this update don't have attempt numbers. Use the arrows, or pick by Best %.";
  } else if (!byPct) {
    text = `Attempts ${n.min} to ${n.max} have heart rate${n.count < r.count ? " (older runs have no number)" : ""}.`;
    if (hrRun.asked !== null && r.attempt !== null && r.attempt !== hrRun.asked) {
      text = `Attempt ${hrRun.asked} has no heart rate. This is the closest one, attempt ${r.attempt}. ` + text;
    }
  } else if (hrRun.asked !== null && Math.abs((r.peak_pct || 0) - hrRun.asked) >= 0.5) {
    text = `No run got to ${hrPct(hrRun.asked)}. This is the closest one.`;
  }
  note.textContent = text;
  note.hidden = !text;

  const when = new Date(r.started * 1000).toLocaleString(i18nLocale(), { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
  const fromStart = r.start_pct === null || r.start_pct <= 3;
  let peakAt = null, peakBpm = -1;
  r.points.forEach((p) => { if (p[1] > peakBpm) { peakBpm = p[1]; peakAt = p[2]; } });
  hrTiles("hrr-tiles", [
    ["Attempt", r.attempt, "", r.attempt === null ? `Earlier run · ${when}` : when],
    ["Reached", r.peak_pct === null ? null : hrNum(r.peak_pct, r.peak_pct % 1 ? 1 : 0), "%",
      (r.completed ? "✓ Completed" : "Died") + (fromStart ? "" : ` · from ${hrPct(r.start_pct)}`)],
    ["Length", hrClock(r.seconds), "", `${r.points.length} readings`],
    ["Average", r.avg_bpm === null ? null : hrNum(r.avg_bpm), "BPM", r.min_bpm !== null ? `lowest ${r.min_bpm}` : ""],
    ["Peak", r.max_bpm, "BPM", peakAt !== null ? `at ${hrPct(peakAt)}` : ""],
    ["At the end", r.end_bpm, "BPM", r.completed ? "when you beat it" : "when you died"],
  ]);

  // The run kept to compare with (Compare), and how the two differ.
  const pin = hrRun.pin && hrRun.pin.id !== r.id ? hrRun.pin : null;
  $("hrr-pin").classList.toggle("on", Boolean(hrRun.pin) && hrRun.pin.id === r.id);
  $("hrr-pin").textContent = hrRun.pin && hrRun.pin.id === r.id ? "Kept" : "Compare";
  const cmp = $("hrr-cmp");
  cmp.hidden = !hrRun.pin;
  if (hrRun.pin) {
    const p = hrRun.pin;
    const txt = $("hrr-cmp-txt");
    txt.textContent = "";
    const head = document.createElement("b");
    head.textContent = hrRunName(p);
    txt.appendChild(head);
    // Whole sentences, each in its own part (so each can be translated).
    const said = [pin ? "is kept on the graph (blue)." : "is kept. Pick another run to compare it with."];
    if (pin && r.avg_bpm !== null && p.avg_bpm !== null) {
      const d = Math.round(r.avg_bpm - p.avg_bpm);
      said.push(d === 0 ? "This run's average is the same." : d > 0 ? `This run's average is ${d} BPM higher.`
        : `This run's average is ${-d} BPM lower.`);
      if (r.max_bpm !== null && p.max_bpm !== null) said.push(`Peak ${r.max_bpm} vs ${p.max_bpm} BPM.`);
    }
    said.forEach((line) => {
      const part = document.createElement("span");
      part.textContent = line;
      txt.append(" ", part);
    });
  }

  // BPM through the run: by % when the % was read (for both runs when comparing), else by time.
  const byPctOf = (run) => {
    const w = run.points.filter((p) => p[2] !== null);
    const ps = w.map((p) => p[2]);
    return w.length >= 2 && Math.max(...ps) - Math.min(...ps) >= 0.5;
  };
  const usePct = byPctOf(r) && (!pin || byPctOf(pin));
  const seriesOf = (run) => (usePct ? run.points.filter((p) => p[2] !== null).map((p) => [p[2], p[1]]) : run.points.map((p) => [p[0], p[1]]));
  const pts = seriesOf(r);
  const pinPts = pin ? seriesOf(pin) : [];
  const secAt = new Map();
  r.points.forEach((p) => { const x = usePct ? p[2] : p[0]; if (x !== null && !secAt.has(x)) secAt.set(x, p[0]); });
  const xsAll = [...pts, ...pinPts].map((p) => p[0]);
  let lo = 0, hi = Math.max(1, ...xsAll);
  if (usePct) {
    lo = Math.floor(Math.min(...xsAll));
    hi = Math.max(lo + 1, Math.ceil(Math.max(...xsAll)));
  }
  const tick = (v) => (usePct ? `${Math.round(v)}%` : hrClock(v));
  const legend = $("hrr-legend");
  legend.hidden = !pin;
  if (pin) chLegend(legend, [[CH_LEVEL, hrRunName(r)], [CH_PIN, hrRunName(pin)]]);
  const series = [{ name: pin ? "This run" : "Heart rate", color: CH_LEVEL, points: pts }];
  if (pin) series.push({ name: "Kept run", color: CH_PIN, points: pinPts });
  hrCard("hrr-chart", [r.id, pin ? pin.id : null, pts, pinPts, usePct], (box) => chLine(box, {
    label: pin ? "Heart rate through two runs" : "Heart rate through this run", empty: "No readings in this run.",
    xmin: lo, xmax: hi, xTicks: [[lo, tick(lo), "start"], [(lo + hi) / 2, tick((lo + hi) / 2)], [hi, tick(hi), "end"]],
    valueFmt: (v) => `${v} BPM`,
    xLabel: (x) => (usePct ? (secAt.has(x) ? `${hrPct(x)} · ${hrClock(secAt.get(x))} in` : hrPct(x)) : `${hrClock(x)} in`),
    series,
  }), () => {});

  // The table: each 5% of the level this run went through (every reading without a %),
  // with the kept run's numbers beside them when comparing.
  const table = $("hrr-table");
  const sig = JSON.stringify([r.id, r.steps.length, r.points.length, pin ? pin.id : null]);
  if (table.dataset.sig !== sig) {
    table.dataset.sig = sig;
    if (r.steps.length && pin) {
      const other = new Map((pin.steps || []).map((x) => [x.from, x]));
      const froms = [...new Set([...r.steps.map((x) => x.from), ...other.keys()])].sort((a, b) => a - b);
      const mine = new Map(r.steps.map((x) => [x.from, x]));
      chTable(table, ["Part of the level", "This run: average", "This run: peak", "Kept run: average", "Kept run: peak"],
        froms.map((f) => {
          const a = mine.get(f), b = other.get(f), x = a || b;
          return [`${hrNum(x.from)}-${hrNum(x.to)}%`, a ? hrNum(a.avg) : null, a ? a.max : null, b ? hrNum(b.avg) : null, b ? b.max : null];
        }), "No readings in this run.");
    } else if (r.steps.length) {
      chTable(table, ["Part of the level", "Got there at", "Average BPM", "Peak BPM"],
        r.steps.map((s) => [`${hrNum(s.from)}-${hrNum(s.to)}%`, hrClock(s.at), hrNum(s.avg), s.max]), "No readings in this run.");
    } else {
      chTable(table, ["Time", "BPM"], r.points.map((p) => [hrClock(p[0]), p[1]]), "No readings in this run.");
    }
  }
}

// "Attempt 812 (67%)", "Earlier run (died at 45%)" or "Attempt 900 (completed)".
function hrRunName(run) {
  const how = run.completed ? "completed" : run.peak_pct === null ? "" : hrPct(run.peak_pct);
  if (run.attempt !== null && run.attempt !== undefined) return how ? `Attempt ${run.attempt} (${how})` : `Attempt ${run.attempt}`;
  return how ? `Earlier run (${how})` : "Earlier run";
}

function hrRunBind() {
  document.querySelectorAll("#hrr-by button").forEach((b) => b.addEventListener("click", () => {
    if (hrRun.by === b.dataset.by) return;
    hrRun.by = b.dataset.by;   // the same run stays up: only the order of the arrows changes
    $("hrr-value").value = "";
    hrRunLoad();
  }));
  const go = () => {
    const v = parseFloat($("hrr-value").value);
    if (!Number.isFinite(v) || v < 0) return;
    hrRunLoad({ value: hrRun.by === "pct" ? Math.min(100, v) : Math.round(v) });
  };
  $("hrr-go").addEventListener("click", go);
  $("hrr-value").addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); go(); } });
  $("hrr-pin").addEventListener("click", () => {
    if (!hrRun.data) return;
    hrRun.pin = hrRun.pin && hrRun.pin.id === hrRun.data.id ? null : hrRun.data;
    hrRunRender();
  });
  $("hrr-unpin").addEventListener("click", () => { hrRun.pin = null; hrRunRender(); });
  $("hrr-prev").addEventListener("click", () => hrRunLoad({ step: -1 }));
  $("hrr-next").addEventListener("click", () => hrRunLoad({ step: 1 }));
}

// ---- the top: a 3D heart made of light (a point cloud on a real heart-shaped surface), beating at
// your BPM. Drawn on a canvas, unlike the other tabs' CSS 3D: about 1,500 points, lit from one side,
// a shockwave ring on each beat and a heart monitor line under it. Drag to turn it. ----

const HR3D = { pts: null, ry: 0.6, rx: -0.18, vy: 0, drag: null, raf: 0, last: 0, bpm: null, live: false,
               beatAt: 0, rings: [], ecg: [], ecgAt: 0, scale: 1 };
const hrReduce = window.matchMedia ? window.matchMedia("(prefers-reduced-motion: reduce)") : { matches: false };

// The heart surface: (x² + 9/4·y² + z² − 1)³ − x²z³ − 9/80·y²z³ = 0 (z up). Inside it's < 0.
function hr3dF(x, y, z) {
  const a = x * x + 2.25 * y * y + z * z - 1;
  return a * a * a - x * x * z * z * z - 0.1125 * y * y * z * z * z;
}

function hr3dBuild() {
  // Directions spread evenly (a Fibonacci sphere); along each, where the surface is (first sign
  // change from the middle, then halved down to a fine point), and its normal (the slope of f).
  const N = 1500, out = [], golden = Math.PI * (3 - Math.sqrt(5)), e = 1e-3;
  for (let i = 0; i < N; i++) {
    const zz = 1 - (2 * (i + 0.5)) / N, rr = Math.sqrt(1 - zz * zz), th = golden * i;
    const dx = Math.cos(th) * rr, dy = Math.sin(th) * rr, dz = zz;
    let lo = 0, hi = 0;
    for (let r = 0.02; r <= 2; r += 0.02) {
      if (hr3dF(dx * r, dy * r, dz * r) > 0) { hi = r; lo = r - 0.02; break; }
    }
    if (!hi) continue;
    for (let k = 0; k < 22; k++) {
      const m = (lo + hi) / 2;
      if (hr3dF(dx * m, dy * m, dz * m) > 0) hi = m; else lo = m;
    }
    const x = dx * lo, y = dy * lo, z = dz * lo;
    let nx = hr3dF(x + e, y, z) - hr3dF(x - e, y, z), ny = hr3dF(x, y + e, z) - hr3dF(x, y - e, z), nz = hr3dF(x, y, z + e) - hr3dF(x, y, z - e);
    const nl = Math.hypot(nx, ny, nz) || 1;
    nx /= nl; ny /= nl; nz /= nl;
    // On screen: x across, the heart's z up, its y into the screen.
    out.push([x, z, y, nx, nz, ny, Math.random()]);
  }
  HR3D.pts = out;
}

// The heart monitor's line at a point in the beat (0 to 1): a small dip, the tall spike, a dip, then a soft hump.
function hr3dEcg(q) {
  if (!HR3D.live) return 0;
  if (q < 0.03) return -q / 0.03 * 0.25;
  if (q < 0.06) return 1;
  if (q < 0.09) return -0.45;
  if (q < 0.12) return 0.1;
  return q > 0.3 && q < 0.42 ? 0.18 * Math.sin((q - 0.3) / 0.12 * Math.PI) : 0;
}

// The beat's shape: a strong "lub" then a softer "dub".
function hr3dPulse(p) {
  const g = (c, w) => Math.exp(-(((p - c) / w) ** 2));
  return 0.10 * g(0.04, 0.045) + 0.055 * g(0.2, 0.05);
}

function hr3dDraw(now) {
  const cv = $("hr-3d");
  if (!cv) return;
  const dpr = Math.min(2, window.devicePixelRatio || 1);
  const [wide, high] = chSize(cv);   // (not asked on every frame: see chSize)
  const W = Math.round(wide * dpr), H = Math.round(high * dpr);
  if (!W || !H) return;
  if (cv.width !== W || cv.height !== H) { cv.width = W; cv.height = H; }
  if (!HR3D.pts) hr3dBuild();
  const ctx = cv.getContext("2d");
  ctx.clearRect(0, 0, W, H);
  const t = now / 1000;
  const period = HR3D.live ? 60 / Math.max(30, Math.min(220, HR3D.bpm)) : 4.2;
  if (!HR3D.beatAt) HR3D.beatAt = t;
  const gap = t - HR3D.beatAt;
  if (gap >= period) {
    // Beats missed while the tab wasn't showing (or the BPM just sped up) are skipped, never all
    // rung at once: one shockwave, and only for a beat that's just happened.
    HR3D.beatAt += Math.floor(gap / period) * period;
    if (HR3D.live && gap < period * 2 && !hrReduce.matches) HR3D.rings.push(t);
    if (HR3D.rings.length > 6) HR3D.rings.splice(0, HR3D.rings.length - 6);
  }
  const phase = (t - HR3D.beatAt) / period;
  const still = hrReduce.matches;
  const s = still ? 1 : HR3D.live ? 1 + hr3dPulse(phase) : 1 + 0.018 * Math.sin(phase * Math.PI * 2);
  const cx = W * 0.5, cy = H * 0.47, unit = Math.min(W, H) * 0.27;
  const cosY = Math.cos(HR3D.ry), sinY = Math.sin(HR3D.ry), cosX = Math.cos(HR3D.rx), sinX = Math.sin(HR3D.rx);
  const view = (x, y, z) => {   // turned (around up, then tilted), then in perspective
    const x1 = x * cosY + z * sinY, z1 = -x * sinY + z * cosY;
    const y2 = y * cosX - z1 * sinX, z2 = y * sinX + z1 * cosX;
    const f = 4.2 / (4.2 + z2);
    return [cx + x1 * unit * f, cy - y2 * unit * f, z2, f];
  };
  // The light theme draws a white model: porcelain points, shaded grey, on a light card.
  const paper = document.documentElement.dataset.theme === "light";
  // A glow behind it, brighter on the beat.
  const hue = HR3D.live ? 352 : 222, sat = HR3D.live ? 85 : 10;
  const glow = ctx.createRadialGradient(cx, cy, 0, cx, cy, unit * 2.1);
  glow.addColorStop(0, `hsla(${hue},${sat}%,${paper ? 60 : 50}%,${HR3D.live ? (paper ? 0.05 + (s - 1) * 0.8 : 0.16 + (s - 1) * 1.6) : paper ? 0.04 : 0.07})`);
  glow.addColorStop(1, "hsla(0,0%,0%,0)");
  ctx.fillStyle = glow;
  ctx.fillRect(0, 0, W, H);

  if (paper) {   // (a soft shadow under the white heart, so it stands on the card)
    const sh = ctx.createRadialGradient(cx, cy + unit * 1.25, 0, cx, cy + unit * 1.25, unit * 1.1);
    sh.addColorStop(0, "rgba(40,50,70,0.22)");
    sh.addColorStop(1, "rgba(40,50,70,0)");
    ctx.fillStyle = sh;
    ctx.fillRect(cx - unit * 1.2, cy + unit * 0.9, unit * 2.4, unit * 0.7);
  }
  // The shockwave rings: around the heart, flat in its own floor, growing and fading.
  // (Light added on top doesn't show on a light card: there they're drawn normally.)
  ctx.globalCompositeOperation = paper ? "source-over" : "lighter";
  HR3D.rings = HR3D.rings.filter((born) => t - born < 1.6);
  for (const born of HR3D.rings) {
    const age = (t - born) / 1.6, rad = 0.9 + age * 1.5, a = (1 - age) * 0.55;
    ctx.fillStyle = paper ? `hsla(${hue},${HR3D.live ? 70 : 8}%,${HR3D.live ? 58 : 62}%,${a * 0.8})` : `hsla(${hue},${sat}%,68%,${a})`;
    for (let k = 0; k < 90; k++) {
      const ang = (k / 90) * Math.PI * 2;
      const [px, py, , f] = view(Math.cos(ang) * rad, -0.15, Math.sin(ang) * rad);
      ctx.fillRect(px - dpr * f, py - dpr * f, 2 * dpr * f, 2 * dpr * f);
    }
  }

  // The points: lit by a light up and to the left, the far side dimmer, a few twinkling. Drawn in
  // brightness groups, one colour and one fill each (1,500 fills a frame, one a point, was most of
  // the tab's time); on the light card the far side's groups go first, so the near ones cover them.
  const L = [-0.45, 0.6, -0.66], GROUPS = 18;
  const groups = [[], []].map(() => Array.from({ length: GROUPS }, () => []));   // [far side, near side][brightness]
  for (const p of HR3D.pts) {
    const [sx, sy, depth, f] = view(p[0] * s, p[1] * s, p[2] * s);
    const nx = p[3] * cosY + p[5] * sinY, nz1 = -p[3] * sinY + p[5] * cosY;
    const ny = p[4] * cosX - nz1 * sinX, nz = p[4] * sinX + nz1 * cosX;
    const lit = Math.max(0, nx * L[0] + ny * L[1] + nz * L[2]);
    const near = nz < 0;   // (toward you, or the far side seen through it)
    const tw = 0.85 + 0.15 * Math.sin((still ? 0 : t * 3) + p[6] * 40);
    const b = (0.18 + 0.82 * lit) * (near ? 1 : 0.35) * tw;
    const level = paper ? Math.min(1, (0.1 + 0.9 * lit) * tw) : b;
    const r = (0.7 + 1.5 * b) * dpr * f * (depth < 0 ? 1.1 : 0.9);
    groups[near ? 1 : 0][Math.min(GROUPS - 1, Math.floor(level * GROUPS))].push(sx, sy, r);
  }
  groups.forEach((side, near) => side.forEach((list, g) => {
    if (!list.length) return;
    const level = (g + 0.5) / GROUPS;
    ctx.fillStyle = paper
      ? `hsla(220,12%,${Math.round(40 + 60 * level)}%,${near ? 1 : 0.22})`
      : `hsla(${hue},${sat}%,${HR3D.live ? 38 + 42 * level : 30 + 40 * level}%,${0.25 + 0.75 * level})`;
    ctx.beginPath();
    for (let i = 0; i < list.length; i += 3) {
      ctx.moveTo(list[i] + list[i + 2], list[i + 1]);
      ctx.arc(list[i], list[i + 1], list[i + 2], 0, Math.PI * 2);
    }
    ctx.fill();
  }));
  ctx.globalCompositeOperation = "source-over";

  // The heart monitor line along the bottom: a spike on each beat, scrolling left.
  const baseY = H * 0.92, step = 2 * dpr, cols = Math.ceil(W / step);
  if (HR3D.ecg.length !== cols) { HR3D.ecg = new Array(cols).fill(0); HR3D.ecgAt = t; }
  // One column every 1/60 s, worked out from the time (not once a frame), each the strongest
  // point of its slice: at a fast BPM the spike is shorter than a frame and would be missed.
  const COL = 1 / 60;
  let added = 0;
  if (t - HR3D.ecgAt > cols * COL) HR3D.ecgAt = t - cols * COL;   // (back after a while: just today's line)
  while (t - HR3D.ecgAt >= COL && added < cols) {
    let v = 0;
    for (let k = 0; k < 8; k++) {
      const tc = HR3D.ecgAt + (k / 8) * COL;
      const w = hr3dEcg((((tc - HR3D.beatAt) / period) % 1 + 1) % 1);
      if (Math.abs(w) > Math.abs(v)) v = w;
    }
    HR3D.ecg.push(v);
    HR3D.ecgAt += COL;
    added++;
  }
  if (added) HR3D.ecg.splice(0, HR3D.ecg.length - cols);
  ctx.lineWidth = 1.6 * dpr;
  ctx.strokeStyle = paper ? (HR3D.live ? "#d23a4a" : "#a3a9b4") : `hsla(${hue},${sat}%,62%,0.85)`;
  ctx.shadowColor = `hsla(${hue},${sat}%,60%,0.9)`;
  ctx.shadowBlur = paper ? 0 : 6 * dpr;
  ctx.beginPath();
  HR3D.ecg.forEach((v, i) => { const x = i * step, y = baseY - v * H * 0.09; i ? ctx.lineTo(x, y) : ctx.moveTo(x, y); });
  ctx.stroke();
  ctx.shadowBlur = 0;
  // (fades in from the left edge, like an old monitor)
  const fade = ctx.createLinearGradient(0, 0, W * 0.25, 0);
  fade.addColorStop(0, "rgba(0,0,0,1)");
  fade.addColorStop(1, "rgba(0,0,0,0)");
  ctx.globalCompositeOperation = "destination-out";
  ctx.fillStyle = fade;
  ctx.fillRect(0, baseY - H * 0.12, W * 0.25, H * 0.2);
  ctx.globalCompositeOperation = "source-over";
}

// What's on screen of this tab: scrolled away, the 3D heart and the live chart aren't drawn (they kept the
// page busy 60 times a second, for nobody), and are again as soon as they're back.
const hrAway = new Set();
const hrOnScreen = (id) => !hrAway.has(id);
function hrWatch() {
  if (!window.IntersectionObserver) return;
  const root = document.querySelector(".main-scroll");
  const watch = new IntersectionObserver((list) => list.forEach((e) => {
    if (!e.isIntersecting) return hrAway.add(e.target.id);
    if (!hrAway.delete(e.target.id)) return;
    if (e.target.id === "hr-3d") hr3dStart();
    else if (heartLast && heartLast.accepted) hrChart(heartLast.recent || []);
  }), { root, rootMargin: "80px" });
  ["hr-3d", "hr-chart"].forEach((id) => watch.observe($(id)));
}

const HR3D_GAP_MS = 9.5;   // (a faster screen than 100 Hz: every second or third of its frames is plenty)

function hr3dFrame(now) {
  HR3D.raf = 0;
  if (!$("view-heart").classList.contains("on") || pageHidden() || $("hr-body").hidden || !hrOnScreen("hr-3d")) return;
  if (now - HR3D.last < HR3D_GAP_MS) {
    HR3D.raf = requestAnimationFrame(hr3dFrame);
    return;
  }
  const dt = HR3D.last ? Math.min(0.05, (now - HR3D.last) / 1000) : 0;
  HR3D.last = now;
  if (!HR3D.drag) {
    if (Math.abs(HR3D.vy) > 0.0005) { HR3D.ry += HR3D.vy; HR3D.vy *= 0.95; }
    else if (!hrReduce.matches) HR3D.ry += dt * 0.45;   // (turns slowly by itself)
    HR3D.rx += (-0.18 - HR3D.rx) * 0.04;                  // (and tips back upright)
  }
  hr3dDraw(now);
  HR3D.raf = requestAnimationFrame(hr3dFrame);
}

function hr3dStart() {
  if (HR3D.raf) return;   // (it's going: every reading comes by here, and starting over held it still for a frame)
  HR3D.last = 0;
  HR3D.raf = requestAnimationFrame(hr3dFrame);
}

const HR_ZONES = [[0, "Calm"], [90, "Focused"], [120, "Intense"], [150, "All in"]];

function hr3dHero(h, live) {
  live = live && Number.isFinite(h.bpm) && h.bpm > 0;   // (a reading that isn't a heart rate: not live)
  HR3D.live = live && !!h.enabled;
  HR3D.bpm = live ? h.bpm : null;
  const hero = $("hr-hero");
  if (!hero) return;
  hero.classList.toggle("live", HR3D.live);
  addonText("hr-hero-bpm", HR3D.live ? String(h.bpm) : "--");
  addonText("hr-hero-k", $("hr-status").textContent || "Not connected");
  const zone = HR3D.live ? Math.max(0, HR_ZONES.filter(([from]) => h.bpm >= from).length - 1) : -1;
  document.querySelectorAll("#hr-zones .hr-zone").forEach((z, i) => z.classList.toggle("on", i === zone));
  // The marker along the zones (60 to 180 BPM end to end).
  const m = $("hr-zone-mark");
  m.hidden = !HR3D.live;
  if (HR3D.live) m.style.transform = `translateX(${Math.max(0, Math.min(100, ((h.bpm - 60) / 120) * 100)).toFixed(1)}%)`;
  const s = h.session || {};
  addonText("hr-hero-avg", s.avg !== null && s.avg !== undefined ? hrNum(s.avg) : "-");
  addonText("hr-hero-max", s.max !== null && s.max !== undefined ? hrNum(s.max) : "-");
  addonText("hr-hero-zone", HR3D.live ? `${HR_ZONES[zone][1]} right now` : "Your heart shows up here once it's reading.");
  hr3dStart();
}

function hr3dBind() {
  const cv = $("hr-3d");
  if (!cv) return;
  hrWatch();
  cv.addEventListener("pointerdown", (e) => {
    HR3D.drag = { x: e.clientX, y: e.clientY, t: performance.now() };
    HR3D.vy = 0;
    cv.setPointerCapture(e.pointerId);
    cv.classList.add("grab");
  });
  cv.addEventListener("pointermove", (e) => {
    const d = HR3D.drag;
    if (!d) return;
    const dx = e.clientX - d.x, dy = e.clientY - d.y;
    HR3D.ry += dx * 0.012;
    HR3D.rx = Math.max(-0.9, Math.min(0.9, HR3D.rx + dy * 0.01));
    const dt = Math.max(1, performance.now() - d.t);
    HR3D.vy = (dx * 0.012) / dt * 16;
    HR3D.drag = { x: e.clientX, y: e.clientY, t: performance.now() };
  });
  const end = () => { HR3D.drag = null; cv.classList.remove("grab"); };
  cv.addEventListener("pointerup", end);
  cv.addEventListener("pointercancel", end);
}
