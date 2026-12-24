// GD Quiet's Lights add-on (lab_lights.py): lights that react to your run.

let lightsData = {};
const LIGHT_KINDS = { hue: "Philips Hue", govee: "Govee", nanoleaf: "Nanoleaf", openrgb: "OpenRGB" };

function lightsCall(method, ...args) {
  return addonCall("lights", method, ...args);
}

function lightsRender(d) {
  if (!d) return;
  lightsData = d;
  const list = $("lab-lights-list");
  const sig = JSON.stringify([d.devices, d.found]);
  if (list.dataset.sig !== sig) {
    list.dataset.sig = sig;
    list.replaceChildren(...(d.devices || []).map((x) => addonRow(x.name, `${LIGHT_KINDS[x.kind] || x.kind} · ${x.host}`, "Remove", { lightsRemove: x.host })));
    for (const x of (d.devices || []).filter((x) => x.kind === "hue" && x.rooms && x.rooms.length)) list.append(lightsRoomRow(x));
    $("lab-lights-found").replaceChildren(...(d.found || []).map((x) => addonRow(x.name, `Found: ${x.host}`, "Add", { lightsPair: x.kind, host: x.host, name: x.name })));
  }
  addonText("lab-lights-msg", d.message);
}

function lightsRoomRow(x) {   // which of the Hue bridge's lamps: all of them, or one room's
  const row = document.createElement("div");
  row.className = "setrow";
  const label = document.createElement("span");
  label.className = "l";
  label.textContent = "Hue lights to use";
  const wrap = document.createElement("div");
  wrap.className = "select-sm";
  const sel = document.createElement("select");
  sel.className = "inp";
  sel.dataset.lightsRoom = x.host;
  sel.setAttribute("aria-label", "Hue lights to use");
  const option = (value, text) => { const o = document.createElement("option"); o.value = value; o.textContent = text; return o; };
  sel.append(option("", "All lights"), ...x.rooms.map((r) => { const o = option(r.id, r.name); o.dataset.noI18n = ""; return o; }));
  sel.value = x.room || "";
  wrap.append(sel);
  row.append(label, wrap);
  return row;
}

function lightsSettings(state) {
  const cfg = (state && state.cfg) || {};
  const mute = $("lab-lights-mute"), best = $("lab-lights-best");
  if (!mute) return;
  if (document.activeElement !== mute && cfg.lab_lights_mute_color) mute.value = cfg.lab_lights_mute_color;
  if (document.activeElement !== best && cfg.lab_lights_best_color) best.value = cfg.lab_lights_best_color;
}

function lightsBind() {
  const view = $("view-lights");
  if (!view) return;
  $("lab-lights-scan").addEventListener("click", async () => {
    addonText("lab-lights-msg", "Looking...");
    lightsRender(await lightsCall("lights_scan"));
  });
  $("lab-lights-add").addEventListener("click", async () => {
    const kind = $("lab-lights-kind").value;
    const host = kind === "openrgb" ? "127.0.0.1" : $("lab-lights-host").value.trim();
    lightsRender(await lightsCall("lights_pair", kind, host, LIGHT_KINDS[kind]));
  });
  view.addEventListener("click", async (e) => {
    const pair = e.target.closest("[data-lights-pair]");
    if (pair) lightsRender(await lightsCall("lights_pair", pair.dataset.lightsPair, pair.dataset.host, pair.dataset.name));
    const remove = e.target.closest("[data-lights-remove]");
    if (remove) lightsRender(await lightsCall("lights_remove", remove.dataset.lightsRemove));
    const test = e.target.closest("[data-lab-lights-test]");
    if (test) lightsCall("lights_test", test.dataset.labLightsTest);
  });
  view.addEventListener("change", async (e) => {
    const room = e.target.closest("[data-lights-room]");
    if (!room) return;
    lightsRender(await lightsCall("lights_room", room.dataset.lightsRoom, room.value));
    flashSaved();
  });
  for (const [id, key] of [["lab-lights-mute", "lab_lights_mute_color"], ["lab-lights-best", "lab_lights_best_color"]]) {
    $(id).addEventListener("change", async () => {
      await mutate((a) => a.set_setting(key, $(id).value));
      flashSaved();
    });
  }
}

GDQ_ADDONS.lights = {
  bind: lightsBind,
  render: lightsSettings,
  page(page) {
    if (page === "lights") lightsCall("lights_rooms").then(lightsRender).catch(() => {});
    if (page === "lights") addonLoop("lights", async () => lightsRender(await lightsCall("state")), 1500);
  },
};
