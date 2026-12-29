// GD Quiet page script: the snow. It falls behind the panels and piles up along the top of them. The mouse
// pushes it along like a shovel, over the edge and onto what's below. Settings > Winter limited: off, in winter
// (December to February) or always, and how much of it piles up.
//
// Hidden in it: hold the mouse button down on an empty spot, and the mouse is a snow blower. It throws
// the snow it picks up the way it's facing, which piles up where it lands. No snow in its way: nothing to throw.
//
// It only moves while GD Quiet is the window you're in, so it's never drawn while you play, and it holds
// still with less motion wanted. It never takes a click: both layers let the mouse through, and the blower
// only comes out where there's nothing to click.

const SNOW_COL = 4;          // a column of piled-up snow: this many px wide
const SNOW_FULL_S = 80;      // from nothing (GD Quiet just opened, or it was swept off) to full
const SNOW_PILES = { none: 0, little: 8, normal: 15, lots: 25 };   // how high it gets by itself (SNOW.high)
const SNOW_HEAP = 42;         // how high it can be heaped up, where nothing is in the way
const SNOW_STEEP = 3.4;       // a side steeper than this (px a column) slides down
const SNOW_REACH = 6;         // how far from the tip of the mouse it's pushed
const SNOW_HOLD_MS = 380;     // held this long: the snow blower
const SNOW_BITS = 420;        // no more than this many flying about
const SNOW_RUSH_S = 0.35;     // what was pushed over an edge is all on its way down this long after
const snowStill = window.matchMedia ? window.matchMedia("(prefers-reduced-motion: reduce)") : { matches: false };
const snowContrast = window.matchMedia ? window.matchMedia("(forced-colors: active)") : { matches: false };
const SNOW = { on: false, raf: 0, last: 0, w: 0, h: 0, flakes: [], bits: [], areas: [], path: [], lumps: null, high: SNOW_PILES.normal, depth: new Map(), looked: 0, grown: 0, fell: 0, mouse: null, held: null, blow: null, pace: 0, frames: 0, late: 0, smooth: 0, wait: 4 };

const snowWinter = (d) => [11, 0, 1].includes(d.getMonth());
const snowWanted = (cfg, now = new Date()) => cfg.snow === "always" || (cfg.snow !== "off" && snowWinter(now));
// White snow, a little blue in the shade at the bottom of it.
const snowColors = () => (document.documentElement.dataset.theme === "light"
  ? { flake: "#93aac4", top: "#ffffff", mid: "#eef3f8", low: "#c9d6e4", grain: "#a9bbcf", line: "#b9c8d8" }
  : { flake: "#e4ecf4", top: "#f6f9fc", mid: "#e2e9f1", low: "#b3c3d5", grain: "#9fb2c7", line: "" });

// The same drifts every time (0 to 1), others for each panel.
function snowBumps(x, seed) {
  return 0.5 + 0.26 * Math.sin(x * 0.021 + seed) + 0.16 * Math.sin(x * 0.053 + seed * 2.3) + 0.08 * Math.sin(x * 0.127 + seed * 5.1);
}

// Always the same number (0 to 1) for the same place: the grain in it.
const snowGrain = (n) => { const v = Math.sin(n * 127.1) * 43758.5; return v - Math.floor(v); };

// ---- where it can lie ----

// What's drawn as a box on the page (a panel, a card, a button), outermost ones only, and the texts,
// icons and lines between them. The flakes go behind all of it, and what's piled up stays under it.
// Looked up from what's on the page, so every tab has it, the add-ons' too. (roll: the list it scrolls in, if any.)
function snowFind(root, found = { boxes: [], bits: [] }, deep = 0, roll = null) {
  const bit = (r) => found.bits.push({ left: r.left, right: r.right, top: r.top, bottom: r.bottom, roll });
  for (const el of root.children) {
    if (found.boxes.length >= 60 || found.bits.length >= 160) break;
    const size = el.getBoundingClientRect();
    if (!size.width || !size.height || el.classList.contains("snow-piles")) continue;
    const css = getComputedStyle(el);
    if (css.position === "fixed" || css.visibility === "hidden") continue;
    const filled = !/^(transparent|rgba\(\d+, \d+, \d+, 0\))$/.test(css.backgroundColor) && !el.classList.contains("side-scroll");
    if (filled || css.backgroundImage !== "none" || (parseFloat(css.borderTopWidth) > 0 && parseFloat(css.borderLeftWidth) > 0)) {
      found.boxes.push([el, { left: size.left, right: size.right, top: size.top, bottom: size.bottom, roll }]);
      continue;
    }
    if (parseFloat(css.borderBottomWidth) > 0) bit({ left: size.left, right: size.right, top: size.bottom - 1, bottom: size.bottom });
    if (parseFloat(css.borderTopWidth) > 0) bit({ left: size.left, right: size.right, top: size.top, bottom: size.top + 1 });
    if (el.tagName === "svg" || el.tagName === "IMG" || el.tagName === "CANVAS") bit(size);
    else {
      el.childNodes.forEach((n) => {
        if (n.nodeType !== 3 || !n.data.trim()) return;
        const words = document.createRange();
        words.selectNodeContents(n);
        [...words.getClientRects()].forEach(bit);
      });
      if (deep < 7) snowFind(el, found, deep + 1, /auto|scroll/.test(css.overflowY) && el.scrollHeight > el.clientHeight + 1 ? el : roll);
    }
  }
  return found;
}

// The part of it that shows, if it's in a list that scrolls: null when it's scrolled out of it.
function snowSeen(o, list) {
  const y = Math.max(o.y, list.y), b = Math.min(o.y + o.h, list.y + list.h);
  return b > y ? { ...o, y, h: b - y } : null;
}

// How high it can get, for each column on top of a box: up to whatever is above that part of it.
function snowRoom(box, above) {
  const n = Math.max(4, Math.round(box.w / SNOW_COL) + 1), room = new Float32Array(n).fill(SNOW_HEAP), step = box.w / (n - 1);
  above.forEach((o) => {
    const gap = box.y - (o.y + o.h);
    if (o === box || gap < -3 || gap > SNOW_HEAP + 1 || o.x > box.x + box.w || o.x + o.w < box.x) return;
    for (let i = Math.max(0, Math.floor((o.x - 5 - box.x) / step)); i <= Math.min(n - 1, Math.ceil((o.x + o.w + 5 - box.x) / step)); i++) room[i] = Math.min(room[i], Math.max(0, gap - 1));
  });
  // (No walls beside a title: it slopes down to it.)
  for (let i = 1; i < n; i++) room[i] = Math.min(room[i], room[i - 1] + 1.1);
  for (let i = n - 2; i >= 0; i--) room[i] = Math.min(room[i], room[i + 1] + 1.1);
  return room;
}

// One of the two parts of the page with snow in it (the tabs' list, and the tab that's open).
function snowArea(host, root, name) {
  let layer = host.querySelector(":scope > .snow-piles");
  if (!layer) {
    layer = document.createElement("div");
    layer.className = "snow-piles";
    layer.setAttribute("aria-hidden", "true");
    host.appendChild(layer);
  }
  const at = layer.getBoundingClientRect(), k = at.width / layer.offsetWidth || 1;
  const place = (r) => ({ x: (r.left - at.left) / k, y: (r.top - at.top) / k, w: (r.right - r.left) / k, h: (r.bottom - r.top) / k, roll: r.roll, rolled: r.roll ? r.roll.scrollTop : 0 });
  const found = snowFind(root), bits = found.bits.map(place);
  const boxes = found.boxes.map(([el, r]) => ({ el, ...place(r) }));
  const spots = [], seen = [...boxes, ...bits].map((o) => (o.roll ? snowSeen(o, place(o.roll.getBoundingClientRect())) : o)).filter(Boolean);
  boxes.forEach((b, i) => {
    if (b.w < 130 || b.h < 34 || b.roll) return;   // (in a list that scrolls, it would stay behind)
    const room = snowRoom(b, seen);
    if (Math.max(...room) >= 3) spots.push(snowSpot(`${name}:${b.el.id || i}`, b, room));
  });
  layer.replaceChildren(...spots.map((s) => s.canvas));
  return { host, layer, boxes: [...boxes, ...bits], spots, k };
}

function snowSpot(key, box, room) {
  const n = room.length, seed = [...key].reduce((a, c) => (a * 31 + c.charCodeAt(0)) % 997, 7);
  const full = room.map((most, i) => {
    const end = Math.min(1, Math.min(i, n - 1 - i) * SNOW_COL / 18);   // (round towards the corners, so it stands on the box)
    return Math.min(most, SNOW.high) * (0.6 + 0.38 * snowBumps(i * SNOW_COL, seed) + 0.05 * (snowGrain(seed + i) - 0.5)) * Math.sqrt(1 - (1 - end) ** 2);
  });
  for (let i = 1; i < n; i++) full[i] = Math.min(full[i], full[i - 1] + SNOW_STEEP);
  for (let i = n - 2; i >= 0; i--) full[i] = Math.min(full[i], full[i + 1] + SNOW_STEEP);
  const old = SNOW.depth.get(key);
  // (Another size: what was swept off stays swept off, at the same part of it.)
  const left = (i) => { const j = Math.round(i / (n - 1) * (old.h.length - 1)); return old.full[j] > 0.1 ? old.h[j] / old.full[j] : 1; };
  // (Nothing lies there as GD Quiet opens. A tab opened later has what fell since.)
  const pile = { h: full.map((f, i) => Math.min(room[i], old ? f * left(i) : Math.min(f, SNOW.fell))), full, room };
  SNOW.depth.set(key, pile);
  const canvas = document.createElement("canvas"), dpr = Math.min(2, window.devicePixelRatio || 1) * uiZoom(), top = SNOW_HEAP + 2;
  canvas.width = Math.ceil(box.w * dpr);
  canvas.height = Math.ceil(top * dpr);
  // (It ends right where the box begins: none of it is ever over what it lies on.)
  canvas.style.cssText = `left:${box.x}px;top:${box.y - top}px;width:${box.w}px;height:${top}px`;
  const spot = { ...box, pile, canvas, dpr, top };
  snowPile(spot);
  return spot;
}

function snowPile(spot) {
  const ctx = spot.canvas.getContext && spot.canvas.getContext("2d");
  if (!ctx) return;
  const { h } = spot.pile, n = h.length, base = spot.top, step = spot.w / (n - 1), colors = snowColors();
  ctx.setTransform(spot.dpr, 0, 0, spot.dpr, 0, 0);
  ctx.clearRect(0, 0, spot.w, base);
  const outline = (from, to) => {
    ctx.beginPath();
    ctx.moveTo(from * step, base);
    for (let j = from; j < to; j++) ctx.quadraticCurveTo(j * step, base - h[j], (j + 0.5) * step, base - (h[j] + h[j + 1]) / 2);
    ctx.quadraticCurveTo(to * step, base - h[to], to * step, base);
  };
  const shade = ctx.createLinearGradient(0, base, 0, base - SNOW_PILES.normal * 0.8);
  shade.addColorStop(0, colors.low);
  shade.addColorStop(0.45, colors.mid);
  shade.addColorStop(1, colors.top);
  for (let i = 0; i < n; i++) {
    if (h[i] < 0.6) continue;
    let end = i;
    while (end + 1 < n && h[end + 1] >= 0.6) end += 1;
    outline(i, end);
    ctx.fillStyle = shade;
    ctx.fill();
    if (colors.line) {   // (white on a light page)
      ctx.strokeStyle = colors.line;
      ctx.lineWidth = 0.6;
      ctx.stroke();
    }
    ctx.fillStyle = colors.grain;
    for (let j = i + 1; j < end; j++) {
      const up = 1 + snowGrain(j * 3.7 + spot.y) * (h[j] - 2.5);
      if (up < 1 || h[j] < 3.5) continue;
      ctx.globalAlpha = 0.15 + 0.3 * snowGrain(j * 9.1 + spot.y);
      ctx.fillRect((j + snowGrain(j * 5.3) - 0.5) * step, base - up, 0.9, 0.9);
    }
    ctx.globalAlpha = 1;
    i = end;
  }
}

// Too steep: it slides down to the side, until it lies. (Never up against a title: there's no room there.)
function snowSlide({ h, room }, times) {
  let moved = false;
  for (let n = 0; n < times; n++) {
    for (let i = 1; i < h.length; i++) {
      const over = h[i] - h[i - 1], more = Math.abs(over) - SNOW_STEEP;
      if (more <= 0.05) continue;
      const [from, to] = over > 0 ? [i, i - 1] : [i - 1, i], goes = Math.min(more * 0.4, Math.max(0, room[to] - h[to]));
      h[from] -= goes;
      h[to] += goes;
      if (goes > 0.02) moved = true;
    }
  }
  return moved;
}

function snowClear() {
  SNOW.areas.forEach((a) => a.layer.replaceChildren());
  SNOW.areas = [];
}

// The page as it is now: only looked at again when something on it moved.
function snowLook(force) {
  if (!SNOW.on) return;
  const view = document.querySelector("section.view.on"), scroll = document.querySelector(".main-scroll"), side = document.querySelector(".sidebar");
  if (!view || !scroll || !side) return;
  const root = document.documentElement;
  const sig = [view.id, view.offsetHeight, view.offsetTop, scroll.clientWidth, side.clientHeight, side.querySelector(".side-scroll").clientHeight, side.querySelector(".side-scroll").scrollTop, root.dataset.theme, uiZoom()].join();
  const now = performance.now();
  // (A page that keeps growing or shrinking: twice a second is enough.)
  if (!force && (sig === SNOW.sig ? now - SNOW.looked < 8000 : view.id === SNOW.view && now - SNOW.looked < 400)) return;
  SNOW.view = view.id;
  SNOW.sig = sig;
  SNOW.looked = now;
  // (GD Replay has a snow of its own.)
  if (view.id === "view-replay") { snowClear(); snowBlowEnd(); }
  else SNOW.areas = [snowArea(side, side, "side"), snowArea(scroll, scroll.querySelector("main"), view.id)];
}

// ---- falling ----

function snowSize() {
  const c = $("snow"), r = c.getBoundingClientRect(), dpr = Math.min(1.5, window.devicePixelRatio || 1);
  if (SNOW.w === r.width && SNOW.h === r.height) return;
  SNOW.w = r.width;
  SNOW.h = r.height;
  SNOW.dpr = dpr;
  c.width = Math.round(r.width * dpr);
  c.height = Math.round(r.height * dpr);
  const n = Math.min(120, Math.round(r.width * r.height / 8500));
  while (SNOW.flakes.length < n) SNOW.flakes.push(snowFlake(true));
  SNOW.flakes.length = n;
}

function snowFlake(anywhere) {
  const near = Math.random();   // (nearer: bigger, faster and brighter)
  return { x: Math.random() * SNOW.w, y: anywhere ? Math.random() * SNOW.h : -6, r: 0.8 + near * 1.5, fall: 13 + near * 24, sway: 5 + Math.random() * 9, turn: Math.random() * 6.3, near, lands: Math.random() < 0.35 };
}

function snowFrame(now) {
  SNOW.raf = 0;
  if (!SNOW.on || pageHidden() || !document.hasFocus()) {
    SNOW.last = 0;
    SNOW.path = [];
    if (SNOW.on && SNOW.bits.length) { SNOW.bits = []; snowFall(0, now / 1000); }   // (nothing is left hanging in the air)
    return;
  }
  const gap = now - SNOW.last;
  // (While something moves in it, as smooth as the screen. Only flakes: half of that does.)
  const busy = !SNOW.pace && (SNOW.path.length || SNOW.bits.length || SNOW.blow || SNOW.busy);
  if (SNOW.last && gap < (busy ? 12 : 30)) { SNOW.raf = requestAnimationFrame(snowFrame); return; }
  const dt = SNOW.last ? Math.min(0.06, gap / 1000) : 0;
  if (SNOW.last) snowPace(gap);
  SNOW.last = now;
  snowSize();
  snowLook(false);
  if (now - SNOW.grown > 500) snowGrow(now);
  snowShovel();
  snowFall(dt, now / 1000);
  SNOW.raf = requestAnimationFrame(snowFrame);
}

// A slower PC: half the flakes, then none of them (what's piled up stays, it costs nothing). They come back
// once it's been smooth for a while, and each time that turns out too much, it waits twice as long.
function snowPace(gap) {
  SNOW.frames += 1;
  if (gap > 60) SNOW.late += 1;
  if (SNOW.frames < 90) return;
  if (SNOW.late > 30) {
    SNOW.smooth = 0;
    if (SNOW.pace < 2) { SNOW.pace += 1; SNOW.wait = Math.min(64, SNOW.wait * 2); }
  } else if (SNOW.pace && SNOW.late < 5 && ++SNOW.smooth >= SNOW.wait) {
    SNOW.pace -= 1;
    SNOW.smooth = 0;
  }
  SNOW.frames = SNOW.late = 0;
}

function snowFall(dt, t) {
  const c = $("snow"), ctx = c.getContext && c.getContext("2d");
  if (!ctx) return;
  ctx.setTransform(SNOW.dpr, 0, 0, SNOW.dpr, 0, 0);
  ctx.clearRect(0, 0, SNOW.w, SNOW.h);
  if (!SNOW.areas.length) return;
  const top = c.getBoundingClientRect().top;
  // Every box as it is on the screen right now (the page scrolls under the snow).
  const boxes = [], spots = [];
  SNOW.areas.forEach((a) => {
    const at = a.layer.getBoundingClientRect(), host = a.host.getBoundingClientRect();
    const to = (b) => ({ l: at.left + b.x * a.k, t: at.top + b.y * a.k - top, r: at.left + (b.x + b.w) * a.k, b: at.top + (b.y + b.h) * a.k - top, left: host.left, right: host.right, spot: b, k: a.k });
    a.boxes.forEach((b) => {
      const box = to(b);
      if (b.roll) {   // (where it's been scrolled to since, and only what shows of it)
        const list = b.roll.getBoundingClientRect(), by = (b.rolled - b.roll.scrollTop) * a.k;
        box.t = Math.max(box.t + by, list.top - top);
        box.b = Math.min(box.b + by, list.bottom - top);
      }
      boxes.push(box);
    });
    a.spots.forEach((s) => spots.push(to(s)));
  });
  const side = SNOW.areas[0].host.getBoundingClientRect().right;
  ctx.fillStyle = snowColors().flake;
  SNOW.flakes.forEach((f, i) => {
    if (SNOW.pace > 1 || (SNOW.pace && i % 2)) return;
    const before = f.y;
    f.y += f.fall * dt;
    f.x += Math.sin(t * 0.7 + f.turn) * f.sway * dt;
    const on = f.lands && SNOW.high && spots.find((s) => before <= s.t && f.y > s.t - 2 && f.x > s.l && f.x < s.r);
    if (on) snowLand(on, f.x, 1.2);
    if (on || f.y > SNOW.h + 4) { Object.assign(f, snowFlake(false)); return; }
    if (boxes.some((b) => f.x > b.l - 1 && f.x < b.r + 1 && f.y > b.t && f.y < b.b)) return;   // (behind it)
    ctx.globalAlpha = (0.22 + f.near * 0.4) * (f.x < side ? 0.55 : 1);
    ctx.beginPath();
    ctx.arc(f.x, f.y, f.r, 0, 6.3);
    ctx.fill();
  });
  snowBitsMove(ctx, dt, spots);
  if (SNOW.blow) snowBlower(ctx, dt, t, top, spots);
  // Where some landed or was pushed: it slides until it lies, and what's heaped up at an end goes over the edge.
  const light = document.documentElement.dataset.theme === "light";
  SNOW.busy = false;
  spots.forEach((s) => {
    if (s.spot.loose) {
      snowCorners(s.spot);
      s.spot.loose = snowSlide(s.spot.pile, Math.max(1, Math.min(6, Math.round(dt * 110))));
      snowPile(s.spot);
      SNOW.busy = true;
    }
    if (s.spot.pour) { snowPour(ctx, dt, s); SNOW.busy = SNOW.busy || Object.keys(s.spot.pour).length > 0; }
  });
}

// What flies about: powder, that hangs in the air for a moment, and lumps with snow in them, that land on what's below.
function snowBitsMove(ctx, dt, spots) {
  const light = document.documentElement.dataset.theme === "light", lumps = snowLumps(light), dust = [];
  ctx.fillStyle = light ? "#a9bdd3" : "#eef3f8";
  SNOW.bits = SNOW.bits.filter((p) => {
    const before = p.y;
    p.left -= dt;
    if (p.on) {   // (still on its way down the slope, to the edge)
      const s = spots.find((one) => one.spot === p.on), edge = s && (p.way > 0 ? s.r : s.l);
      p.vx += p.way * 170 * dt;
      p.x += p.vx * dt;
      if (s && (edge - p.x) * p.way > 0) { p.y = s.t - snowHeight(s, p.x) * p.deep; snowBitDraw(ctx, dt, p, lumps); return true; }
      p.y = s ? s.t - Math.min(5, snowHeight(s, edge)) * p.deep : p.y;
      p.vy = 10 + Math.random() * 25;
      p.on = null;
    }
    p.vy = p.snow ? Math.min(760, p.vy + 760 * dt) : p.vy * Math.max(0, 1 - 3.2 * dt) + 60 * dt;
    p.vx *= Math.max(0, 1 - (p.snow ? 0.5 : 3.2) * dt);
    p.x += p.vx * dt;
    p.y += p.vy * dt;
    if (p.left <= 0 || p.y > SNOW.h + 8 || p.x < -20 || p.x > SNOW.w + 20) return false;
    if (p.snow && p.vy > 0) {
      const on = spots.find((s) => p.x > s.l && p.x < s.r && before <= s.t + 1 && p.y >= s.t - snowHeight(s, p.x));
      if (on) {   // (it breaks where it lands)
        snowLand(on, p.x, p.snow);
        if (p.r > 2) for (let i = 0; i < 3; i++) dust.push([p.x, p.y - 1, (i - 1) * 40 + (Math.random() - 0.5) * 50 + p.vx * 0.2, -25 - Math.random() * 45]);
        return false;
      }
    }
    if (p.puff) {
      p.left -= dt * 0.4;
      p.r += 22 * dt;
      if (lumps && p.left > 0) {
        ctx.globalAlpha = p.puff * 0.2 * p.left;
        ctx.drawImage(SNOW.lumps.puff, p.x - p.r, p.y - p.r, p.r * 2, p.r * 2);
      }
      return true;
    }
    if (p.r > 2.4 && p.vy > 120 && Math.random() < 5 * dt) dust.push([p.x, p.y - p.r, p.vx * 0.4, p.vy * 0.3]);   // (powder comes off it on the way)
    snowBitDraw(ctx, dt, p, lumps);
    return true;
  });
  dust.forEach(([x, y, vx, vy]) => snowBit(x, y, vx, vy, 0));
  ctx.globalAlpha = 1;
}

function snowBitDraw(ctx, dt, p, lumps) {
  ctx.globalAlpha = p.snow ? 1 : Math.min(0.55, p.left);
  if (p.snow && p.r > 1.5 && lumps) {
    const size = p.r * 2.7;
    p.turn += p.spin * dt;
    ctx.save();
    ctx.translate(p.x, p.y);
    ctx.rotate(p.turn);
    ctx.drawImage(lumps[p.kind], -size / 2, -size / 2, size, size);
    ctx.restore();
    return;
  }
  ctx.beginPath();
  ctx.arc(p.x, p.y, p.r, 0, 6.3);
  ctx.fill();
}

// A few lumps of snow, none of them round, lit from above. Drawn once for each theme.
function snowLumps(light) {
  if (SNOW.lumps && SNOW.lumps.light === light) return SNOW.lumps.all;
  const colors = snowColors(), all = [0, 1, 2, 3].map((k) => {
    const c = document.createElement("canvas");
    c.width = c.height = 40;
    const g = c.getContext && c.getContext("2d");
    if (!g) return null;
    const blobs = [0, 1, 2, 3, 4].map((i) => {
      const at = i * 1.26 + snowGrain(k * 7 + i) * 0.9, out = i ? 3.5 + snowGrain(k * 3 + i * 5) * 3 : 0;
      return [20 + Math.cos(at) * out, 20 + Math.sin(at) * out, i ? 6.5 + snowGrain(k + i * 11) * 3 : 10];
    });
    const paint = (color, more, dy) => {
      g.fillStyle = color;
      blobs.forEach(([x, y, r]) => { g.beginPath(); g.arc(x, y + dy, Math.max(1, r + more), 0, 6.3); g.fill(); });
    };
    if (colors.line) paint(colors.line, 1.6, 0);
    paint(colors.low, 0, 0);
    paint(colors.mid, -1.2, -1);
    paint(colors.top, -3, -2.2);
    return c;
  });
  const puff = document.createElement("canvas"), g = puff.getContext && puff.getContext("2d");
  puff.width = puff.height = 40;
  if (g) {
    const soft = g.createRadialGradient(20, 20, 0, 20, 20, 20), of = light ? "120,146,176" : "238,243,248";
    [[0, 0.9], [0.45, 0.45], [1, 0]].forEach(([at, a]) => soft.addColorStop(at, `rgba(${of},${a})`));
    g.fillStyle = soft;
    g.fillRect(0, 0, 40, 40);
  }
  SNOW.lumps = { light, puff, all: all.every(Boolean) ? all : null };
  return SNOW.lumps.all;
}

const snowAt = (s, x) => Math.max(0, Math.min(s.spot.pile.h.length - 1, Math.round((x - s.l) / (s.r - s.l) * (s.spot.pile.h.length - 1))));
const snowHeight = (s, x) => s.spot.pile.h[snowAt(s, x)] * s.k;

function snowLand(s, x, snow) {
  const { h, room } = s.spot.pile, i = snowAt(s, x);
  const wide = 2 + Math.min(14, Math.round(snow));   // (a lump breaks up where it lands: no little hill for each)
  for (let d = -wide; d <= wide; d++) {
    if (h[i + d] !== undefined) h[i + d] = Math.min(Math.max(h[i + d], room[i + d]), h[i + d] + snow * (wide + 1 - Math.abs(d)) / (wide + 1) ** 2);
  }
  s.spot.loose = true;
}

function snowBit(x, y, vx, vy, snow, r) {
  if (SNOW.bits.length >= SNOW_BITS) {   // (a lump goes before powder)
    const powder = snow ? SNOW.bits.findIndex((p) => !p.snow) : -1;
    if (powder < 0) return false;
    SNOW.bits.splice(powder, 1);
  }
  SNOW.bits.push({ x, y, vx, vy, snow, r: r || (snow ? Math.min(4.2, 0.8 + Math.sqrt(snow) * (0.75 + Math.random() * 0.4)) : 0.6 + Math.random() * 1.2), left: snow ? 6 : 0.45 + Math.random() * 0.5,
    kind: Math.floor(Math.random() * 4), turn: Math.random() * 6.3, spin: (Math.random() - 0.5) * 9 });
  return true;
}

// Snow as fine as dust: a soft cloud of it that gets bigger and is gone.
function snowPuff(x, y, vx, vy, r) {
  if (SNOW.bits.length < SNOW_BITS * 0.7) SNOW.bits.push({ x, y, vx, vy, snow: 0, r, puff: 0.5 + Math.random() * 0.4, left: 0.9, spin: 0, turn: 0, kind: 0 });
}

// How high it can be `d` columns from the end of a box: it slopes down to it. (What's above that goes over the edge.)
const snowLip = (d) => 3.5 + d * SNOW_STEEP * 0.9;

// Heaped up at an end of it: over the edge with it.
function snowCorners(spot) {
  const { h } = spot.pile, last = h.length - 1;
  [[0, 1], [last, -1]].forEach(([end, inside]) => {
    for (let d = 0; d < 12 && d * 2 < last; d++) {
      const i = end + d * inside, over = h[i] - snowLip(d);
      if (over < 0.3) continue;
      h[i] -= over * 0.45;
      snowOff(spot, -inside, over * 0.45, -inside * 20);
    }
  });
}

// So much snow goes over the left (-1) or right (1) end of a box, at that speed: it doesn't drop all at once,
// it hangs over the edge and comes off in lumps (snowPour).
function snowOff(spot, way, snow, speed) {
  if (snowStill.matches || snow <= 0) return;
  const edge = ((spot.pour ||= {})[way] ||= { snow: 0, speed: 0, out: 0 }), all = edge.snow + snow;
  edge.speed = (edge.speed * edge.snow + Math.max(0, speed * way) * snow) / all;
  edge.snow = all;
  edge.since = 0;   // (seconds since some was added)
}

function snowPour(ctx, dt, s) {
  const { spot, k } = s, { h } = spot.pile, colors = snowColors();
  [-1, 1].forEach((way) => {
    const edge = spot.pour && spot.pour[way];
    if (!edge) return;
    const x = way > 0 ? s.r : s.l, high = Math.max(2.5, (way > 0 ? h[h.length - 2] : h[1]) * k);
    // More of it when more is waiting. A lump breaks loose once there's enough for one, big ones among small ones:
    // up on the slope, so it slides down that and over the edge (snowBitsMove), and nothing starts at the edge itself.
    // It's all gone right after the push that brought it: a lot of it comes off in a rush, with more snow in each lump.
    edge.since += dt;
    edge.due = edge.since > SNOW_RUSH_S ? edge.snow : (edge.due || 0) + Math.max(16, edge.snow * 9) * dt;
    const each = Math.max(1, edge.due / 9);   // (no more than about nine lumps a frame)
    while (edge.snow > 0 && edge.due > 0) {
      const big = Math.min(edge.snow, each * (0.3 + Math.random() ** 3 * 2.8)), fast = Math.min(230, edge.speed * 0.5) * Math.random();
      if (!snowBit(x - way * Math.random() * 20 * k, s.t, way * (12 + Math.random() * 38 + fast), 0, big)) break;
      Object.assign(SNOW.bits[SNOW.bits.length - 1], { on: spot, way, deep: 0.35 + Math.random() * 0.75 });
      if (Math.random() < 0.3) snowBit(x + way * (Math.random() * 14 - 5), s.t - Math.random() * high, way * (14 + Math.random() * 46), 10 * Math.random(), 0);
      edge.due -= big;
      edge.snow -= big;
    }
    if (edge.snow <= 0.001) { edge.snow = 0; edge.due = 0; }
    // The pile itself bends over the edge there: it goes on from its own slope, and its end is never straight.
    edge.out += (Math.min(9, 1.6 * Math.sqrt(edge.snow)) * k - edge.out) * Math.min(1, 14 * dt);
    if (edge.out < 0.4 && !edge.snow) { delete spot.pour[way]; return; }
    const out = edge.out, back = 14 * k, up = snowHeight(s, x - way * back), end = Math.max(2, snowHeight(s, x - way * 2)), wave = Math.sin(SNOW.last / 90) * 0.12;
    const top = () => {
      ctx.beginPath();
      ctx.moveTo(x - way * back, s.t - up);
      ctx.quadraticCurveTo(x - way * back * 0.4, s.t - (up + end) / 2 - out * 0.25, x + way * out * 0.45, s.t - end * 0.55);
      ctx.quadraticCurveTo(x + way * out * (1.15 + wave), s.t + out * 0.1, x + way * out * 0.95, s.t + out * (0.75 + wave));
    };
    top();
    ctx.quadraticCurveTo(x + way * out * 0.5, s.t + out * (0.95 - wave), x + way * out * 0.28, s.t + out * 0.4);
    ctx.quadraticCurveTo(x + way * out * 0.1, s.t, x - way * back, s.t);
    ctx.closePath();
    const shade = ctx.createLinearGradient(0, s.t, 0, s.t - SNOW_PILES.normal * 0.8 * k);   // (as the pile's)
    if (shade && shade.addColorStop) {
      shade.addColorStop(0, colors.low);
      shade.addColorStop(0.45, colors.mid);
      shade.addColorStop(1, colors.top);
      ctx.fillStyle = shade;
    }
    ctx.fill();
    if (colors.line) {   // (white on a light page)
      top();
      ctx.strokeStyle = colors.line;
      ctx.lineWidth = 0.6;
      ctx.stroke();
    }
  });
}

// It piles up again bit by bit, where it was swept off too.
function snowGrow(now) {
  const s = SNOW.grown ? Math.min(2, (now - SNOW.grown) / 1000) : 0;
  SNOW.grown = now;
  SNOW.fell += SNOW.high / SNOW_FULL_S * s;
  SNOW.areas.forEach((a) => a.spots.forEach((spot) => {
    const { h, full } = spot.pile;
    if (h.every((v, i) => Math.abs(v - full[i]) < 0.02)) return;
    // (What's heaped up settles, slowly.)
    for (let i = 0; i < h.length; i++) h[i] = h[i] > full[i] ? Math.max(full[i], h[i] - 0.14 * s) : Math.min(full[i], h[i] + SNOW.high / SNOW_FULL_S * s);
    snowPile(spot);
  }));
}

// ---- the mouse: a shovel ----

// Where the mouse has been since the last frame: all of it, so a quick move sweeps as much as a slow one.
function snowSweep(e) {
  if (SNOW.held && Math.hypot(e.clientX - SNOW.held.x, e.clientY - SNOW.held.y) > 7) snowLetGo();   // (selecting text, say)
  if (SNOW.blow && e.buttons === 0) snowBlowEnd();   // (let go of where the page couldn't see it)
  const all = (e.getCoalescedEvents && e.getCoalescedEvents()) || [];
  const been = (all.length ? all : [e]).map((p) => ({ x: p.clientX, y: p.clientY, t: p.timeStamp }));
  if (!SNOW.on || !SNOW.areas.length || !document.hasFocus() || SNOW.blow) {
    const at = SNOW.mouse || been[0], dx = e.clientX - at.x;
    if (SNOW.blow) Object.assign(SNOW.blow, { x: e.clientX, y: e.clientY }, Math.abs(dx) > 1.5 ? { way: Math.sign(dx) } : {});
    SNOW.mouse = been[been.length - 1];
    SNOW.path = [];
    return;
  }
  SNOW.path.push(...been);
  if (SNOW.path.length > 400) SNOW.path.splice(0, SNOW.path.length - 400);
  if (snowStill.matches) snowShovel(); else snowStart();
}

function snowShovel() {
  const path = SNOW.path;
  if (!path.length) return;
  SNOW.path = [];
  const start = SNOW.mouse && path[0].t - SNOW.mouse.t < 120 ? SNOW.mouse : path[0], end = SNOW.mouse = path[path.length - 1];
  const long = path.reduce((sum, p, i) => sum + Math.hypot(p.x - (path[i - 1] || start).x, p.y - (path[i - 1] || start).y), 0);
  const speed = Math.min(4000, long / Math.max(0.008, (end.t - start.t) / 1000));   // px a second
  const step = Math.max(3, long / 400), fast = snowStill.matches ? 0 : Math.max(0, Math.min(0.36, (speed - 450) / 3200));
  const top = $("snow").getBoundingClientRect().top;
  SNOW.areas.forEach((a) => {
    const at = a.layer.getBoundingClientRect(), host = a.host.getBoundingClientRect();
    if (Math.max(start.x, ...path.map((p) => p.x)) < host.left || Math.min(start.x, ...path.map((p) => p.x)) > host.right) return;
    a.spots.forEach((spot) => {
      const off = { [-1]: 0, 1: 0 }, been = [], last = spot.pile.h.length - 1;
      let moved = 0, spray = 0, way = 0, from = start;
      path.forEach((p) => {
        const dx = p.x - from.x, dy = p.y - from.y, steps = Math.max(1, Math.ceil(Math.hypot(dx, dy) / step));
        for (let n = 1; n <= steps; n++) {
          const sx = from.x + dx * n / steps, mx = (sx - at.left) / a.k - spot.x, my = (from.y + dy * n / steps - at.top) / a.k - spot.y;
          if (sx < host.left || sx > host.right || my > 3 || my < -SNOW_HEAP - 2 || mx < -SNOW_REACH || mx > spot.w + SNOW_REACH) continue;
          if (my < -spot.pile.h[Math.max(0, Math.min(last, Math.round(mx / spot.w * last)))] - 2) continue;
          const did = snowPush(spot, mx, Math.abs(dx) < 0.5 ? 0 : Math.sign(dx), fast);
          moved += did.moved;
          spray += did.spray;
          off[-1] += did.left;
          off[1] += did.right;
          if (did.moved > 0.2) { been.push(mx); way = Math.sign(dx) || way; }
        }
        from = p;
      });
      if (moved <= 0) return;
      spot.loose = true;
      if (snowStill.matches) {   // (no falling then: it just lies where it was pushed)
        snowSlide(spot.pile, 12);
        snowPile(spot);
        return;
      }
      snowOff(spot, -1, off[-1], way * speed);
      snowOff(spot, 1, off[1], way * speed);
      if (!been.length) return;
      const some = () => at.left + (spot.x + been[Math.floor(Math.random() * been.length)]) * a.k, y = at.top + spot.y * a.k - top;
      // A quick push throws some of it ahead, low over the panel.
      for (let left = spray, n = Math.min(34, Math.ceil(spray / 1.1)), i = 0; i < n; i++) {
        const part = Math.min(left, i === n - 1 ? left : spray / n * (0.3 + 2.1 * Math.random() ** 2.4));   // (mostly grains, a few lumps)
        if (!snowBit(some() + way * 6, y - 1 - Math.random() * 11, way * Math.min(520, speed * (0.08 + Math.random() * 0.36)), -10 - Math.random() ** 2 * Math.min(170, speed * 0.09), part)) {
          const more = { [-1]: 0, 1: 0 };   // (too much in the air already: it stays down)
          snowPut(spot, been[been.length - 1], way || 1, left, more);
          [-1, 1].forEach((side) => snowOff(spot, side, more[side], 0));
          break;
        }
        left -= part;
      }
      for (let n = Math.min(6, Math.ceil(moved / 12)); n > 0; n--) {
        snowBit(some() + way * 5, y - 3 - Math.random() * 8, way * Math.min(260, speed * 0.3) * Math.random() + (Math.random() - 0.5) * 60, -20 - Math.random() * 70, 0);
      }
      if (fast > 0.05) for (let n = Math.min(3, Math.ceil(spray / 6)); n > 0; n--) snowPuff(some() + way * 8, y - 4 - Math.random() * 5, way * Math.min(300, speed * 0.16) * (0.5 + Math.random()), -14 - Math.random() * 22, 4 + Math.random() * 5);
    });
  });
}

// What's at the mouse goes in front of it (way: -1 left, 1 right, 0 to both sides), in a heap that gets longer
// where it can't get higher, and over the end of the box. `fast`: that part of it is thrown ahead instead (spray).
// None of it is lost on the way.
function snowPush(spot, mx, way, fast = 0) {
  const { h } = spot.pile, last = h.length - 1, step = spot.w / last, did = { moved: 0, left: 0, right: 0, spray: 0 };
  let got = 0;
  for (let i = Math.max(0, Math.floor((mx - SNOW_REACH) / step)); i <= Math.min(last, Math.ceil((mx + SNOW_REACH) / step)); i++) {
    const near = 1 - Math.abs(i * step - mx) / SNOW_REACH;
    if (near <= 0) continue;
    const goes = h[i] * Math.min(1, near * 2.2);
    h[i] -= goes;
    got += goes;
  }
  did.moved = got;
  // (Crumbs that slid back behind the mouse go along with the rest.)
  for (let d = 0, i = Math.round(mx / step) - way; way && got > 0 && d < 5; d++, i -= way) {
    if (!(h[i] < 4)) break;
    got += h[i];
    h[i] = 0;
  }
  did.spray = way ? got * fast : 0;
  const off = { [-1]: 0, 1: 0 };
  (way ? [way] : [-1, 1]).forEach((side) => snowPut(spot, mx, side, (got - did.spray) / (way ? 1 : 2), off));
  did.left = off[-1];
  did.right = off[1];
  return did;
}

// Put down just past the mouse, as a soft bump and not a block, wider the more it is. off: what went over an end.
function snowPut(spot, mx, side, snow, off) {
  if (snow <= 0) return;
  const { h, room } = spot.pile, last = h.length - 1, step = spot.w / last, fits = (i) => Math.max(0, Math.min(room[i], snowLip(Math.min(i, last - i))) - h[i]);
  const wide = 5 + Math.sqrt(snow * step), middle = mx + side * (SNOW_REACH + 1 + wide * 0.9), first = Math.round((mx + side * (SNOW_REACH + 1)) / step), parts = [];
  let all = 0, rest = 0;
  for (let i = first, n = Math.ceil(wide * 3 / step) + 2; n > 0; n--, i += side) {
    const part = Math.exp(-(((i * step - middle) / wide) ** 2));
    parts.push([i, part]);
    all += part;
  }
  parts.forEach(([i, part]) => {
    const here = snow * part / all;
    if (i < 0 || i > last) {
      if ((side < 0) === (i < 0)) off[side] += here; else rest += here;   // (the mouse is just outside of it, coming in)
      return;
    }
    const goes = Math.min(here, fits(i));
    h[i] += goes;
    rest += here - goes;
  });
  // (No room there: further on, and over the end.)
  for (let i = Math.max(0, Math.min(last, first)); rest > 0; i += side) {
    if (i < 0 || i > last) { off[side] += rest; break; }
    const goes = Math.min(rest, fits(i), 2 + rest * 0.3);
    h[i] += goes;
    rest -= goes;
  }
}

// ---- hidden: the snow blower ----

// Only where there's nothing to click, drag or type in, and no window is open over the page.
const SNOW_NOT_ON = "button,a,input,select,textarea,label,summary,canvas,iframe,[role],[tabindex],[draggable],[contenteditable],[data-page],.titlebar,.inbox,.modal-scrim,.ctx-menu,.undo-toast";

// Its scrollbar, or a word in it: those are for scrolling and for selecting.
function snowOnBar(on, x, y) {
  for (let el = on; el; el = el.parentElement) {
    const down = el.scrollHeight > el.clientHeight + 1, over = el.scrollWidth > el.clientWidth + 1;
    if (!el.clientWidth || !(down || over) || !/auto|scroll/.test(getComputedStyle(el).overflow)) continue;
    // (Windows can draw it over the page too, with no room of its own: then it's the last bit of it.)
    const r = el.getBoundingClientRect(), k = r.width / el.offsetWidth;
    if (down && x > r.left + (el.clientLeft + Math.min(el.clientWidth, el.offsetWidth - 16)) * k) return true;
    if (over && y > r.top + (el.clientTop + Math.min(el.clientHeight, el.offsetHeight - 16)) * k) return true;
  }
  return false;
}

function snowOnText(el, x, y) {
  return [...el.childNodes].some((n) => {
    if (n.nodeType !== 3 || !n.data.trim()) return false;
    const words = document.createRange();
    words.selectNodeContents(n);
    return [...words.getClientRects()].some((r) => x > r.left - 4 && x < r.right + 4 && y > r.top - 2 && y < r.bottom + 2);
  });
}

function snowPress(e) {
  snowLetGo();
  const on = e.target && e.target.closest ? e.target : null;
  if (e.button !== 0 || !SNOW.on || !SNOW.areas.length || snowStill.matches || !on || on.closest(SNOW_NOT_ON)) return;
  // (Any other cursor says it does something: a hand to drag it with, say.)
  if (!["", "auto", "default", "text"].includes(getComputedStyle(on).cursor) || snowOnBar(on, e.clientX, e.clientY) || snowOnText(on, e.clientX, e.clientY)) return;
  SNOW.held = { x: e.clientX, y: e.clientY, timer: setTimeout(snowBlowStart, SNOW_HOLD_MS) };
}

function snowLetGo() {
  if (SNOW.held) clearTimeout(SNOW.held.timer);
  SNOW.held = null;
}

function snowBlowStart() {
  const { x, y } = SNOW.held;
  snowLetGo();
  if (!SNOW.on || !SNOW.areas.length) return;
  SNOW.blow = { x, y, way: x > SNOW.w * 0.62 ? -1 : 1, since: performance.now(), eaten: 0 };
  document.documentElement.classList.add("snow-blowing");   // (no arrow, and no text gets selected)
  const picked = window.getSelection && window.getSelection();
  if (picked) picked.removeAllRanges();
  snowStart();
}

function snowBlowEnd() {
  snowLetGo();
  if (!SNOW.blow) return;
  SNOW.blow = null;
  document.documentElement.classList.remove("snow-blowing");
  // (Letting go of it isn't a click on what's under it.)
  const no = (e) => { e.stopPropagation(); e.preventDefault(); };
  window.addEventListener("click", no, { capture: true, once: true });
  setTimeout(() => window.removeEventListener("click", no, { capture: true }), 0);
}

// What it stands on: the top of the panel nearest to the mouse, or the bottom of the window. Off the end of one, it drops.
function snowGround(b, y, spots) {
  const under = spots.filter((s) => b.x > s.l - 6 && b.x < s.r + 6 && s.t > 0 && s.t < SNOW.h).map((s) => s.t);
  return under.concat(SNOW.h).reduce((best, at) => (Math.abs(at - y) < Math.abs(best - y) ? at : best));
}

function snowDrive(b, dt, ground) {
  if (b.feet === undefined) b.feet = ground;
  if (b.feet < ground) {
    b.drop = (b.drop || 0) + 1500 * dt;
    b.feet = Math.min(ground, b.feet + b.drop * dt);
  } else {
    b.drop = 0;
    b.feet += (ground - b.feet) * Math.min(1, 16 * dt);
    if (b.feet - ground < 0.5) b.feet = ground;
  }
}

function snowBlower(ctx, dt, t, top, spots) {
  const b = SNOW.blow, size = uiZoom() * Math.min(1, 0.4 + (performance.now() - b.since) / 220);
  snowDrive(b, dt, snowGround(b, b.y - top, spots));
  const x = b.x, y = b.feet - 11 * size;   // (its wheel is 11 under its middle)
  // What's in front of it goes in, and what's under it...
  SNOW.areas.forEach((a) => {
    const at = a.layer.getBoundingClientRect();
    a.spots.forEach((spot) => {
      const { h } = spot.pile, step = spot.w / (h.length - 1), mx = (b.x - at.left) / a.k - spot.x, my = (y + top - at.top) / a.k - spot.y;
      const from = mx - (b.way > 0 ? 14 : 26) * size / a.k, to = mx + (b.way > 0 ? 26 : 14) * size / a.k;
      if (my < -SNOW_HEAP - 4 || my > 10 || to < 0 || from > spot.w) return;
      for (let i = Math.max(0, Math.floor(from / step)); i <= Math.min(h.length - 1, Math.ceil(to / step)); i++) {
        if (-h[i] > my + 13) continue;   // (it's above what lies here)
        const goes = h[i] * Math.min(1, 9 * dt);
        h[i] -= goes;
        b.eaten += goes;
        if (goes > 0.01) spot.loose = true;
      }
    });
  });
  // ...and that much comes out of the chute, no more. (Not for a flake or two: standing still, it's quiet.)
  b.full = b.eaten > (b.full ? 0.3 : 8);
  const out = Math.min(b.eaten, Math.max(90, b.eaten * 3) * dt), n = Math.min(Math.ceil(out / 1.6), SNOW_BITS - SNOW.bits.length);
  if (b.full && n > 0) {
    b.eaten -= out;
    for (let i = 0; i < n; i++) {
      const fast = 0.75 + Math.random() * 0.5;
      snowBit(x + b.way * 15 * size, y - 25 * size, b.way * 235 * fast + (Math.random() - 0.5) * 30, -185 * fast + (Math.random() - 0.5) * 40, out / n);
    }
    if (Math.random() < 0.5) snowBit(x + b.way * 15 * size, y - 25 * size, b.way * 190 * Math.random(), -120 * Math.random(), 0);
  }
  ctx.save();
  ctx.translate(x + Math.sin(t * 71) * 0.5, y + Math.sin(t * 89) * 0.6);
  ctx.scale(b.way * size, size);
  snowBlowerDraw(ctx, t);
  ctx.restore();
}

// Facing right, about 50 px wide, with the mouse in the middle of it.
function snowBlowerDraw(ctx, t) {
  const RED = "#d5433b", DARK_RED = "#a62f2a", EDGE = "#1a1c20", STEEL = "#c3cad3", GREY = "#4a505b";
  const shape = (fill, points) => {
    ctx.beginPath();
    points.forEach(([px, py], i) => ctx[i ? "lineTo" : "moveTo"](px, py));
    ctx.closePath();
    ctx.fillStyle = fill;
    ctx.fill();
    ctx.stroke();
  };
  const line = (color, width, points) => {
    ctx.beginPath();
    points.forEach(([px, py], i) => ctx[i ? "lineTo" : "moveTo"](px, py));
    ctx.strokeStyle = color;
    ctx.lineWidth = width;
    ctx.stroke();
  };
  ctx.lineJoin = ctx.lineCap = "round";
  // The handles.
  line(EDGE, 4, [[-11, 2], [-25, -13], [-30, -13]]);
  line(STEEL, 2, [[-11, 2], [-25, -13]]);
  line(GREY, 2.4, [[-25, -13], [-30, -13]]);
  // The chute: up, and over to the front.
  line(EDGE, 8.5, [[7, -6], [6, -19], [13, -25]]);
  line(RED, 6, [[7, -6], [6, -19], [13, -25]]);
  line(DARK_RED, 1.4, [[4.6, -12], [8.8, -12.4]]);
  ctx.strokeStyle = EDGE;
  ctx.lineWidth = 1.2;
  // The engine, and the body.
  shape(GREY, [[-13, -6], [-13, -14], [-2, -14], [-2, -6]]);
  shape(STEEL, [[-11, -14], [-11, -17], [-4, -17], [-4, -14]]);
  shape(RED, [[-15, 5], [-15, -5], [-12, -8], [3, -8], [7, -4], [7, 5]]);
  // The front, open, with what turns in it.
  shape(DARK_RED, [[5, 9], [5, -7], [18, -9], [21, -9], [21, 9]]);
  ctx.fillStyle = "#23262c";
  ctx.fillRect(9, -5.5, 11, 13);
  ctx.save();
  ctx.beginPath();
  ctx.rect(9, -5.5, 11, 13);
  ctx.clip();
  for (let i = -1; i < 4; i++) {
    const at = -7 + ((i * 5 + t * 46) % 20 + 20) % 20;
    line(STEEL, 1.9, [[8, at + 3], [21, at - 3]]);
  }
  ctx.restore();
  line(EDGE, 1.6, [[4, 10], [22, 10]]);
  // The wheel.
  ctx.beginPath();
  ctx.arc(-6, 5.5, 6, 0, 6.3);
  ctx.fillStyle = EDGE;
  ctx.fill();
  ctx.beginPath();
  ctx.arc(-6, 5.5, 2.8, 0, 6.3);
  ctx.fillStyle = STEEL;
  ctx.fill();
  const turn = SNOW.blow ? SNOW.blow.x * 0.09 * SNOW.blow.way : 0;
  line(GREY, 1.2, [[-6 - Math.cos(turn) * 2.6, 5.5 - Math.sin(turn) * 2.6], [-6 + Math.cos(turn) * 2.6, 5.5 + Math.sin(turn) * 2.6]]);
}

// ---- on and off ----

function snowStart() {
  if (SNOW.on && !SNOW.raf && !snowStill.matches) SNOW.raf = requestAnimationFrame(snowFrame);
}

function snowRender(cfg) {
  const on = snowWanted(cfg) && !snowContrast.matches;
  const sel = $("set-snow");
  if (document.activeElement !== sel) sel.value = ["off", "always"].includes(cfg.snow) ? cfg.snow : "winter";
  const pile = cfg.snow_pile in SNOW_PILES ? cfg.snow_pile : "normal", much = $("set-snow-pile"), high = SNOW_PILES[pile];
  if (document.activeElement !== much) much.value = pile;
  $("snow-pile-row").hidden = cfg.snow === "off";
  if (high !== SNOW.high) {   // (more of it: the rest still has to fall)
    SNOW.fell = Math.min(SNOW.fell, high);
    SNOW.high = high;
    SNOW.depth.clear();
    if (on && SNOW.on) snowLook(true);
  }
  if (on === SNOW.on) return;
  SNOW.on = on;
  $("snow").hidden = !on;
  if (!on) { snowClear(); SNOW.bits = []; SNOW.path = []; snowBlowEnd(); return; }
  Object.assign(SNOW, { pace: 0, frames: 0, late: 0, smooth: 0, wait: 4, fell: 0, grown: 0 });
  SNOW.depth.clear();
  setTimeout(() => { snowSize(); snowLook(true); snowStart(); }, 0);
}

function snowBind() {
  $("set-snow").addEventListener("change", async () => { await mutate((a) => a.set_setting("snow", $("set-snow").value)); flashSaved(); });
  $("set-snow-pile").addEventListener("change", async () => { await mutate((a) => a.set_setting("snow_pile", $("set-snow-pile").value)); flashSaved(); });
  document.addEventListener("pointermove", snowSweep, { passive: true });
  document.addEventListener("pointerdown", snowPress, { passive: true });
  ["pointerup", "pointercancel", "dragstart"].forEach((what) => document.addEventListener(what, snowBlowEnd));
  window.addEventListener("blur", snowBlowEnd);
  window.addEventListener("focus", snowStart);
  document.addEventListener("visibilitychange", snowStart);
  // (Holding still, it's only laid out again when the page changes.)
  setInterval(() => { if (SNOW.on && !pageHidden()) { if (!SNOW.raf) snowLook(false); if (snowStill.matches && document.hasFocus()) snowGrow(performance.now()); snowStart(); } }, 1000);
}
