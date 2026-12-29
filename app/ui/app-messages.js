// GD Quiet page script: Settings > Messages, there while messages are on. The screen the messages come up on,
// big, with the message on it to drag to where you want it, and all your screens small under it, the way
// they're set up in Windows: click one to get the messages there. After each change a real one comes up at
// that spot (app_popup.py), to see how it really is. Where Geometry Dash is, there are hills at night; the others show a desktop.

const MSG = { view: null, drag: null, looking: false, wasOn: null, sizing: false, sig: "",
  want: null, timer: 0, saves: 0, late: null, over: false };   // (want: what's being saved, until the app answered)
const MSG_LOOK_MS = 3000;          // (a screen plugged in, or the game moved to another one)
const MSG_WIDE = 640, MSG_TALL = 360;   // the big screen is at most this
const MSG_KEY_MS = 250;            // arrow keys: saved once they rest this long
const MSG_SNAP = 9;                // this near a corner, an edge or the middle, it goes there

function renderMessages(state) {
  const on = (state.cfg || {}).popup_on !== false, tab = $("nav-messages");
  if (tab.hidden === on) {
    tab.hidden = !on;
    if (on && MSG.wasOn === false) { navOpen.add("settings"); navSaveOpen(); }   // (just turned on: its tab shows)
    navRender();
  }
  MSG.wasOn = on;
  MSG.over = (state.cfg || {}).popup_over_game === true;
  if ($("msg-open-btn").hidden === on) $("msg-open-btn").hidden = !on;
  $("popup-sound-row").hidden = !on;
  if (document.activeElement !== $("set-popup-sound")) $("set-popup-sound").value = ["all", "off"].includes((state.cfg || {}).popup_sound) ? state.cfg.popup_sound : "friends";
  if (!on && navCurrent() === "messages") showPage("settings");
}

async function messagesLoop() {
  if (MSG.view) msgDraw(MSG.view);
  if (MSG.looking) return;
  MSG.looking = true;
  try {
    while ($("view-messages").classList.contains("on")) {
      if (!pageHidden() && !msgBusy() && api() && api().get_popup_place) {
        const saves = MSG.saves, view = await api().get_popup_place();
        if (!msgBusy() && saves === MSG.saves) msgDraw(view);   // (not one from before something was changed)
      }
      await new Promise((next) => setTimeout(next, MSG_LOOK_MS));
    }
  } catch (_) {
    // (GD Quiet is closing)
  } finally {
    MSG.looking = false;
  }
}

// ---- where things are ----

// The screen it's on: the one that was picked, or else Geometry Dash's (the main one while that's closed).
const msgHome = (view) => view.screens.find((s) => s.id === (view.picked || view.game)) || view.screens.find((s) => s.main) || view.screens[0];

// How many of the page's pixels one of the big screen's is.
function msgScale(view) {
  const [l, t, r, b] = msgHome(view).all, room = ($("msg-stage").clientWidth || MSG_WIDE + 16) - 16;
  return Math.min(Math.min(room, MSG_WIDE) / (r - l), MSG_TALL / (b - t));
}

// Where on a screen that spot is: 0 to 1 to the right and down, like popup.exactly() counts it.
function msgAt(screen, x, y) {
  const [l, t, r, b] = screen.work, [w, h] = screen.note, e = screen.edge;
  const part = (v, from, room) => (room > 0 ? Math.max(0, Math.min(1, (v - from) / room)) : 0);
  return [part(x, l + e, r - l - 2 * e - w), part(y, t + e, b - t - 2 * e - h)];
}

function msgSpot(screen, at) {
  const [l, t, r, b] = screen.work, [w, h] = screen.note, e = screen.edge;
  return [l + e + at[0] * Math.max(0, r - l - 2 * e - w), t + e + at[1] * Math.max(0, b - t - 2 * e - h), w, h];
}

// Where it is now: where it was just moved to with the arrow keys, or else where the app said.
const msgNow = (view) => (MSG.want && MSG.want.at.length ? msgSpot(msgHome(view), MSG.want.at) : view.spot);

// ---- drawing it ----

function msgCard(el, view, screen, by) {
  if (!el.firstChild) {
    const head = document.createElement("div"), icon = document.createElement("img"), name = document.createElement("span");
    icon.src = "logo.png";
    icon.alt = "";
    name.textContent = "GD Quiet";
    head.append(icon, name);
    const text = document.createElement("p");
    text.style.margin = "0";
    el.dataset.noI18n = "";
    el.append(head, text);
  }
  if (el.lastChild.textContent !== view.text) el.lastChild.textContent = view.text;
  el.style.setProperty("--k", String(screen.scale * by));
  Object.assign(el.style, { width: `${screen.note[0] * by}px`, height: `${screen.note[1] * by}px` });
}

function msgPlace(view, spot) {
  const home = msgHome(view), f = msgScale(view), note = $("msg-note");
  msgCard(note, view, home, 1);
  note.style.setProperty("--f", String(f));
  note.style.transform = `translate(${(spot[0] - home.all[0]) * f}px,${(spot[1] - home.all[1]) * f}px) scale(${f})`;
}

function msgScreens(view) {
  const desk = $("msg-desk"), all = view.screens, home = msgHome(view);
  const left = Math.min(...all.map((s) => s.all[0])), top = Math.min(...all.map((s) => s.all[1]));
  const wide = Math.max(...all.map((s) => s.all[2])) - left, tall = Math.max(...all.map((s) => s.all[3])) - top;
  const by = Math.min(Math.min(($("msg-stage").clientWidth || MSG_WIDE) - 8, 150 * all.length) / wide, 110 / tall), had = document.activeElement;
  const back = had && had.classList && had.classList.contains("msg-mon") ? had.dataset.msg : "";
  Object.assign(desk.style, { width: `${wide * by}px`, height: `${tall * by}px` });
  desk.textContent = "";
  // Numbered from left to right.
  [...all].sort((a, b) => a.all[0] - b.all[0] || a.all[1] - b.all[1]).forEach((s, i) => {
    const el = document.createElement("button"), [l, t, r, b] = s.all, number = document.createElement("b"), inside = document.createElement("span"), cv = document.createElement("canvas");
    el.type = "button";
    el.className = `msg-mon${s === home ? " on" : ""}`;
    el.dataset.msg = s.id;
    el.dataset.noI18n = number.dataset.noI18n = "";
    el.setAttribute("aria-pressed", String(s === home));
    el.setAttribute("aria-label", `${i + 1}: ${r - l} × ${b - t}${s.id === view.game ? ", Geometry Dash" : ""}`);
    number.textContent = String(i + 1);
    inside.append(cv);
    el.append(inside, number);
    Object.assign(el.style, { left: `${(l - left) * by + 2}px`, top: `${(t - top) * by + 2}px`, width: `${(r - l) * by - 4}px`, height: `${(b - t) * by - 4}px` });
    el.addEventListener("click", () => msgSave({ screen: s.id }));
    desk.append(el);
    msgPicture(cv, view, s);
    if (s.id === back) el.focus({ preventScroll: true });   // (drawn again under the keyboard's focus)
    if (s !== home) return;
    $("msg-name").textContent = "";
    const bold = document.createElement("b");
    bold.textContent = String(i + 1);
    $("msg-name").append(bold, ` · ${r - l} × ${b - t}${s.id === view.game ? " · Geometry Dash" : ""}`);
  });
}

function msgDraw(view) {
  if (!view || !Array.isArray(view.screens) || !view.screens.length) return;
  const home = msgHome(view), [l, t, r, b] = home.all, f = msgScale(view), scr = $("msg-scr"), note = $("msg-note");
  const sig = JSON.stringify([view.screens.map((s) => [s.id, s.all]), view.game, view.game_at, home.id, f]), same = sig === MSG.sig;
  MSG.view = view;
  MSG.late = null;
  // (Another tab by now: a picture has no size there, so it's drawn when this one opens again.)
  if (!$("view-messages").classList.contains("on")) { MSG.sig = ""; return; }
  MSG.sig = sig;
  Object.assign(scr.style, { width: `${(r - l) * f}px`, height: `${(b - t) * f}px` });
  if (!same) { msgScreens(view); msgPicture($("msg-scene"), view, home); }
  note.classList.toggle("slide", same && !note.hidden);   // (to its new spot; on another screen it's just there)
  note.hidden = !view.spot;
  if (view.spot) msgPlace(view, msgNow(view));
  const sharp = (window.devicePixelRatio || 1) * (parseFloat(getComputedStyle(document.documentElement).getPropertyValue("--zoom")) || 1);
  msgCard($("msg-card"), view, home, 1 / sharp);
  const follow = !view.picked && !view.gone;
  $("msg-follow").classList.toggle("on", follow);
  $("msg-gone").hidden = !view.gone;
  // When they come up there. Without the game open it isn't known yet whether that's its screen.
  const when = !view.picked || view.picked === view.game ? (MSG.over ? "" : "game") : view.game ? "other" : MSG.over ? "" : "any";
  ["game", "other", "any"].forEach((one) => { $(`msg-when-${one}`).hidden = one !== when; });
  msgSize(view.size);
}

function msgSize(size) {
  const bar = $("msg-size");
  bar.value = String(size);
  bar.style.setProperty("--fill", `${((size - 75) / 125) * 100}%`);
  $("msg-pct").textContent = `${size}%`;
}

// While the slider moves: as it will be, before it's saved.
function msgSizing(size) {
  msgSize(size);
  const view = MSG.view;
  if (!view || !view.spot) return;
  const by = size / view.size, home = msgHome(view), at = msgAt(home, ...msgNow(view));
  const as = { ...view, screens: view.screens.map((s) => ({ ...s, note: s.note.map((v) => Math.round(v * by)), scale: s.scale * by })) };
  $("msg-note").classList.remove("slide");
  msgPlace(as, msgSpot(msgHome(as), at));
  const sharp = (window.devicePixelRatio || 1) * (parseFloat(getComputedStyle(document.documentElement).getPropertyValue("--zoom")) || 1);
  msgCard($("msg-card"), as, msgHome(as), 1 / sharp);
}

// ---- what's on the screens ----

function msgPicture(cv, view, screen) {
  const w = cv.clientWidth, h = cv.clientHeight, sharp = Math.min(2, window.devicePixelRatio || 1);
  if (!w || !h) return;
  const ctx = cv.getContext("2d"), W = Math.round(w * sharp), H = Math.round(h * sharp);
  if (!ctx) return;
  if (cv.width !== W || cv.height !== H) { cv.width = W; cv.height = H; }
  msgDesktop(ctx, W, H);
  if (screen.id !== view.game || !view.game_at) return;
  const [l, t, r, b] = screen.all, by = W / (r - l), at = view.game_at;
  ctx.save();
  ctx.translate((at[0] - l) * by, (at[1] - t) * by);
  msgHills(ctx, (at[2] - at[0]) * by, (at[3] - at[1]) * by);
  ctx.restore();
}

function msgDesktop(ctx, w, h) {
  const box = (x, y, bw, bh, color) => { ctx.fillStyle = color; ctx.fillRect(x, y, bw, bh); };
  box(0, 0, w, h, "#23343b");
  const line = Math.max(1, Math.round(h / 330));
  for (const [x, y, bw, bh, rows] of [[0.09, 0.12, 0.46, 0.5, [0.6, 0.74, 0.48, 0.66]], [0.44, 0.31, 0.45, 0.46, [0.7, 0.52, 0.6]]]) {
    box(x * w, y * h, bw * w, bh * h, "#474c57");
    box(x * w + line, y * h + line, bw * w - 2 * line, bh * h - 2 * line, "#2b2e35");
    box(x * w + line, y * h + line, bw * w - 2 * line, h * 0.04, "#383c45");
    rows.forEach((far, i) => box((x + bw * 0.07) * w, (y + 0.13 + i * 0.075) * h, bw * far * w, Math.max(1, h * 0.012), "#59606e"));
  }
  box(0, h * 0.945, w, h * 0.055, "#14171b");
  const dot = Math.max(2, h * 0.024);
  for (let i = 0; i < 5; i++) box(w / 2 + (i - 2.5) * dot * 1.7, h * 0.9725 - dot / 2, dot, dot, i ? "#7f8896" : "#82d1e0");
}

// Geometry Dash's screen (or its window): hills at night, with a moon and stars.
function msgHills(ctx, w, h) {
  const SKY = "#2f3b47";
  const dot = (x, y, r, color) => { ctx.fillStyle = color; ctx.beginPath(); ctx.arc(x, y, r, 0, Math.PI * 2); ctx.fill(); };
  const land = (color, tops) => {
    ctx.fillStyle = color;
    ctx.beginPath();
    ctx.moveTo(0, h);
    tops.forEach(([x, y]) => ctx.lineTo(x * w, y * h));
    ctx.lineTo(w, h);
    ctx.fill();
  };
  ctx.beginPath();
  ctx.rect(0, 0, w, h);
  ctx.clip();
  ctx.fillStyle = SKY;
  ctx.fillRect(0, 0, w, h);
  const spread = (n) => { const v = Math.sin(n) * 43758.5; return v - Math.floor(v); };   // (the same sky every time)
  for (let i = 0; i < 34; i++) {
    const x = spread(i * 127.1) * w, y = spread(i * 311.7) * h * 0.5;
    if (Math.hypot(x - w * 0.74, y - h * 0.25) > h * 0.12) dot(x, y, Math.max(0.8, h * 0.0022 * (1 + (i % 3) * 0.5)), "#7f90a0");
  }
  dot(w * 0.74, h * 0.25, h * 0.075, "#d9e2ea");
  dot(w * 0.74 + h * 0.027, h * 0.232, h * 0.066, SKY);
  land("#3b4a58", [[0, 0.62], [0.12, 0.47], [0.22, 0.58], [0.36, 0.38], [0.5, 0.6], [0.62, 0.49], [0.78, 0.63], [0.9, 0.5], [1, 0.6]]);
  for (const [color, base, waves] of [["#33414d", 0.68, [[0.045, 6, 1], [0.02, 13, 2]]], ["#2a3640", 0.79, [[0.04, 7, 4], [0.015, 17, 1]]], ["#212b33", 0.9, [[0.03, 5, 2.4]]]]) {
    land(color, Array.from({ length: 121 }, (_, i) => [i / 120, waves.reduce((y, [high, often, from]) => y + high * Math.sin(i / 120 * often + from), base)]));
  }
}

// ---- moving it ----

const msgBusy = () => Boolean(MSG.drag || MSG.sizing || MSG.want);

// Only what was changed is another: a picked screen that isn't connected right now (view.gone) stays picked.
function msgSave(change, wait = 0) {
  const view = MSG.late || MSG.view;
  if (!view) return;
  MSG.want = { ...(MSG.want || { screen: view.picked || view.gone || "", at: view.at || [], size: view.size }), ...change };
  clearTimeout(MSG.timer);
  if (wait) MSG.timer = setTimeout(msgSend, wait);
  else msgSend();
}

async function msgSend() {
  const want = MSG.want;
  if (!want) return;
  MSG.saves += 1;
  let view = null;
  try {
    if (api()) view = await api().set_popup_place(want.screen, want.at, want.size);
  } finally {
    if (MSG.want === want) MSG.want = null;
  }
  if (!view) return;
  flashSaved();
  if (MSG.want) return;   // (changed again since: that one's answer is the one to draw)
  if (msgBusy()) MSG.late = view;
  else msgDraw(view);
}

// To the nearest corner, edge or middle, if it's close; and the line that says so.
function msgSnap(home, at, f) {
  const [l, t] = home.all, spot = msgSpot(home, at), out = [...at];
  [["x", 0, l], ["y", 1, t]].forEach(([way, i, from]) => {
    const near = [0, 0.5, 1].find((v) => Math.abs(msgSpot(home, i ? [0, v] : [v, 0])[i] - spot[i]) * f < MSG_SNAP), guide = $(`msg-guide-${way}`);
    guide.hidden = near === undefined;
    if (near === undefined) return;
    out[i] = near;
    guide.style[i ? "top" : "left"] = `${Math.round((msgSpot(home, i ? [0, near] : [near, 0])[i] - from + near * home.note[i]) * f)}px`;
  });
  return out;
}

function messagesBind() {
  const scr = $("msg-scr"), note = $("msg-note"), bar = $("msg-size");
  $("msg-open-btn").addEventListener("click", () => showPage("messages"));
  $("msg-show").addEventListener("click", () => mutate((a) => a.popup_test()));
  $("msg-reset").addEventListener("click", () => msgSave({ screen: "", at: [], size: 100 }));
  $("msg-follow").addEventListener("click", () => {
    if (MSG.view) msgSave({ screen: $("msg-follow").classList.contains("on") ? msgHome(MSG.view).id : "" });
  });
  bar.addEventListener("input", () => { MSG.sizing = true; msgSizing(Number(bar.value)); });
  // Let go of. (Back where it started there's no "change" from the slider, so that isn't the only thing asked.)
  const sized = () => {
    if (!MSG.sizing) return;
    MSG.sizing = false;
    const view = MSG.late || MSG.view, size = Number(bar.value);
    if (view && size !== view.size) msgSave({ size });
    else if (view) msgDraw(view);
  };
  bar.addEventListener("change", sized);
  ["blur", "keyup"].forEach((what) => bar.addEventListener(what, () => setTimeout(sized, 0)));
  ["pointerup", "pointercancel"].forEach((what) => window.addEventListener(what, () => setTimeout(sized, 0)));

  const point = (e) => {   // (in real pixels of the screen)
    const box = scr.getBoundingClientRect(), f = msgScale(MSG.view), zoom = box.width / scr.offsetWidth || 1, [l, t] = msgHome(MSG.view).all;
    return [(e.clientX - box.left) / zoom / f + l, (e.clientY - box.top) / zoom / f + t];
  };
  note.addEventListener("pointerdown", (e) => {
    if (e.button || !MSG.view || !MSG.view.spot) return;
    const [x, y] = point(e), [left, top] = msgNow(MSG.view);
    MSG.drag = { dx: x - left, dy: y - top, x, y, at: null };
    note.setPointerCapture(e.pointerId);
    note.classList.remove("slide");
    note.classList.add("grab");
  });
  note.addEventListener("pointermove", (e) => {
    const drag = MSG.drag;
    if (!drag) return;
    const [x, y] = point(e), home = msgHome(MSG.view), f = msgScale(MSG.view);
    if (!drag.at && Math.hypot(x - drag.x, y - drag.y) * f < 3) return;   // (only a click)
    drag.at = msgSnap(home, msgAt(home, x - drag.dx, y - drag.dy), f);
    msgPlace(MSG.view, msgSpot(home, drag.at));
  });
  const done = (e) => {
    const drag = MSG.drag;
    if (!drag) return;
    MSG.drag = null;
    note.classList.remove("grab");
    $("msg-guide-x").hidden = $("msg-guide-y").hidden = true;
    if (e.type === "pointerup" && drag.at) msgSave({ at: drag.at });
    else msgDraw(MSG.late || MSG.view);
  };
  note.addEventListener("pointerup", done);
  note.addEventListener("pointercancel", done);
  note.addEventListener("keydown", (e) => {
    const step = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[e.key];
    if (!step || !MSG.view || !MSG.view.spot) return;
    e.preventDefault();
    // From where it is on the page, also when the app hasn't answered the last press yet.
    const home = msgHome(MSG.view), [x, y] = msgAt(home, ...msgNow(MSG.view));
    const at = [x + step[0] * 0.05, y + step[1] * 0.05].map((v) => Math.max(0, Math.min(1, v)));
    msgPlace(MSG.view, msgSpot(home, at));
    msgSave({ at }, MSG_KEY_MS);
  });
  window.addEventListener("resize", () => { if (MSG.view && !MSG.drag && $("view-messages").classList.contains("on")) msgDraw(MSG.view); });
}
