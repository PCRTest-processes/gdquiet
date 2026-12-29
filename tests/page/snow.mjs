// The snow (app/ui/app-snow.js) on GD Quiet's page, in jsdom: when it's there, where it can lie, and that
// the mouse sweeps it off and it comes back. jsdom lays nothing out, so the boxes are made up.
//
//   node snow.mjs <a page folder>/index.html <data.json>     data.json: {"state": get_state()}
//
// Prints {"errors": [...], "saw": {...}} as JSON.

import { readFileSync } from "node:fs";
import { errors, openPage, quiet, wait } from "./page.mjs";

const [indexPath, dataPath] = process.argv.slice(2);
const { state } = JSON.parse(readFileSync(dataPath, "utf8"));
const saved = [], saw = {};
const window = await openPage(indexPath, (name, args) => {
  if (name === "set_setting") {
    saved.push(args);
    state.cfg[args[0]] = args[1];
  }
  return quiet[name] ? quiet[name]() : JSON.parse(JSON.stringify(state));
});
const id = (x) => window.document.getElementById(x), run = (code) => window.eval(code);
const apply = async (snow) => { state.cfg.snow = snow; window.applyState(JSON.parse(JSON.stringify(state))); await wait(60); };

saw.months = run("Array.from({ length: 12 }, (_, m) => snowWanted({ snow: 'winter' }, new Date(2027, m, 15)))");
saw.july = ["always", "off", undefined].map((s) => run(`snowWanted({ snow: ${JSON.stringify(s)} }, new Date(2027, 6, 1))`));
await apply("off");
saw.off = [id("snow").hidden, run("SNOW.on"), id("set-snow").value];
await apply("always");
saw.on = [id("snow").hidden, run("SNOW.on"), id("set-snow").value];
id("set-snow").value = "off";
id("set-snow").dispatchEvent(new window.Event("change"));
await wait(60);
saw.saved = [saved.slice(-1)[0], run("SNOW.on")];
// How much piles up: only asked with the snow on, and more or less of it right away.
saw.pile = [id("snow-pile-row").hidden];
await apply("always");
saw.pile.push(id("snow-pile-row").hidden, id("set-snow-pile").value, run("SNOW.high"));
for (const much of ["lots", "none", "little", "normal"]) {
  id("set-snow-pile").value = much;
  id("set-snow-pile").dispatchEvent(new window.Event("change"));
  await wait(60);
  saw.pile.push([saved.slice(-1)[0][1], run("SNOW.high"), run("(() => { SNOW.fell = 99; const box = { x: 0, y: 100, w: 400, h: 80 }; const top = Math.max(...snowSpot('test:' + SNOW.high, box, snowRoom(box, [box])).pile.h); SNOW.fell = 0; return Math.round(top); })()")]);
}
await apply("off");

// How high it gets: up to a title above it, more beside the title, and never into another box.
saw.room = run(`(() => {
  const box = { x: 0, y: 100, w: 400, h: 80 };
  const at = (room, x) => room[Math.round(x / 400 * (room.length - 1))];
  const title = snowRoom(box, [box, { x: 0, y: 78, w: 100, h: 16 }]), under = snowRoom(box, [box, { x: 0, y: 20, w: 400, h: 72 }]), free = snowRoom(box, [box]);
  return { title: at(title, 50), beside: at(title, 300), under: Math.max(...under), free: at(free, 200), high: SNOW_HEAP, walls: Math.max(...title.map((v, i) => (i ? Math.abs(v - title[i - 1]) : 0))) };
})()`);

// Pushed ahead of the mouse, none of it lost; further away it stays; then it piles up again until it's full.
await apply("always");
saw.sweep = run(`(() => {
  const sum = (h) => h.reduce((a, b) => a + b, 0);
  const box = { x: 0, y: 100, w: 400, h: 80 }, opened = Math.max(...snowSpot("test:0", box, snowRoom(box, [box])).pile.h);
  SNOW.fell = SNOW.high;   // (it's been snowing for a while)
  const spot = snowSpot("test:a", box, snowRoom(box, [box])), pile = spot.pile, mid = Math.round(pile.h.length / 2);
  const start = [pile.h[mid], pile.h[8]], all = sum(pile.h);
  const did = snowPush(spot, mid * 4, 1);
  const swept = [pile.h[mid], pile.h[8]], near = Math.abs(pile.h[mid - 3] - pile.full[mid - 3]) < 0.01, ahead = pile.h[mid + 3] > start[0], kept = Math.abs(sum(pile.h) - all) < 0.01;
  const again = snowSpot("test:a", { ...box, w: 600 }, snowRoom({ ...box, w: 600 }, [])).pile;
  const resized = [again.h[Math.round(again.h.length / 2)], again.h[12]];
  // To the end of it: over the side, and what's left and what fell are what there was.
  let off = 0;
  for (let x = 200; x <= 412; x += 3) { const d = snowPush(spot, x, 1); off += d.right; if (d.left) off = NaN; }
  const side = [off > 20, Math.abs(sum(pile.h) + off - all) < 0.01, pile.h[pile.h.length - 2]];
  // Never a wall at the end of it, however much is pushed there.
  const heavy = snowSpot("test:e", box, snowRoom(box, [box]));
  heavy.pile.h.fill(30, 0, 90);
  let wall = 0;
  for (let x = 0; x <= 396; x += 3) { snowPush(heavy, x, 1); if (x > 200) wall = Math.max(wall, heavy.pile.h[heavy.pile.h.length - 1]); }
  // Heaped up under a title: never into it, however much is thrown there.
  const title = snowSpot("test:b", box, snowRoom(box, [box, { x: 0, y: 78, w: 100, h: 16 }]));
  const at = { l: 0, r: 400, t: 100, k: 1, spot: title };
  for (let i = 0; i < 900; i++) { snowLand(at, 60 + (i % 9) * 12, 3); snowSlide(title.pile, 1); }
  const heap = [title.pile.h.every((v, i) => v <= Math.max(title.pile.room[i], title.pile.full[i]) + 0.001), Math.max(...title.pile.h) > SNOW.high];
  const host = window.document.createElement("div");
  SNOW.areas = [{ host, layer: host, boxes: [], spots: [spot], k: 1 }];
  SNOW.grown = 1;
  for (let s = 1; s < 500; s++) snowGrow(1 + s * 1000);
  const full = pile.h.every((v, i) => Math.abs(v - pile.full[i]) < 0.1);
  return { near, opened, start, moved: did.moved, swept, ahead, kept, resized, side, wall, heap, full, ends: parseFloat(spot.canvas.style.top) + parseFloat(spot.canvas.style.height) };
})()`);

// The snow blower: held on an empty spot, not on something to click, not on a drag, and gone when it's let go.
const press = (el, x = 300) => el.dispatchEvent(new window.MouseEvent("pointerdown", { bubbles: true, button: 0, clientX: x, clientY: 300 }));
const doc = window.document, view = doc.querySelector("section.view.on"), blowing = () => [run("Boolean(SNOW.blow)"), doc.documentElement.classList.contains("snow-blowing")];
const up = () => doc.dispatchEvent(new window.MouseEvent("pointerup", { bubbles: true }));
const area = () => run("SNOW.areas = SNOW.areas.length ? SNOW.areas : [{ host: document.body, layer: document.body, boxes: [], spots: [], k: 1 }]; 0");
saw.blower = {};
area(); press(view); await wait(150); saw.blower.soon = blowing();
await wait(350); saw.blower.held = blowing();
let clicks = 0;
view.addEventListener("click", () => { clicks += 1; });
up(); view.click(); saw.blower.gone = [...blowing(), clicks];
await wait(20); view.click(); saw.blower.later = clicks;
// It stands on the panel nearest to the mouse, never in the air, and drops off the end of one onto the next.
saw.ground = run(`(() => {
  const spots = [{ l: 0, r: 400, t: 200 }, { l: 0, r: 900, t: 500 }], high = SNOW.h; SNOW.h = 800;
  const at = (x, y) => snowGround({ x }, y, spots), found = [at(200, 120), at(200, 260), at(200, 420), at(600, 210), at(950, 210)];
  const b = {}, feet = []; snowDrive(b, 0.016, 200); feet.push(b.feet); snowDrive(b, 0.016, 500); const falling = b.feet > 200 && b.feet < 500;
  for (let i = 0; i < 90; i++) snowDrive(b, 0.016, 500); feet.push(b.feet);
  for (let i = 0; i < 90; i++) snowDrive(b, 0.016, 200); feet.push(b.feet);
  SNOW.h = high;
  return { found, feet, falling };
})()`);
// It only throws what it picked up: nothing where nothing lies, and none of it gets lost on the way.
saw.blown = run(`(() => {
  const sum = (h) => h.reduce((a, b) => a + b, 0), air = () => SNOW.bits.reduce((a, b) => a + b.snow, 0);
  const box = { x: 0, y: 100, w: 800, h: 80 }, spot = snowSpot("test:d", box, snowRoom(box, [box])), host = { getBoundingClientRect: () => ({ left: 0, right: 800, top: 0, bottom: 600 }) };
  const was = [SNOW.areas, SNOW.h, SNOW.bits], ctx = new Proxy({}, { get: () => () => {}, set: () => true });
  SNOW.areas = [{ host, layer: host, boxes: [], spots: [spot], k: 1 }]; SNOW.h = 600; SNOW.bits = [];
  const b = SNOW.blow = { x: 100, y: 90, way: 1, since: -9999, eaten: 0 }, on = [{ l: 0, r: 800, t: 100, k: 1, spot }];
  const all = sum(spot.pile.h), drive = (n, by) => { for (let i = 0; i < n; i++) { b.x += by; snowBlower(ctx, 0.033, 1, 0, on); } };
  drive(60, 5);
  const threw = SNOW.bits.length > 20, kept = Math.abs(sum(spot.pile.h) + b.eaten + air() - all) < 0.01;
  spot.pile.h.fill(0); b.eaten = 0; SNOW.bits = [];
  drive(60, -5);
  const none = SNOW.bits.length;
  SNOW.blow = null; [SNOW.areas, SNOW.h, SNOW.bits] = was;
  return [threw, kept, none];
})()`);
area(); press(view.querySelector("button")); await wait(480); saw.blower.button = blowing(); up();
area(); press(view); doc.dispatchEvent(new window.MouseEvent("pointermove", { bubbles: true, clientX: 360, clientY: 300 })); await wait(480); saw.blower.dragged = blowing(); up();
// Nor on a word, a scrollbar or something to drag; and let go of where the page couldn't see it, it's gone at the next move.
window.Range.prototype.getClientRects = () => [{ left: 250, right: 350, top: 290, bottom: 310 }];
const spot = (html) => { view.insertAdjacentHTML("beforeend", html); return view.lastElementChild; };
const hold = async (el) => { area(); press(el); await wait(480); const was = blowing()[0]; up(); await wait(5); return was; };
const words = spot("<p>Some words</p>"), grab = spot('<div style="cursor:grab"></div>'), list = spot('<div style="overflow:auto"></div>');
const sized = (w, clientWidth = w) => { Object.entries({ offsetWidth: w, clientWidth, clientLeft: 0, clientTop: 0, offsetHeight: 900, clientHeight: 900, scrollHeight: 2000, scrollWidth: clientWidth }).forEach(([k, value]) => Object.defineProperty(list, k, { value, configurable: true }));
  list.getBoundingClientRect = () => ({ left: 0, top: 0, right: w, bottom: 900, width: w, height: 900 });
};
// (One with room of its own, and one drawn over the page.)
sized(330, 295); saw.not = [await hold(words), await hold(grab), await hold(list)];
sized(310); saw.not.push(await hold(list));
sized(330); saw.yes = await hold(list);
area(); press(list); await wait(480);
const move = (buttons) => doc.dispatchEvent(new window.MouseEvent("pointermove", { bubbles: true, clientX: 320, clientY: 300, buttons }));
move(1); saw.lost = [blowing()[0]]; move(0); saw.lost.push(blowing()[0]);

// GD Quiet isn't the window you're in: the mouse pushes nothing, and what was in the air is gone.
saw.away = run(`(() => {
  const was = document.hasFocus, box = { x: 0, y: 100, w: 400, h: 80 }, spot = snowSpot("test:c", box, snowRoom(box, [box])), all = () => spot.pile.h.join();
  const host = { getBoundingClientRect: () => ({ left: 0, right: 400, top: 0, bottom: 600 }) };
  SNOW.areas = [{ host, layer: host, boxes: [], spots: [spot], k: 1 }];
  const sweep = () => { for (let i = 0; i < 5; i++) snowSweep({ clientX: 150 + i * 9, clientY: 96, timeStamp: 1000 + i * 10, buttons: 0 }); };
  const before = all();
  document.hasFocus = () => false; sweep(); snowShovel(); const still = all() === before && !SNOW.bits.length;
  document.hasFocus = () => true; sweep(); snowShovel(); const pushed = all() !== before && SNOW.bits.length > 0;
  document.hasFocus = () => false; cancelAnimationFrame(SNOW.raf); snowFrame(2000); const gone = !SNOW.bits.length && !SNOW.raf;
  document.hasFocus = was;
  SNOW.areas = [];
  return [still, pushed, gone];
})()`);

// A quick move sweeps all the way it went, not only where the mouse was seen; some of it is thrown ahead, and what
// goes over the edge comes down in lumps, a bit at a time. None of it is lost.
saw.quick = run(`(() => {
  const was = [document.hasFocus, SNOW.h, SNOW.w], sum = (h) => h.reduce((a, b) => a + b, 0), air = () => SNOW.bits.reduce((a, b) => a + b.snow, 0);
  const box = { x: 0, y: 100, w: 400, h: 80 }, host = { getBoundingClientRect: () => ({ left: 0, right: 900, top: 0, bottom: 600 }) };
  document.hasFocus = () => true; SNOW.fell = 99; SNOW.h = 600; SNOW.w = 900;
  const ctx = new Proxy({}, { get: () => () => {}, set: () => true });
  const go = (from, to, ms) => {
    SNOW.depth.clear();
    const spot = snowSpot("test:q", box, snowRoom(box, [box])), all = sum(spot.pile.h), hang = () => Object.values(spot.pour || {}).reduce((a, e) => a + e.snow, 0);
    SNOW.areas = [{ host, layer: host, boxes: [], spots: [spot], k: 1 }]; SNOW.bits = []; SNOW.path = []; SNOW.mouse = null;
    [[from, 0], [to, ms]].forEach(([x, t]) => snowSweep({ clientX: x, clientY: 97, timeStamp: 5000 + t, buttons: 0 }));
    snowShovel();
    const middle = spot.pile.h.slice(Math.ceil(from / 4) + 3, Math.floor(Math.min(to, 396) / 4) - 3), kept = Math.abs(sum(spot.pile.h) + hang() + air() - all) < 0.05;
    return { spot, all, hang, kept, clear: Math.max(...middle), ahead: SNOW.bits.filter((b) => b.snow && b.vx > 0).length };
  };
  const slow = go(100, 160, 200), fast = go(100, 300, 16), over = go(100, 420, 60);
  const s = { spot: over.spot, l: 0, r: 400, t: 100, k: 1 }, hung = over.hang(), first = SNOW.bits.length;
  snowPour(ctx, 0.016, s);
  const soon = over.hang();
  // All of it is off the edge about a third of a second after the push, also when a lot is flying about already.
  while (SNOW.bits.length < SNOW_BITS) snowBit(500, 50, 0, 0, 0);
  for (let i = 0; i < 24; i++) snowPour(ctx, 0.016, s);
  const quick = over.hang() === 0;
  for (let i = 0; i < 200 && Object.keys(over.spot.pour).length; i++) snowPour(ctx, 0.016, s);
  const kept = Math.abs(sum(over.spot.pile.h) + air() - over.all) < 0.05, outside = SNOW.bits.filter((b) => b.on === over.spot).every((b) => b.vx > 0 && (b.x >= 400 - 6 || b.on === over.spot));
  // It lands on what's below, and none of it is left in the air.
  const below = snowSpot("test:r", { x: 300, y: 400, w: 600, h: 80 }, new Float32Array(151).fill(42)), had = sum(below.pile.h), on = [{ spot: below, l: 300, r: 900, t: 400, k: 1 }];
  for (let i = 0; i < 400; i++) snowBitsMove(ctx, 0.016, on);
  const landed = sum(below.pile.h) > had + 5, gone = SNOW.bits.length;
  [document.hasFocus, SNOW.h, SNOW.w] = was; SNOW.areas = []; SNOW.bits = []; SNOW.fell = 0; SNOW.depth.clear();
  return { slow: [slow.kept, slow.clear < 1.5, slow.ahead], fast: [fast.kept, fast.clear < 1.5, fast.ahead > 3], over: [over.kept, hung > 15, soon > hung * 0.5, kept, outside, quick], landed, gone };
})()`);

// Scrolled out of its list, it's not in the way; partly out, only what shows is.
saw.seen = run(`[{ y: 40, h: 20 }, { y: 90, h: 20 }, { y: 120, h: 20 }].map((o) => { const s = snowSeen(o, { y: 0, h: 100 }); return s && [s.y, s.h]; })`);

// Too slow twice: no flakes. Smooth for a while: they're back, and it waits longer the next time.
saw.pace = run(`(() => {
  Object.assign(SNOW, { pace: 0, frames: 0, late: 0, smooth: 0, wait: 4 });
  const go = (gap, windows) => { for (let i = 0; i < 90 * windows; i++) snowPace(gap); return SNOW.pace; };
  return [go(80, 2), go(33, 15), go(33, 1), go(33, 16), go(80, 1), go(33, 31), go(33, 1)];
})()`);
await apply("off"); run("SNOW.pace = 2; 0"); await apply("always"); saw.pace.push(run("SNOW.pace"));
saw.through = [getComputed("#snow"), getComputed(".snow-piles")];
function getComputed(sel) {
  const css = readFileSync(indexPath.replace(/index\.html$/, "styles.css"), "utf8");
  return new RegExp(`\\${sel === "#snow" ? ".snow" : sel}\\{[^}]*pointer-events:none`).test(css);
}
process.stdout.write(JSON.stringify({ errors, saw }), () => process.exit(0));
