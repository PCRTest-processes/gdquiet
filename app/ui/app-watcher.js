// GD Quiet page script: Settings > Watcher, there while GD Quiet Watcher is on: a switch for each thing it
// notes (background.KEEPS, and the new coins, which GD Quiet looks for itself), and its 3D model.
//
// The model is a circuit board: a chip with a camera's lens on it, wired to a smaller chip for each switch.
// What's on is lit, and sends pulses along its wire. Click a chip to switch it, drag the board to turn it; the
// lens looks at your mouse. Drawn with WebGL from the shapes below (no library, no pictures).

const BGW_THINGS = [   // (left to right)
  { key: "background_runs", name: "Attempts" },
  { key: "background_numbers", name: "The level's own numbers" },
  { key: "background_time", name: "Time in levels" },
  { key: "background_open", name: "When Geometry Dash is open" },
  { key: "background_coins", name: "New coins" },
];

let bgwWasOn = null;

function bgwOn(cfg) {
  return Boolean(cfg && cfg.background_on) && cfg.background_terms === Number($("bgd-terms").dataset.version);
}

function renderWatcher(state) {
  const cfg = state.cfg || {}, on = bgwOn(cfg), tab = $("nav-watcher");
  if (tab.hidden === on) {
    tab.hidden = !on;
    if (on && bgwWasOn === false) { navOpen.add("settings"); navSaveOpen(); }   // (just turned on: its tab shows)
    navRender();
  }
  bgwWasOn = on;
  if ($("bgd-open-row").hidden === on) $("bgd-open-row").hidden = !on;
  if (!on && navCurrent() === "watcher") return showPage("settings");
  if (navCurrent() !== "watcher") return;
  const memory = ["background_runs", "background_numbers", "background_time"].some((key) => cfg[key] !== false);
  $("bgw-memory").hidden = !memory;
  $("bgw-no-memory").hidden = memory;
  $("bgw-coins-off").hidden = cfg.read_coins !== false;
  BGW_THINGS.forEach((thing) => { thing.on = cfg[thing.key] !== false && !(thing.key === "background_coins" && cfg.read_coins === false); });
  bgwStart();
}

// ---- the 3D model: a circuit board ----

const BGW = { gl: null, dead: false, lost: false, parts: {}, theme: "", at: [], away: false, raf: 0, last: 0, seen: false,
              turn: -0.45, speed: 0, idle: 0, drag: null, over: null, hover: -1, look: [0, 0], glance: [0, 0], next: 0,
              iris: 0.34, awake: 0, blinkAt: 0, up: [1, 1, 1, 1, 1], lift: [0, 0, 0, 0, 0] };
const BGW_HOME = -0.45, BGW_TILT = 0.74, BGW_BLADES = 9;
const BGW_CHIP = [0, -0.35];   // (the big one, and where each small one is: from the middle of the board, right and towards you)
const BGW_CHIPS = [[-1.95, 0.75], [-1.05, 1.45], [0, 1.55], [1.05, 1.45], [1.95, 0.75]];
const BGW_WIRES = [[[-1.62, 0.62], [-1.42, 0.2], [-1.1, 0.2]], [[-1.05, 1.16], [-1.05, 1.02], [-0.7, 0.72]], [[0, 1.26], [0, 0.72]], [[1.05, 1.16], [1.05, 1.02], [0.7, 0.72]], [[1.62, 0.62], [1.42, 0.2], [1.1, 0.2]]];
const bgwStill = window.matchMedia ? window.matchMedia("(prefers-reduced-motion: reduce)") : { matches: false };

const bgwHex = (c, a = 0) => [1, 3, 5].map((i) => parseInt(c.slice(i, i + 2), 16) / 255).concat(a);   // (a: under 0 it shines, over 0 it lights itself)
const bgwMul = (a, b) => { const o = new Array(16).fill(0); for (let c = 0; c < 4; c++) for (let r = 0; r < 4; r++) for (let k = 0; k < 4; k++) o[c * 4 + r] += a[k * 4 + r] * b[c * 4 + k]; return o; };
const bgwAll = (...m) => m.reduce(bgwMul);
const bgwMove = (x, y, z) => [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, x, y, z, 1];
const bgwSize = (x, y, z) => [x, 0, 0, 0, 0, y, 0, 0, 0, 0, z, 0, 0, 0, 0, 1];
const bgwTurnX = (a) => { const c = Math.cos(a), s = Math.sin(a); return [1, 0, 0, 0, 0, c, s, 0, 0, -s, c, 0, 0, 0, 0, 1]; };
const bgwTurnY = (a) => { const c = Math.cos(a), s = Math.sin(a); return [c, 0, -s, 0, 0, 1, 0, 0, s, 0, c, 0, 0, 0, 0, 1]; };
const bgwTurnZ = (a) => { const c = Math.cos(a), s = Math.sin(a); return [c, s, 0, 0, -s, c, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]; };

// Every part's triangles: x y z, which way it faces, red green blue and how it takes the light.
function bgwBuild(board) {
  const TAU = Math.PI * 2, shell = bgwHex("#c3cad4", -0.55), metal = bgwHex("#8a94a3", -0.8), dark = bgwHex("#2b3038", -0.4), black = bgwHex("#0c0f14", -1),
    gold = bgwHex("#d6a94a", -0.8), parts = {};
  let out = [], place = bgwMove(0, 0, 0);
  const make = (name, build) => { out = []; build(); parts[name] = out; };
  const put = (m, build) => { const was = place; place = bgwMul(place, m); build(); place = was; };
  const lay = (x, y, z, build) => put(bgwAll(bgwMove(x, y, z), bgwTurnX(-Math.PI / 2)), build);   // (what's drawn facing you, lying on the board)
  const tri = (points, ways, color) => points.forEach((p, i) => {
    const n = ways[i], at = (v, far) => [0, 1, 2].map((k) => place[k] * v[0] + place[4 + k] * v[1] + place[8 + k] * v[2] + far * place[12 + k]), way = at(n, 0), long = Math.hypot(...way) || 1;
    out.push(...at(p, 1), ...way.map((v) => v / long), ...color);
  });
  const quad = (p, n, color) => { tri([p[0], p[1], p[2]], [n[0], n[1], n[2]], color); tri([p[0], p[2], p[3]], [n[0], n[2], n[3]], color); };
  const face = (p, color) => {   // (flat, turned away from the middle)
    const u = p[1].map((v, i) => v - p[0][i]), w = p[2].map((v, i) => v - p[0][i]), mid = [0, 1, 2].map((i) => p.reduce((s, q) => s + q[i], 0));
    let n = [u[1] * w[2] - u[2] * w[1], u[2] * w[0] - u[0] * w[2], u[0] * w[1] - u[1] * w[0]];
    if (n[0] * mid[0] + n[1] * mid[1] + n[2] * mid[2] < 0) n = n.map((v) => -v);
    for (let i = 1; i + 1 < p.length; i++) tri([p[0], p[i], p[i + 1]], [n, n, n], color);
  };
  // Turned on a lathe: [how far out, how high], round and round.
  const turned = (line, sides, color, smooth = false) => {
    const ways = line.slice(1).map((q, i) => { const a = q[0] - line[i][0], b = q[1] - line[i][1], long = Math.hypot(a, b) || 1; return [b / long, -a / long]; });
    const way = (i, k) => { if (!smooth) return ways[k]; const a = ways[Math.max(0, i - 1)], b = ways[Math.min(ways.length - 1, i)]; return [a[0] + b[0], a[1] + b[1]]; };
    for (let k = 0; k < ways.length; k++) for (let j = 0; j < sides; j++) {
      const a = (TAU * j) / sides, b = (TAU * (j + 1)) / sides, on = ([r, y], t) => [Math.sin(t) * r, y, Math.cos(t) * r], n = way(k, k), m = way(k + 1, k);
      quad([on(line[k], a), on(line[k], b), on(line[k + 1], b), on(line[k + 1], a)], [on(n, a), on(n, b), on(m, b), on(m, a)], color);
    }
  };
  const ring = (inner, outer, low, high, color, sides = 48) => turned([[inner, low], [outer, low], [outer, high], [inner, high], [inner, low]], sides, color);
  const rod = (r, low, high, color, edge = 0.02, sides = 32) => turned([[0, low], [r - edge, low], [r, low + edge], [r, high - edge], [r - edge, high], [0, high]], sides, color);
  // A plate with round corners and slanted edges, facing you. `front`: another colour there.
  const plate = (w, h, thick, round, edge, color, front = color) => {
    const outline = (inside) => [[w / 2 - round, h / 2 - round], [round - w / 2, h / 2 - round], [round - w / 2, round - h / 2], [w / 2 - round, round - h / 2]].flatMap(([x, y], k) =>
      [0, 1, 2, 3, 4].map((i) => { const a = ((k + i / 4) * Math.PI) / 2; return [x + Math.cos(a) * (round - inside), y + Math.sin(a) * (round - inside), Math.cos(a), Math.sin(a)]; }));
    const steps = [[edge, -thick / 2, -0.7], [0, edge - thick / 2, 0], [0, thick / 2 - edge, 0.7], [edge, thick / 2, 0]], rims = steps.map(([inside]) => outline(inside)), n = rims[0].length;
    for (let i = 0; i < n; i++) {
      const j = (i + 1) % n;
      for (let k = 0; k < 3; k++) {
        const lean = steps[k][2], on = (r, p) => [rims[r][p][0], rims[r][p][1], steps[r][1]], way = (p) => [rims[k][p][2], rims[k][p][3], lean];
        quad([on(k, i), on(k, j), on(k + 1, j), on(k + 1, i)], [way(i), way(j), way(j), way(i)], color);
      }
      for (const [r, z, paint] of [[0, -1, color], [3, 1, front]]) tri([[0, 0, steps[r][1]], [rims[r][i][0], rims[r][i][1], steps[r][1]], [rims[r][j][0], rims[r][j][1], steps[r][1]]], [[0, 0, z], [0, 0, z], [0, 0, z]], paint);
    }
  };
  const box = (w, h, d, color) => {
    const [x, y, z] = [w / 2, h / 2, d / 2], p = (i, j, k) => [i * x, j * y, k * z];
    for (const s of [-1, 1]) { face([p(s, -1, -1), p(s, 1, -1), p(s, 1, 1), p(s, -1, 1)], color); face([p(-1, s, -1), p(1, s, -1), p(1, s, 1), p(-1, s, 1)], color); face([p(-1, -1, s), p(1, -1, s), p(1, 1, s), p(-1, 1, s)], color); }
  };
  const flat = (points, thick, color) => {
    const near = points.map(([x, y]) => [x, y, thick / 2]), far = points.map(([x, y]) => [x, y, -thick / 2]);
    face(near, color); face(far, color);
    points.forEach((_, i) => { const j = (i + 1) % points.length; face([near[i], near[j], far[j], far[i]], color); });
  };
  const line = (a, b, wide, thick, color) => put(bgwAll(bgwMove((a[0] + b[0]) / 2, (a[1] + b[1]) / 2, 0), bgwTurnZ(Math.atan2(b[1] - a[1], b[0] - a[0]))), () => box(Math.hypot(b[0] - a[0], b[1] - a[1]) + wide * 0.8, wide, thick, color));
  const hoop = (r, wide, thick, color, sides = 32) => put(bgwTurnX(Math.PI / 2), () => ring(r - wide, r, -thick / 2, thick / 2, color, sides));
  // A trace on the board.
  const trace = (points, wide, high, color) => points.slice(1).forEach((b, i) => {
    const a = points[i], x = b[0] - a[0], z = b[1] - a[1];
    put(bgwAll(bgwMove((a[0] + b[0]) / 2, high / 2, (a[1] + b[1]) / 2), bgwTurnY(Math.atan2(x, z))), () => box(wide, high, Math.hypot(x, z) + wide * 0.4, color));
  });

  make("board", () => lay(0, -0.1, 0, () => plate(5.2, 4.3, 0.2, 0.22, 0.03, bgwHex(board, -0.25))));
  make("fixed", () => {
    const copper = bgwHex("#3f7f8c", -0.2), pin = (points) => points.slice(1).forEach((b, i) => { const a = points[i]; put(bgwAll(bgwMove(a[0], (a[1] + b[1]) / 2, (a[2] + b[2]) / 2), bgwTurnX(Math.atan2(a[1] - b[1], b[2] - a[2]))), () => box(0.048, 0.03, Math.hypot(b[1] - a[1], b[2] - a[2]) + 0.03, gold)); });
    for (const x of [-2.3, 2.3]) for (const z of [-1.85, 1.85]) put(bgwMove(x, 0, z), () => { ring(0.09, 0.17, -0.01, 0.014, gold, 28); rod(0.09, -0.01, 0.006, black, 0.002, 24); });
    put(bgwMove(BGW_CHIP[0], 0, BGW_CHIP[1]), () => {   // the big chip, with its pins and its metal lid
      lay(0, 0.13, 0, () => plate(1.9, 1.9, 0.2, 0.05, 0.03, bgwHex("#1a1e25", -0.4)));
      for (let s = 0; s < 4; s++) put(bgwTurnY((s * Math.PI) / 2), () => { for (let k = -8; k <= 8; k++) pin([[k * 0.105, 0.13, 0.92], [k * 0.105, 0.13, 1.03], [k * 0.105, 0.02, 1.08], [k * 0.105, 0.02, 1.17]]); });
      lay(0, 0.27, 0, () => plate(1.56, 1.56, 0.12, 0.12, 0.04, shell));
      for (let s = 0; s < 4; s++) put(bgwAll(bgwTurnY(((s + 0.5) * Math.PI) / 2), bgwMove(0, 0.33, 0.92)), () => rod(0.045, 0, 0.012, bgwHex("#4b525e", -0.2), 0.004, 16));
      ring(0.6, 0.67, 0.3, 0.41, dark);
    });
    for (let k = 0; k < 6; k++) trace([[-0.7 + k * 0.14, -1.5], [-0.7 + k * 0.14, -1.7], [-1 + k * 0.14, -2.02]], 0.045, 0.016, copper);
    for (let k = 0; k < 5; k++) for (const s of [-1, 1]) trace([[s * 1.15, -0.95 + k * 0.13], [s * (1.5 + (s > 0 ? k * 0.05 : 0)), -0.95 + k * 0.13], [s * (1.75 + (s > 0 ? k * 0.05 : 0)), (s > 0 ? -1.2 : -0.75) + k * 0.13]], 0.045, 0.016, copper);
    for (const [x, z, h, r] of [[1.95, -1, 0.62, 0.2], [1.95, -0.45, 0.5, 0.17], [-1.95, -1.25, 0.62, 0.2]]) put(bgwMove(x, 0, z), () => { rod(r, 0, h, bgwHex("#39414d", -0.6), 0.03, 32); rod(r * 0.8, h - 0.01, h + 0.006, metal, 0.004, 28); });
    for (const [x, z, side] of [[-1.75, -0.35, 0], [-2.1, -0.35, 0], [1.45, -1.55, 1], [0.95, -1.7, 1], [2.1, 0.05, 0]]) put(bgwTurnY(0), () => put(bgwAll(bgwMove(x, 0.06, z), bgwTurnY((side * Math.PI) / 2), bgwTurnX(-Math.PI / 2)), () => {
      plate(0.15, 0.3, 0.12, 0.015, 0.014, bgwHex("#8c6b4a", -0.3));
      for (const s of [-1, 1]) put(bgwMove(0, s * 0.14, 0), () => plate(0.16, 0.07, 0.13, 0.015, 0.014, metal));
    }));
    put(bgwMove(0, 0.12, -1.93), () => { plate(1.3, 0.24, 0.34, 0.03, 0.02, metal); put(bgwMove(0, 0, -0.1), () => box(1.1, 0.12, 0.3, black)); });
  });
  // The lens on it (looking at you, z), and one blade of its iris.
  make("lens", () => {
    put(bgwTurnX(Math.PI / 2), () => { turned([[0.59, -0.2], [0.59, 0.1], [0.55, 0.17], [0.46, 0.17], [0.42, 0.1], [0.42, -0.1]], 56, dark); turned([[0.42, -0.12], [0, -0.12]], 48, black); });
    put(bgwMove(0.1, 0.11, 0.03), () => hoop(0.037, 0.036, 0.01, bgwHex("#ffffff", 1), 16));
  });
  make("lens-lit", () => put(bgwTurnX(Math.PI / 2), () => ring(0.592, 0.607, -0.06, -0.02, shell)));
  make("pupil", () => put(bgwTurnX(Math.PI / 2), () => turned([0, 1, 2, 3, 4, 5, 6, 7, 8].map((i) => { const a = (i / 16) * Math.PI; return [Math.cos(a), Math.sin(a) * 0.09]; }), 40, black, true)));
  make("glow", () => { hoop(1, 0.06, 0.02, shell, 48); hoop(0.76, 0.025, 0.02, shell, 48); });
  make("blade0", () => flat([[-0.22, 0], [0.22, 0], [0.21, 1], [-0.21, 1]], 0.008, bgwHex("#39404b", -0.7)));
  make("blade1", () => flat([[-0.22, 0], [0.22, 0], [0.21, 1], [-0.21, 1]], 0.008, bgwHex("#313741", -0.7)));
  // A small chip, what's on each of them, and their wires.
  make("chip", () => { plate(0.66, 0.58, 0.18, 0.05, 0.03, dark, black); for (const s of [-1, 1]) for (let k = -2; k <= 2; k++) put(bgwMove(s * 0.36, k * 0.1, -0.06), () => box(0.08, 0.04, 0.04, gold)); });
  [() => { line([-0.42, -0.36], [0, 0.42], 0.12, 0.02, shell); line([0, 0.42], [0.42, -0.36], 0.12, 0.02, shell); line([-0.42, -0.36], [0.42, -0.36], 0.12, 0.02, shell); },   // a spike
    () => [[-0.32, 0.3], [0, 0.55], [0.32, 0.85]].forEach(([x, h]) => put(bgwMove(x, h / 2 - 0.42, 0), () => box(0.2, h, 0.02, shell))),
    () => { hoop(0.46, 0.11, 0.02, shell); line([0, 0], [0, 0.26], 0.1, 0.02, shell); line([0, 0], [0.18, -0.08], 0.1, 0.02, shell); },
    () => flat([[-0.28, 0.42], [0.42, 0], [-0.28, -0.42]], 0.02, shell),
    () => { hoop(0.46, 0.11, 0.02, shell); flat([[0, 0.24], [0.2, 0], [0, -0.24], [-0.2, 0]], 0.02, shell); }]
    .forEach((draw, i) => make(`sign${i}`, () => put(bgwSize(0.33, 0.33, 1), draw)));
  BGW_WIRES.forEach((wire, i) => make(`wire${i}`, () => trace(wire, 0.045, 0.02, shell)));
  make("pulse", () => box(0.06, 0.026, 0.12, shell));
  return parts;
}

function bgwCamera(shape) {
  const near = 1, far = 30, f = 1 / Math.tan(0.25), z = (far + near) / (near - far);
  return bgwAll([f / shape, 0, 0, 0, 0, f, 0, 0, 0, 0, z, -1, 0, 0, (2 * far * near) / (near - far), 0], bgwMove(0, 0.3, -10.9 * Math.max(1, 1.22 / shape)), bgwTurnX(BGW_TILT), bgwMove(0, -0.08, 0));
}

function bgwSetUp() {
  if (BGW.gl || BGW.dead) return Boolean(BGW.gl);
  const canvas = $("bgw-3d");
  let gl = null;
  try { gl = canvas.getContext("webgl", { alpha: true, antialias: true, stencil: true, powerPreference: "low-power" }); } catch (_) { /* (no WebGL here) */ }
  const build = () => {
    const shader = (kind, code) => { const s = gl.createShader(kind); gl.shaderSource(s, code); gl.compileShader(s); return s; };
    const program = gl.createProgram();
    gl.attachShader(program, shader(gl.VERTEX_SHADER, "attribute vec3 p,n;attribute vec4 c;uniform mat4 view,place;varying vec3 N,Q;varying vec4 K;void main(){N=mat3(place)*n;K=c;vec4 w=place*vec4(p,1.);Q=w.xyz;gl_Position=view*w;}"));
    gl.attachShader(program, shader(gl.FRAGMENT_SHADER, "precision highp float;varying vec3 N,Q;varying vec4 K;uniform vec3 eye;uniform vec4 only;void main(){if(only.a>.5){gl_FragColor=vec4(only.rgb,1.);return;}"
      + "vec3 n=normalize(N),v=normalize(eye-Q);if(dot(n,v)<0.)n=-n;vec3 l=normalize(vec3(-.5,1.,.65)),m=normalize(vec3(.9,.25,.4)),r=reflect(-v,n);float g=max(-K.a,0.),e=max(K.a,0.);"
      + "float d=.3+.7*max(dot(n,l),0.)+.16*max(dot(n,m),0.)+.1*n.y;float s=smoothstep(.25,.6,r.y)*.16+smoothstep(.72,.8,r.y)*.12+smoothstep(.5,.9,dot(r,m))*.1+pow(max(dot(n,normalize(l+v)),0.),60.)*.7+pow(1.-max(dot(n,v),0.),4.)*.22;"
      + "gl_FragColor=vec4(K.rgb*mix(d,1.,e)+g*s*vec3(.92,.97,1.),1.);}"));
    gl.linkProgram(program);
    if (!gl.getProgramParameter(program, gl.LINK_STATUS)) return false;
    gl.useProgram(program);
    BGW.to = Object.fromEntries(["view", "place", "eye", "only"].map((name) => [name, gl.getUniformLocation(program, name)]));
    BGW.fields = ["p", "n", "c"].map((name) => gl.getAttribLocation(program, name));
    BGW.fields.forEach((field) => gl.enableVertexAttribArray(field));
    gl.enable(gl.DEPTH_TEST);
    BGW.theme = "";
    BGW.parts = {};
    return true;
  };
  if (!gl || !build()) {   // (then the page is its switches alone)
    BGW.dead = true;
    canvas.hidden = $("bgw-tip").hidden = true;
    return false;
  }
  BGW.gl = gl;
  canvas.addEventListener("webglcontextlost", (e) => { e.preventDefault(); BGW.lost = true; });
  canvas.addEventListener("webglcontextrestored", () => { BGW.lost = !build(); bgwStart(); });
  return true;
}

// The board in this theme, and what's lit in GD Quiet's accent colour (made light enough to show on it).
function bgwDress(gl) {
  const light = document.documentElement.dataset.theme === "light", accent = getComputedStyle($("bgw-accent")).color, theme = `${light} ${accent}`;
  if (BGW.theme === theme) return;
  BGW.theme = theme;
  const found = (accent.match(/[\d.]+/g) || [127, 214, 230]).slice(0, 3).map((v) => Number(v) / 255), top = Math.max(0.05, ...found);
  const rgb = found.map((v) => (v / top) * Math.max(0.9, top)), bright = rgb[0] * 0.3 + rgb[1] * 0.59 + rgb[2] * 0.11, more = Math.max(0, Math.min(0.75, (0.7 - bright) / (1 - bright)));
  BGW.lit = rgb.map((v) => v + (1 - v) * more);
  const board = light ? "#2f5d68" : "#1f3a42";
  BGW.unlit = bgwHex(light ? "#4a7580" : "#33555e");
  BGW.shade = bgwHex(light ? "#1f424b" : "#132529");
  Object.values(BGW.parts).forEach((part) => gl.deleteBuffer(part.buffer));
  BGW.parts = {};
  for (const [name, points] of Object.entries(bgwBuild(board))) {
    const buffer = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(points), gl.STATIC_DRAW);
    BGW.parts[name] = { buffer, count: points.length / 10 };
  }
}

// Where something is, this far (0 to 1) along a wire, and which way it's going.
function bgwAlong(wire, far) {
  const long = wire.slice(1).map((b, i) => Math.hypot(b[0] - wire[i][0], b[1] - wire[i][1]));
  let left = far * long.reduce((a, b) => a + b, 0), i = 0;
  while (i + 1 < long.length && left > long[i]) left -= long[i++];
  const [a, b] = [wire[i], wire[i + 1]], k = left / long[i];
  return [a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k, Math.atan2(b[0] - a[0], b[1] - a[1])];
}

function bgwDraw() {
  const gl = BGW.gl, canvas = $("bgw-3d"), sharp = Math.min(2, window.devicePixelRatio || 1);
  const w = Math.round(canvas.clientWidth * sharp), h = Math.round(canvas.clientHeight * sharp);
  if (!w || !h) return;
  if (canvas.width !== w || canvas.height !== h) { canvas.width = w; canvas.height = h; }
  bgwDress(gl);
  const view = bgwCamera(w / h), still = bgwStill.matches, t = BGW.last / 1000, far = 10.9 * Math.max(1, (1.22 * h) / w);
  gl.viewport(0, 0, w, h);
  gl.clearColor(0, 0, 0, 0);
  gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT | gl.STENCIL_BUFFER_BIT);
  gl.uniformMatrix4fv(BGW.to.view, false, new Float32Array(view));
  gl.uniform3fv(BGW.to.eye, new Float32Array([0, 0.08 + Math.sin(BGW_TILT) * far, Math.cos(BGW_TILT) * far]));
  const part = (name, place, only) => {
    const { buffer, count } = BGW.parts[name];
    gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
    BGW.fields.forEach((field, i) => gl.vertexAttribPointer(field, [3, 3, 4][i], gl.FLOAT, false, 40, [0, 12, 24][i]));
    gl.uniformMatrix4fv(BGW.to.place, false, new Float32Array(place));
    gl.uniform4fv(BGW.to.only, new Float32Array(only ? [...only.slice(0, 3), 1] : [0, 0, 0, 0]));
    gl.drawArrays(gl.TRIANGLES, 0, count);
  };
  const between = (a, b, k) => [0, 1, 2].map((i) => a[i] + (b[i] - a[i]) * k);
  const root = bgwTurnY(BGW.turn + (still ? 0 : Math.sin(t * 0.5) * 0.03)), lying = bgwTurnX(-Math.PI / 2);
  const middle = bgwMul(root, bgwMove(BGW_CHIP[0], 0.45, BGW_CHIP[1])).slice(12, 15);   // (the lens leans to where it looks, however the board is turned)
  const lens = bgwAll(bgwMove(...middle), bgwTurnX(BGW.look[1]), bgwTurnZ(-BGW.look[0]), bgwTurnY(BGW.turn), lying);
  const solid = [["fixed", root], ["lens", lens]];
  BGW.at = BGW_CHIPS.map(([x, z], i) => {
    const chip = bgwAll(root, bgwMove(x, 0.09 + BGW.lift[i] * 0.13, z), lying), color = between(BGW.unlit, BGW.lit, BGW.up[i]);
    solid.push(["chip", chip]);
    part(`sign${i}`, bgwMul(chip, bgwMove(0, 0, 0.1)), color);
    part(`wire${i}`, root, color);
    if (!still && BGW.up[i] > 0.5) {   // (what it notes, on its way to the big chip)
      const [px, pz, way] = bgwAlong(BGW_WIRES[i], (t * 0.5 + i * 0.37) % 1);
      part("pulse", bgwAll(root, bgwMove(px, 0.013, pz), bgwTurnY(way)), between(BGW.lit, [1, 1, 1], 0.75));
    }
    const q = bgwMul(view, chip);
    return [((q[12] / q[15] + 1) / 2) * canvas.clientWidth, ((1 - q[13] / q[15]) / 2) * canvas.clientHeight];
  });
  solid.forEach(([name, place]) => part(name, place));
  part("lens-lit", lens, BGW.lit);
  const open = BGW.iris * 0.5;
  for (let k = 0; k < BGW_BLADES; k++) part(`blade${k % 2}`, bgwAll(lens, bgwTurnZ((k / BGW_BLADES) * Math.PI * 2 + BGW.iris * 1.2), bgwMove(0, open, 0.005), bgwTurnY(0.12), bgwSize(1, 0.43 - open, 1)));
  part("glow", bgwAll(lens, bgwMove(0, 0, -0.1), bgwSize(open, open, 1)), BGW.lit);
  part("pupil", bgwAll(lens, bgwMove(0, 0, -0.1), bgwSize(open * 0.64, open * 0.64, 1)));
  // The board, and on it (nowhere else) the shadow of everything.
  gl.enable(gl.STENCIL_TEST);
  gl.stencilFunc(gl.ALWAYS, 1, 255);
  gl.stencilOp(gl.KEEP, gl.KEEP, gl.REPLACE);
  part("board", root);
  gl.stencilFunc(gl.EQUAL, 1, 255);
  gl.stencilOp(gl.KEEP, gl.KEEP, gl.KEEP);
  const cast = [1, 0, 0, 0, 0.5, 0, -0.65, 0, 0, 0, 1, 0, 0, 0.005, 0, 1];
  solid.forEach(([name, place]) => part(name, bgwMul(cast, place), BGW.shade));
  gl.disable(gl.STENCIL_TEST);
}

// ---- moving ----

const bgwNear = (now, to, dt, pace) => now + (to - now) * (1 - Math.exp(-dt * pace));

function bgwStep(dt) {
  const near = Boolean(BGW.over || BGW.drag);
  if (!BGW.drag) {
    BGW.turn += BGW.speed * dt;
    BGW.speed *= Math.exp(-dt * 2.2);
    BGW.idle += dt;
    if (BGW.idle > 2.5) BGW.turn = BGW_HOME + bgwNear(Math.atan2(Math.sin(BGW.turn - BGW_HOME), Math.cos(BGW.turn - BGW_HOME)), 0, dt, 1.6);   // (back to the front, the short way)
  }
  if (!near && BGW.last > BGW.next) {   // (nobody there: a look somewhere, now and then)
    BGW.glance = Math.random() < 0.35 ? [0, 0] : [(Math.random() - 0.5) * 0.7, (Math.random() - 0.3) * 0.5];
    BGW.next = BGW.last + 1600 + Math.random() * 3000;
  }
  const to = BGW.over || (bgwStill.matches ? [0, 0] : BGW.glance);
  BGW.look = [bgwNear(BGW.look[0], to[0], dt, 9), bgwNear(BGW.look[1], to[1], dt, 9)];
  BGW.awake = bgwNear(BGW.awake, near ? 1 : 0, dt, near ? 7 : 1.5);
  BGW.blinkAt = BGW.blinkAt || BGW.last + 2500;
  const since = (BGW.last - BGW.blinkAt) / 1000, shut = since < 0 || bgwStill.matches ? 0 : Math.max(0, 1 - Math.abs(since / 0.13 - 1));
  if (since > 0.26) BGW.blinkAt = BGW.last + 2600 + Math.random() * 4200;
  BGW.iris = (0.4 + 0.2 * BGW.awake) * (1 - 0.86 * shut);   // (standing by, it's half closed; it opens when you come near)
  BGW_THINGS.forEach((thing, i) => {
    BGW.up[i] = bgwNear(BGW.up[i], thing.on === false ? 0 : 1, dt, 10);
    BGW.lift[i] = bgwNear(BGW.lift[i], BGW.hover === i ? 1 : 0, dt, 14);
  });
}

function bgwFrame(now) {
  BGW.raf = 0;
  if (!$("view-watcher").classList.contains("on") || pageHidden() || BGW.away || BGW.lost) return;
  const busy = BGW.drag || BGW.over || Math.abs(BGW.speed) > 0.05;
  if (now - BGW.last >= (busy ? 9.5 : 24)) {   // (nothing much going on: 30 to 40 times a second is plenty)
    const dt = BGW.last ? Math.min(0.05, (now - BGW.last) / 1000) : 0;
    BGW.last = now;
    if (!BGW.seen) { BGW.seen = true; BGW.up = BGW_THINGS.map((thing) => (thing.on === false ? 0 : 1)); }
    bgwStep(bgwStill.matches ? Math.max(dt, 1) : dt);
    if (bgwStill.matches) BGW.blink = 0;
    bgwDraw();
    if (bgwStill.matches && !busy) return;   // (less motion: a picture, drawn again when something changes)
  }
  BGW.raf = requestAnimationFrame(bgwFrame);
}

function bgwStart() {
  if (BGW.raf || !bgwSetUp()) return;
  BGW.raf = requestAnimationFrame(bgwFrame);
}

function bgwHover(i) {
  if (BGW.hover === i) return;
  BGW.hover = i;
  $("bgw-3d").classList.toggle("thing", i >= 0);
  $("bgw-tip").textContent = i < 0 ? "Drag it to turn it. Click a small chip to switch it on or off." : BGW_THINGS[i].name;
}

function watcherBind() {
  const canvas = $("bgw-3d");
  $("bgd-open-btn").addEventListener("click", () => showPage("watcher"));
  if (window.IntersectionObserver) {
    new IntersectionObserver((list) => { BGW.away = !list[list.length - 1].isIntersecting; if (!BGW.away && $("view-watcher").classList.contains("on")) bgwStart(); },
      { root: document.querySelector(".main-scroll") }).observe(canvas);
  }
  const place = (e) => { const box = canvas.getBoundingClientRect(); return [(e.clientX - box.left) * canvas.clientWidth / box.width, (e.clientY - box.top) * canvas.clientHeight / box.height]; };
  canvas.addEventListener("pointermove", (e) => {
    const [x, y] = place(e), w = canvas.clientWidth, h = canvas.clientHeight;
    BGW.over = [Math.max(-0.42, Math.min(0.42, (x / w - 0.5) * 1.1)), Math.max(-0.3, Math.min(0.42, (y / h - 0.42) * 1.1))];
    if (BGW.drag) {
      const step = (e.clientX - BGW.drag.x) * 0.011, dt = Math.max(8, e.timeStamp - BGW.drag.at) / 1000;
      BGW.drag.far += Math.abs(e.clientX - BGW.drag.x) + Math.abs(e.clientY - BGW.drag.y);
      BGW.turn += step;
      BGW.speed = Math.max(-9, Math.min(9, step / dt));
      Object.assign(BGW.drag, { x: e.clientX, y: e.clientY, at: e.timeStamp });
      if (BGW.drag.far > 6) bgwHover(-1);
    } else {
      const size = w / 380 * 30, far = BGW.at.map(([tx, ty]) => Math.hypot(tx - x, ty - y)), best = far.indexOf(Math.min(...far));
      bgwHover(far[best] < size ? best : -1);
    }
    bgwStart();
  });
  canvas.addEventListener("pointerdown", (e) => {
    if (e.button) return;
    BGW.drag = { x: e.clientX, y: e.clientY, at: e.timeStamp, far: 0, thing: BGW.hover };
    BGW.speed = BGW.idle = 0;
    canvas.setPointerCapture(e.pointerId);
    canvas.classList.add("grab");
  });
  const done = (e) => {
    const was = BGW.drag;
    if (!was) return;
    BGW.drag = null;
    BGW.idle = 0;
    canvas.classList.remove("grab");
    if (e.timeStamp - was.at > 80) BGW.speed = 0;   // (held still before letting go)
    if (e.type === "pointerup" && was.far <= 6 && was.thing >= 0) {
      BGW.speed = 0;
      const sw = document.querySelector(`#view-watcher .toggle[data-bool-key="${BGW_THINGS[was.thing].key}"]`);
      if (sw) sw.click();
    }
    bgwStart();
  };
  canvas.addEventListener("pointerup", done);
  canvas.addEventListener("pointercancel", done);
  canvas.addEventListener("pointerleave", () => { BGW.over = null; if (!BGW.drag) bgwHover(-1); bgwStart(); });
}
