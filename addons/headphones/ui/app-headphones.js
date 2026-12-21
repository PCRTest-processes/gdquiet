// GD Quiet's Headphones tab (the beta add-on: addons.py, app-addons.js). Your headphones' noise mode, the 3D model
// (app-hp3d.js), connecting, the demo pairs, and what GD Quiet switches when it mutes.

let hpData = null;
let hpTimer = null;
let hp3dReady = null;        // the mount, once started
let hpScanning = false;
let hpLevelDrag = false;

const HP_MODE_NAMES = { anc: "Noise cancelling", ambient: "Ambient sound", wind: "Wind reduction", off: "Off" };
const HP_DEMO_NAMES = {
  "sony-classic": "Sony WH-1000XM4", "sony-sleek": "Sony WH-1000XM5", soundcore: "Soundcore Life Q30",
  "buds-round": "Galaxy Buds2 Pro", "buds-disc": "Sony WF-1000XM5",
};
const HP_COLOR_NAMES = { black: "Black", silver: "Silver", blue: "Blue", pink: "Pink", white: "White", graphite: "Graphite", purple: "Purple" };

async function hpLoop() {
  clearTimeout(hpTimer);
  if (!$("view-headphones").classList.contains("on")) {
    HP3D.stop();
    return;
  }
  if (!hp3dReady) {
    hp3dReady = HP3D.mount($("hp-stage")).then((ok) => {
      $("hp-nogl").hidden = Boolean(ok);
      HP3D.onAction(hpAction);
      return ok;
    }).catch(() => { $("hp-nogl").hidden = false; return false; });
  }
  if (await hp3dReady) HP3D.start();
  if (!pageHidden()) await hpLoad();
  hpTimer = setTimeout(hpLoop, hpData && (hpData.status === "connecting") ? 700 : 1500);
}

async function hpLoad() {
  if (!api()) return;
  try {
    renderHeadphones(await addonCall("headphones", "get_headphones"));
  } catch (_) {}
}

function renderHeadphones(d) {
  if (!d) return;
  const lastModel = hpData && hpData._lastModel;
  hpData = d;
  const live = d.status === "connected" || d.status === "demo";
  const model = d.model || d.demo_model || lastModel || "sony-classic";
  hpData._lastModel = model;

  // the 3D model
  const def = HP3D.MODELS[model];
  const colors = def ? Object.keys(def.colors) : [];
  const color = (d.colors || {})[model] && colors.includes(d.colors[model]) ? d.colors[model] : colors[0];
  HP3D.show(model, color);
  HP3D.setMode(live ? d.mode || "off" : "off", d.level);
  HP3D.setConnected(live);

  // top: name, status, battery
  $("hp-name").textContent = d.device && d.device.name ? d.device.name : "No headphones";
  const pill = $("hp-pill");
  const pills = { connected: ["Connected", "ok"], connecting: ["Connecting...", "wait"], demo: ["Demo", "demo"], error: ["Not connected", "bad"], off: ["Not connected", ""] };
  const [ptext, pcls] = pills[d.status] || pills.off;
  pill.textContent = ptext;
  pill.className = "hp-pill" + (pcls ? " " + pcls : "");
  const bat = d.battery || {};
  const batBox = $("hp-battery");
  const batSig = JSON.stringify(bat);
  if (batBox.dataset.sig !== batSig) {
    batBox.dataset.sig = batSig;
    batBox.textContent = "";
    const add = (label, v) => {
      if (typeof v !== "number") return;
      const b = hrEl("span", undefined, "hp-bat" + (v <= 20 ? " low" : ""));
      const cell = hrEl("i");
      cell.style.setProperty("--v", `${Math.max(4, Math.min(100, v))}%`);
      b.append(cell, hrEl("span", label ? `${label} ${v}%` : `${v}%`));
      batBox.appendChild(b);
    };
    if (typeof bat.left === "number") { add("L", bat.left); add("R", bat.right); add("Case", bat.case); } else add("", bat.level);
  }
  batBox.hidden = !live || !batBox.childElementCount;
  $("hp-empty").hidden = live || d.status === "connecting";

  // modes
  const modes = d.modes || ["anc", "ambient", "off"];
  document.querySelectorAll("#hp-modes [data-hp-mode]").forEach((b) => {
    const m = b.dataset.hpMode;
    b.hidden = !(modes.includes(m) || (m === "wind" && d.wind));
    const on = live && d.mode === m;
    b.classList.toggle("on", on);
    b.classList.toggle("pending", live && d.pending === m && d.mode !== m);
    b.setAttribute("aria-checked", String(on));
    b.disabled = !live;
  });
  // the ambient level (Sony)
  const showLevel = live && d.has_level && d.mode === "ambient";
  $("hp-level").hidden = !showLevel;
  if (showLevel && !hpLevelDrag) {
    $("hp-level-range").value = String(d.level || 10);
    $("hp-level-val").textContent = String(d.level || 10);
    $("hp-voice").checked = Boolean(d.voice);
  }

  // colors
  const sw = $("hp-colors");
  const swSig = JSON.stringify([model, color]);
  if (sw.dataset.sig !== swSig) {
    sw.dataset.sig = swSig;
    sw.textContent = "";
    colors.forEach((c) => {
      const b = hrEl("button", undefined, "hp-swatch" + (c === color ? " on" : ""));
      b.type = "button";
      b.setAttribute("role", "radio");
      b.setAttribute("aria-checked", String(c === color));
      b.title = HP_COLOR_NAMES[c] || c;
      b.setAttribute("aria-label", HP_COLOR_NAMES[c] || c);
      b.style.background = def.colors[c][0];
      b.addEventListener("click", async () => renderHeadphones(await addonCall("headphones", "set_headphones_color", model, c)));
      sw.appendChild(b);
    });
  }

  // the side: status, devices, demo
  let status = d.message || "";
  if (!status) status = d.scanned ? (d.devices.length ? "Pick your headphones:" : "No paired Bluetooth devices found. Pair your headphones in Windows Settings > Bluetooth & devices first.")
    : "Pair your headphones with Windows first (Settings > Bluetooth & devices), then look for them here.";
  $("hp-status").textContent = status;
  $("hp-status").classList.toggle("warn", d.status === "error");
  $("hp-scan").textContent = hpScanning ? "Looking..." : d.scanned ? "Look again" : "Look for headphones";
  $("hp-scan").disabled = hpScanning;
  $("hp-disconnect").hidden = !(d.status === "connected" || d.status === "connecting" || d.status === "error" || d.status === "demo");
  $("hp-disconnect").textContent = d.status === "demo" ? "End the demo" : "Disconnect";

  const list = $("hp-devices");
  const devSig = JSON.stringify([d.devices, d.device && d.device.id, d.status]);
  if (list.dataset.sig !== devSig) {
    list.dataset.sig = devSig;
    list.textContent = "";
    (d.devices || []).forEach((dev) => {
      const row = hrEl("button", undefined, "hp-dev" + (dev.supported ? "" : " no") + (d.device && d.device.id === dev.id ? " on" : ""));
      row.type = "button";
      row.disabled = !dev.supported;
      const name = hrEl("b", dev.name || "Unnamed device");
      const sub = hrEl("span", dev.supported ? (dev.connected ? `${dev.label} · on` : dev.label) : "Not one GD Quiet can control", "sub-desc");
      const text = hrEl("div");
      text.append(name, sub);
      row.appendChild(text);
      if (dev.supported) row.appendChild(hrEl("span", d.device && d.device.id === dev.id ? (d.status === "connected" ? "Connected" : "...") : "Connect", "hp-dev-go"));
      row.addEventListener("click", async () => {
        if (!dev.supported) return;
        renderHeadphones(await addonCall("headphones", "headphones_connect", dev.id));
      });
      list.appendChild(row);
    });
  }

  const demo = $("hp-demo-list");
  const demoSig = JSON.stringify([d.demo_models, d.demo_model, d.status]);
  if (demo.dataset.sig !== demoSig) {
    demo.dataset.sig = demoSig;
    demo.textContent = "";
    (d.demo_models || []).forEach((m) => {
      const b = hrEl("button", HP_DEMO_NAMES[m] || m, "hp-chip" + (d.status === "demo" && d.demo_model === m ? " on" : ""));
      b.type = "button";
      b.addEventListener("click", async () => renderHeadphones(await addonCall("headphones", "headphones_demo", m)));
      demo.appendChild(b);
    });
  }

  const onMute = $("hp-on-mute");
  if (document.activeElement !== onMute) onMute.value = d.on_mute;
  const after = $("hp-after");
  if (document.activeElement !== after) after.value = d.after;
}

// A button pressed on the 3D model.
async function hpAction(action) {
  if (!api()) return;
  if (action === "nc" || action === "tap-left") {
    if (!hpData || !(hpData.status === "connected" || hpData.status === "demo")) {
      hpFlash("Connect your headphones (or pick a demo pair) to use their buttons.");
      return;
    }
    renderHeadphones(await addonCall("headphones", "headphones_action", action));
  } else if (action === "power" || action === "case") {
    const box = $("hp-battery");
    box.classList.remove("flash");
    void box.offsetWidth;
    box.classList.add("flash");
    if (box.hidden) hpFlash(hpData && hpData.status === "connected" ? "Battery: not reported yet." : "Not connected.");
  } else {
    hpFlash("That's for music: GD Quiet only uses the noise button.");
  }
}

let hpFlashTimer = null;
function hpFlash(text) {
  const el = $("hp-status");
  el.textContent = text;
  el.classList.add("flash");
  clearTimeout(hpFlashTimer);
  hpFlashTimer = setTimeout(() => { el.classList.remove("flash"); if (hpData) renderHeadphones(hpData); }, 2600);
}

function headphonesBind() {
  document.querySelectorAll("#hp-modes [data-hp-mode]").forEach((b) => {
    b.addEventListener("click", async () => {
      if (!api()) return;
      renderHeadphones(await addonCall("headphones", "headphones_set_mode", b.dataset.hpMode, null, null));
    });
  });
  const range = $("hp-level-range");
  range.addEventListener("input", () => { hpLevelDrag = true; $("hp-level-val").textContent = range.value; });
  range.addEventListener("change", async () => {
    hpLevelDrag = false;
    renderHeadphones(await addonCall("headphones", "headphones_set_mode", "ambient", Number(range.value), $("hp-voice").checked));
  });
  $("hp-voice").addEventListener("change", async () => {
    renderHeadphones(await addonCall("headphones", "headphones_set_mode", "ambient", Number(range.value), $("hp-voice").checked));
  });
  $("hp-scan").addEventListener("click", async () => {
    if (!api() || hpScanning) return;
    hpScanning = true;
    if (hpData) renderHeadphones(hpData);
    try {
      renderHeadphones(await addonCall("headphones", "headphones_scan"));
    } finally {
      hpScanning = false;
      if (hpData) renderHeadphones(hpData);
    }
  });
  $("hp-disconnect").addEventListener("click", async () => {
    if (!api()) return;
    renderHeadphones(hpData && hpData.status === "demo" ? await addonCall("headphones", "headphones_demo", "") : await addonCall("headphones", "headphones_disconnect"));
  });
  $("hp-on-mute").addEventListener("change", async () => {
    await mutate((a) => a.set_setting("hp_on_mute", $("hp-on-mute").value));
    flashSaved();
  });
  $("hp-after").addEventListener("change", async () => {
    await mutate((a) => a.set_setting("hp_after", $("hp-after").value));
    flashSaved();
  });
}

// Plugged into the page by app-addons.js.
GDQ_ADDONS.headphones = {
  bind: headphonesBind,
  page(page) {
    if (page === "headphones") hpLoop();
    else HP3D.stop();   // (the 3D only draws while you look at it)
  },
};
