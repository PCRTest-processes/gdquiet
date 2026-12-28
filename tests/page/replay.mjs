// GD Replay on GD Quiet's page, in jsdom, used the way a player does: clicking through it, the Back button,
// holding to pause, its tab clicked again, leaving and coming back, and newer numbers coming in.
//
//   node replay.mjs <a page folder>/index.html <data.json>
//
// data.json (made by tests/test_replay.py, from the real app): {"state": get_state(), "replay": get_replay()}.
// Prints {"errors": [...], "saw": {...}} as JSON.

import { readFileSync } from "node:fs";
import { errors, openPage, quiet, wait } from "./page.mjs";

const [indexPath, dataPath] = process.argv.slice(2);
const data = JSON.parse(readFileSync(dataPath, "utf8"));
const saw = {};

const sent = [], drawn = [];
const window = await openPage(indexPath, (name, ...args) => {
  if (name === "get_replay") return data.replay;
  if (name === "save_replay_picture") { sent.push([name, ...args.flat()]); return { ok: true, name: "x.png" }; }
  return quiet[name] ? quiet[name]() : data.state;
}, (win) => {
  // (jsdom has no layout and no canvas: a stage of a size, and a canvas that takes everything drawn on it.)
  const size = { clientWidth: 1036, clientHeight: 739 };
  for (const k of Object.keys(size)) Object.defineProperty(win.document.getElementById("rp-stage"), k, { get: () => size[k] });
  const nothing = () => {}, gradient = () => ({ addColorStop: nothing });
  const canvas = { createLinearGradient: gradient, createRadialGradient: gradient };
  for (const k of ["setTransform", "clearRect", "fillRect", "strokeRect", "drawImage", "beginPath", "closePath", "moveTo", "lineTo", "arc", "arcTo",
    "ellipse", "rect", "quadraticCurveTo", "bezierCurveTo", "fill", "stroke", "clip", "save", "restore", "translate", "rotate", "scale"]) canvas[k] = nothing;
  canvas.roundRect = nothing;
  canvas.measureText = (s) => ({ width: String(s).length * 10 });
  canvas.fillText = (s) => drawn.push(String(s));
  win.HTMLCanvasElement.prototype.getContext = () => canvas;
  win.HTMLCanvasElement.prototype.toDataURL = () => "data:image/png;base64,AAAA";
});
const id = (x) => window.document.getElementById(x);
const js = (code) => window.eval(code);
const slide = () => js("RP.slides[RP.i].id");
const on = () => [...window.document.querySelectorAll(".rp-slide.on")].map((e) => e.dataset.id);
const press = (what, x) => id("rp-next").dispatchEvent(new window.MouseEvent(what, { bubbles: true, button: 0, clientX: x, clientY: 300 }));
const click = async (x) => { press("pointerdown", x); press("pointerup", x); await wait(40); };
const key = async (k) => { id("rp-stage").dispatchEvent(new window.KeyboardEvent("keydown", { key: k, bubbles: true })); await wait(40); };

window.applyState(JSON.parse(JSON.stringify(data.state)));
id("nav-replay").click();
await wait(300);
saw.slides = js("RP.slides.map((s) => s.id)");
saw.first = [slide(), on(), id("rp-prev").disabled];
saw.taps = window.document.querySelectorAll(".rp-tap").length;
await click(1000);
await click(5);   // (at the far left, which used to go back)
saw.clicked = [slide(), on(), id("rp-prev").disabled];

// Its tab clicked again: it carries on, from where it is.
const started = js("RP.start");
id("nav-replay").click();
await wait(60);
saw.tab_again = [slide(), js("RP.start") === started];
// Another tab and back; then the same with newer numbers in between.
id("nav-overview") ? id("nav-overview").click() : window.showPage("overview");
await wait(60);
id("nav-replay").click();
await wait(60);
saw.came_back = slide();
window.showPage("overview");
await wait(60);
js("RP.data = JSON.parse(JSON.stringify(RP.data)); RP.data.stats.runs += 1; RP.data.stats.attempts = 4321;");
id("nav-replay").click();
await wait(60);
saw.newer = [slide(), window.document.querySelector('.rp-slide[data-id="runs"] .rp-final').textContent];

id("rp-prev").click();
await wait(40);
saw.back = slide();
await key("ArrowLeft");
await key("ArrowLeft");
saw.back_to_start = [slide(), id("rp-prev").disabled];
await key("ArrowRight");
saw.arrow = slide();

// Holding pauses it, and letting go only goes on playing.
press("pointerdown", 500);
await wait(330);
saw.held = [js("RP.paused"), id("rp-stage").classList.contains("rp-paused")];
press("pointerup", 500);
await wait(40);
saw.let_go = [js("RP.paused"), slide()];
// Paused, then on to the next one: that one plays.
id("rp-pause").click();
saw.paused = js("RP.paused");
await click(700);
saw.moved_on = [js("RP.paused"), id("rp-stage").classList.contains("rp-paused"), slide()];

// The numbers: the finished one holds the place, the one over it counts up to the same.
js("rpGo(1)");
const n = window.document.querySelector(".rp-slide.on .rp-count");
saw.count_start = [n.querySelector(".rp-final").textContent, n.querySelector(".rp-now").textContent];
await wait(2700);
saw.count_end = n.querySelector(".rp-now").textContent;

// Every slide, drawn for a few frames, and the last one: nothing over its button, and back works there too.
for (let i = 0; i < saw.slides.length; i++) {
  js(`rpGo(${i})`);
  await wait(60);
}
saw.last = [slide(), on()];
// Saved as a picture: one goes to the app, and the slide stays.
const save = window.document.querySelector(".rp-slide.on .rp-save");
save.click();
await wait(120);
saw.picture = [sent[0], save.textContent, save.disabled, slide()];
saw.drawn = drawn;
id("rp-prev").click();
saw.back_from_last = slide();
// A slow PC: frames that come late make the scene lighter, twice at most. (From as it starts: this fake
// browser can be slow itself.)
saw.pace = js(`(() => {
  Object.assign(RP, { pace: 0, frames: 0, late: 0 });
  RPW.lite = false;
  rpResize();
  const flakes = RP_SNOW.flakes.length, look = () => [RP.pace, RPW.lite, RP_SNOW.dpr, RP_SNOW.flakes.length < flakes], out = [];
  for (const gap of [16, 50, 50, 50]) {
    for (let i = 0; i < 90; i++) rpPace(gap);
    out.push(look());
  }
  return out;
})()`);
window.close();
process.stdout.write(JSON.stringify({ errors, saw }));
process.exit(0);
