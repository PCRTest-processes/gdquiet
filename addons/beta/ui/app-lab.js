// GD Quiet's Beta lab tab (the beta add-on: lab_*.py). Lights, the focus sound, the
// microphone, Twitch chat, spoken callouts, voice commands, the mini window, best-runs
// reels and level details: each one off until it's turned on here.

let labData = null;
let labTimer = null;
const LAB_KINDS = { hue: "Philips Hue", govee: "Govee", nanoleaf: "Nanoleaf", openrgb: "OpenRGB" };

function labCall(method, ...args) {
  return addonCall("beta", method, ...args);
}

function labText(id, text) {
  const el = $(id);
  if (el && el.textContent !== text) el.textContent = text || "";
}

function labRow(main, sub, btnText, data) {
  const row = document.createElement("div");
  row.className = "lab-row";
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

function labRender(d) {
  if (!d) return;
  labData = d;
  const lights = d.lights || {};
  const list = $("lab-lights-list");
  const sig = JSON.stringify([lights.devices, lights.found]);
  if (list.dataset.sig !== sig) {
    list.dataset.sig = sig;
    list.replaceChildren(...(lights.devices || []).map((x) => labRow(x.name, `${LAB_KINDS[x.kind] || x.kind} · ${x.host}`, "Remove", { labLightsRemove: x.host })));
    $("lab-lights-found").replaceChildren(...(lights.found || []).map((x) => labRow(x.name, `Found: ${x.host}`, "Add", { labLightsPair: x.kind, host: x.host, name: x.name })));
  }
  labText("lab-lights-msg", lights.message);
  labText("lab-mic-msg", (d.mic || {}).message);
  const tw = d.twitch || {};
  const twMsg = tw.status === "needs_app" ? "Twitch chat isn't set up in this beta yet."
    : tw.status === "connected" ? `In ${tw.login}'s chat.`
    : tw.login ? `Signed in as ${tw.login}.${tw.message ? " " + tw.message : ""}` : tw.message || "Not signed in.";
  labText("lab-twitch-msg", twMsg);
  $("lab-twitch-code").hidden = !tw.code;
  labText("lab-twitch-code-text", tw.code ? tw.code.user_code : "");
  $("lab-twitch-in").hidden = Boolean(tw.login) || tw.status === "needs_app";
  $("lab-twitch-out").hidden = !tw.login;
  const v = d.voice || {};
  labText("lab-voice-msg", [v.message, v.heard ? `Heard: "${v.heard}"` : ""].filter(Boolean).join(" "));
  const reel = d.reel || {};
  const rl = $("lab-reel-list");
  const rsig = JSON.stringify(reel.levels);
  if (rl.dataset.sig !== rsig) {
    rl.dataset.sig = rsig;
    rl.replaceChildren(...(reel.levels || []).map((x) => labRow(x.level, x.clips === 1 ? "1 clip" : `${x.clips} clips`, "Make a reel", { labReel: x.level })));
  }
  $("lab-reel-week").disabled = !reel.week || Boolean(reel.busy);
  labText("lab-reel-msg", reel.busy || reel.message || ((reel.levels || []).length ? "" : "No clips yet: turn on auto-clips on the OBS tab."));
}

function labRenderSettings(state) {
  const cfg = (state && state.cfg) || {};
  const mute = $("lab-lights-mute"), best = $("lab-lights-best"), sound = $("lab-focus-sound");
  if (!mute) return;
  if (document.activeElement !== mute && cfg.lab_lights_mute_color) mute.value = cfg.lab_lights_mute_color;
  if (document.activeElement !== best && cfg.lab_lights_best_color) best.value = cfg.lab_lights_best_color;
  if (document.activeElement !== sound && cfg.lab_focus_sound) sound.value = cfg.lab_focus_sound;
}

async function labLoad() {
  try {
    labRender(await labCall("lab_state"));
  } catch (_) {}
}

function labLoop() {
  clearTimeout(labTimer);
  if (navCurrent() !== "lab") return;
  labLoad();
  labTimer = setTimeout(labLoop, pageHidden() ? 10000 : 1500);
}

function labBind() {
  const view = $("view-lab");
  if (!view) return;
  $("lab-lights-scan").addEventListener("click", async () => {
    labText("lab-lights-msg", "Looking...");
    labRender({ ...labData, lights: await labCall("lights_scan") });
  });
  $("lab-lights-add").addEventListener("click", async () => {
    const kind = $("lab-lights-kind").value;
    const host = kind === "openrgb" ? "127.0.0.1" : $("lab-lights-host").value.trim();
    labRender({ ...labData, lights: await labCall("lights_pair", kind, host, LAB_KINDS[kind]) });
  });
  view.addEventListener("click", async (e) => {
    const pair = e.target.closest("[data-lab-lights-pair]");
    if (pair) labRender({ ...labData, lights: await labCall("lights_pair", pair.dataset.labLightsPair, pair.dataset.host, pair.dataset.name) });
    const remove = e.target.closest("[data-lab-lights-remove]");
    if (remove) labRender({ ...labData, lights: await labCall("lights_remove", remove.dataset.labLightsRemove) });
    const test = e.target.closest("[data-lab-lights-test]");
    if (test) labCall("lights_test", test.dataset.labLightsTest);
    const reel = e.target.closest("[data-lab-reel]");
    if (reel) labRender({ ...labData, reel: await labCall("reel_make", reel.dataset.labReel) });
  });
  for (const [id, key] of [["lab-lights-mute", "lab_lights_mute_color"], ["lab-lights-best", "lab_lights_best_color"], ["lab-focus-sound", "lab_focus_sound"]]) {
    $(id).addEventListener("change", async () => {
      await mutate((a) => a.set_setting(key, $(id).value));
      flashSaved();
    });
  }
  $("lab-focus-test").addEventListener("click", () => labCall("focus_test"));
  $("lab-callouts-test").addEventListener("click", () => labCall("callouts_test"));
  $("lab-mic-test").addEventListener("click", async () => labText("lab-mic-msg", (await labCall("mic_test")).message));
  $("lab-twitch-in").addEventListener("click", async () => labRender({ ...labData, twitch: await labCall("twitch_sign_in") }));
  $("lab-twitch-out").addEventListener("click", async () => labRender({ ...labData, twitch: await labCall("twitch_sign_out") }));
  $("lab-reel-week").addEventListener("click", async () => labRender({ ...labData, reel: await labCall("reel_make", "__week__") }));
}

// Level details on the Levels tab: asked for the levels shown, a few at a time (the app
// looks the rest up in the background and the page asks again).
const labLevelInfo = {};
let labLevelAskedAt = 0;

function labLevelBits(l) {
  if (!latestState || !latestState.cfg || !latestState.cfg.lab_levelinfo_on || !l.level_id) return [];
  const d = labLevelInfo[l.level_id];
  if (!d) {
    labAskLevels();
    return [];
  }
  const bits = [];
  if (d.creator) bits.push(`<span class="lvl-lab">by ${escapeHtml(d.creator)}</span>`);
  if (d.song) bits.push(`<span class="lvl-lab" data-no-i18n>♪ ${escapeHtml(d.song)}</span>`);
  if (d.length) bits.push(`<span class="lvl-lab">${escapeHtml(d.length)}</span>`);
  if (d.objects) bits.push(`<span class="lvl-lab">${Number(d.objects).toLocaleString()} objects</span>`);
  return bits;
}

let labLevelRetry = null;

function labAskLevels() {
  const now = Date.now();
  if (now - labLevelAskedAt < 3000) return;
  labLevelAskedAt = now;
  const ids = ((latestState && latestState.levels) || []).map((l) => l.level_id).filter((id) => id && !labLevelInfo[id]);
  if (!ids.length) return;
  labCall("level_details", ids).then((res) => {
    const got = (res && res.details) || {};
    if (Object.keys(got).length) {
      Object.assign(labLevelInfo, got);
      if (latestState) renderLevels(latestState.levels || []);   // (its signature changed: labLevelSig)
    }
    // The app looks the rest up in the background: ask again in a few seconds, while the
    // Levels tab is open and some are still missing.
    clearTimeout(labLevelRetry);
    if (res && res.on && ids.some((id) => !labLevelInfo[id])) {
      labLevelRetry = setTimeout(() => { if (navCurrent() === "levels") labAskLevels(); }, 3500);
    }
  }).catch(() => {});
}

function labLevelSig() {
  const on = Boolean(latestState && latestState.cfg && latestState.cfg.lab_levelinfo_on);
  return `${on}:${Object.keys(labLevelInfo).length}`;
}

// Plugged into the page by app-addons.js.
GDQ_ADDONS.lab = {
  bind: labBind,
  render: labRenderSettings,
  page(page) {
    if (page === "lab") labLoop();
  },
  levelBits: labLevelBits,
  levelSig: labLevelSig,
};
