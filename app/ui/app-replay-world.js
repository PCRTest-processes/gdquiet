// GD Quiet page script: GD Replay's world (app-replay.js has the slides). The winter scene behind every
// slide (sky, aurora, stars, a moon, mountains, pine trees and snowy ground, in the colours of the slide
// showing, blending from one to the next), the snow falling over it, and the intro's little level: a
// cube that runs through the snow, jumps spikes, lands on blocks and takes a jump pad and an orb.

// ---- each slide's colours ----
const RP_THEMES = {
  night: { top: "#050816", bottom: "#1d2352", glowA: "#3b2a8c", glowB: "#0e4a8a", aur1: "#5effc8", aur2: "#8b6cff", far: "#1c2350", near: "#121838", trees: "#070a1c", ground: "#dfe8ff" },
  ice: { top: "#031424", bottom: "#0d4566", glowA: "#0d6b8a", glowB: "#1a4a9a", aur1: "#7ff3ff", aur2: "#4f9dff", far: "#12405e", near: "#0a2c45", trees: "#041a2a", ground: "#e6f8ff" },
  aurora: { top: "#02100e", bottom: "#0b2a3a", glowA: "#0b5345", glowB: "#3b1d6e", aur1: "#5effa8", aur2: "#b07cff", far: "#0f3a3a", near: "#0a2626", trees: "#031514", ground: "#e3fff4" },
  sunset: { top: "#1a0626", bottom: "#b8430f", glowA: "#ff7a3d", glowB: "#7a1a7a", aur1: "#ffb36b", aur2: "#ff5fa2", far: "#5a1f4a", near: "#3a1236", trees: "#1a0718", ground: "#ffe1d0" },
  dusk: { top: "#0d0b24", bottom: "#5b2a6b", glowA: "#3730a3", glowB: "#c2410c", aur1: "#fdba74", aur2: "#a78bfa", far: "#2e2357", near: "#1e1840", trees: "#0d0a20", ground: "#f0e6ff" },
  mint: { top: "#021512", bottom: "#0b4a3e", glowA: "#047857", glowB: "#0e7490", aur1: "#6ee7b7", aur2: "#67e8f9", far: "#0e3f38", near: "#082c27", trees: "#031712", ground: "#e6fff6" },
  gold: { top: "#140c02", bottom: "#5a3306", glowA: "#b45309", glowB: "#a16207", aur1: "#ffd25e", aur2: "#ff9f43", far: "#3d2508", near: "#2a1906", trees: "#120a02", ground: "#fff3d6" },
  violet: { top: "#0d0520", bottom: "#3b0f6b", glowA: "#6d28d9", glowB: "#a21caf", aur1: "#d8b4fe", aur2: "#f0abfc", far: "#2a1356", near: "#1c0c3d", trees: "#0c0520", ground: "#f3e8ff" },
  party: { top: "#14041f", bottom: "#4a0f5a", glowA: "#db2777", glowB: "#0891b2", aur1: "#ff8fd8", aur2: "#5eead4", far: "#3a1050", near: "#260a38", trees: "#12041c", ground: "#ffe8f8" },
  demon: { top: "#0b0202", bottom: "#4a0a06", glowA: "#b91c1c", glowB: "#7c2d12", aur1: "#ff6b4a", aur2: "#ffb347", far: "#3a0a08", near: "#260605", trees: "#0f0202", ground: "#ffd9cf" },
  glitch: { top: "#03040a", bottom: "#0b1a24", glowA: "#0f766e", glowB: "#831843", aur1: "#00ffd5", aur2: "#ff2d6f", far: "#0c2028", near: "#08151c", trees: "#03080c", ground: "#d8fff8" },
  steel: { top: "#07090d", bottom: "#1e293b", glowA: "#334155", glowB: "#1e3a5f", aur1: "#cbd5e1", aur2: "#7dd3fc", far: "#1c2533", near: "#131a25", trees: "#070a10", ground: "#eef2f7" },
  blood: { top: "#0a0203", bottom: "#3f0a10", glowA: "#991b1b", glowB: "#4c0519", aur1: "#ff4d4d", aur2: "#ff8a8a", far: "#300a0e", near: "#200609", trees: "#0c0203", ground: "#ffd6d6" },
  lime: { top: "#060d02", bottom: "#1f3d0a", glowA: "#4d7c0f", glowB: "#166534", aur1: "#bef264", aur2: "#4ade80", far: "#1d3310", near: "#13240a", trees: "#050c02", ground: "#f2ffe0" },
  ocean: { top: "#020b17", bottom: "#0b3a63", glowA: "#0369a1", glowB: "#1e3a8a", aur1: "#7dd3fc", aur2: "#38bdf8", far: "#0f3152", near: "#0a2239", trees: "#031020", ground: "#e0f4ff" },
  candy: { top: "#18031c", bottom: "#6b0f4f", glowA: "#c026d3", glowB: "#e11d48", aur1: "#fde68a", aur2: "#f9a8d4", far: "#4a0f45", near: "#320a30", trees: "#160315", ground: "#fff0f8" },
  rose: { top: "#14030a", bottom: "#4a0a24", glowA: "#be123c", glowB: "#86198f", aur1: "#fda4af", aur2: "#f0abfc", far: "#3a0b22", near: "#270717", trees: "#10030a", ground: "#ffe4ec" },
};
const RP_GROUND = 0.92;   // where the snowy ground starts, down the stage

function rpHex(h) {
  const n = parseInt(String(h).slice(1), 16);
  return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
}
const rpMix = (a, b, k) => [a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k, a[2] + (b[2] - a[2]) * k];
const rpRgb = (c, a = 1) => `rgba(${c[0] | 0},${c[1] | 0},${c[2] | 0},${a})`;
// The same "random" every time (the mountains and trees don't change from one opening to the next).
function rpRand(seed) {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}
const rpMod = (a, n) => ((a % n) + n) % n;

// ---- the scene behind the slides ----
const RPW = { w: 0, h: 0, dpr: 1, low: null, cur: null, want: null, t: 0, run: 0, runNow: 0,
  scroll: { back: 0, far: 0, near: 0, trees: 0, ground: 0 }, stars: [], back: null, far: null, near: null, trees: [], glints: [],
  shoot: null, nextShoot: 4, lite: false, frame: 0, layers: {}, moon: null, vignette: null };

function rpWorldInit() {
  if (RPW.far) return;
  const rnd = rpRand(2026);
  for (let i = 0; i < 160; i++) {
    RPW.stars.push({ x: rnd(), y: Math.pow(rnd(), 1.4) * 0.66, r: 0.45 + rnd() * 1.15, ph: rnd() * 6.28, sp: 0.6 + rnd() * 2.2, tint: rnd() < 0.18 });
  }
  RPW.back = rpRange(rnd, 9, 0.05, 0.11, false);
  RPW.far = rpRange(rnd, 7, 0.07, 0.15, false);
  RPW.near = rpRange(rnd, 6, 0.12, 0.24, true);
  for (let i = 0; i < 44; i++) {
    // In clumps: a few trees close together, then a gap.
    const clump = Math.floor(i / 4) / 11 + rnd() * 0.04;
    RPW.trees.push({ u: rpMod(clump + (i % 4) * 0.016 + rnd() * 0.01, 1), hgt: 0.04 + rnd() * 0.075, back: rnd() < 0.45 });
  }
  RPW.trees.sort((a, b) => Number(b.back) - Number(a.back));
  for (let i = 0; i < 46; i++) RPW.glints.push({ u: rnd(), y: rnd(), ph: rnd() * 6.28, sp: 0.8 + rnd() * 1.6 });
}

// A mountain range (0 to 1 high) that comes back round to where it started, so it can scroll forever:
// peaks with sharp tops and a rough edge, or (rounded) snowy hills.
function rpRange(rnd, peaks, w0, w1, rounded) {
  const n = 480, out = new Float32Array(n);
  const list = [];
  for (let i = 0; i < peaks; i++) list.push({ u: (i + rnd() * 0.7) / peaks, h: 0.42 + rnd() * 0.58, w: w0 + rnd() * (w1 - w0) });
  const rough = [];
  for (let k = 0; k < 6; k++) rough.push([9 + Math.floor(rnd() * 30), 0.012 + rnd() * 0.02, rnd() * 6.283]);
  for (let i = 0; i < n; i++) {
    const u = i / n;
    let v = 0;
    for (const p of list) {
      let d = Math.abs(u - p.u);
      d = Math.min(d, 1 - d) / p.w;
      if (d >= 1) continue;
      const shape = rounded ? 0.5 + 0.5 * Math.cos(d * Math.PI) : Math.pow(1 - d, 1.35);
      v = Math.max(v, p.h * shape);
    }
    if (!rounded) for (const [k, a, ph] of rough) v += a * Math.sin(6.283 * k * u + ph) * (0.4 + v);
    out[i] = Math.max(0, Math.min(1, v));
  }
  return out;
}
function rpRidgeAt(r, u) {
  const f = rpMod(u, 1) * r.length, i = Math.floor(f), k = f - i;
  return r[i] * (1 - k) + r[(i + 1) % r.length] * k;
}

function rpWorldTheme(name, instant) {
  const src = RP_THEMES[name] || RP_THEMES.night;
  const want = {};
  for (const k of Object.keys(src)) want[k] = rpHex(src[k]);
  RPW.want = want;
  if (instant || !RPW.cur) RPW.cur = JSON.parse(JSON.stringify(want));
}

function rpWorldResize(w, h, dpr) {
  const cv = $("rp-world");
  if (!cv) return;
  cv.width = Math.round(w * dpr);
  cv.height = Math.round(h * dpr);
  if (!RPW.low) RPW.low = document.createElement("canvas");
  RPW.low.width = Math.max(8, Math.ceil(w / 4));
  RPW.low.height = Math.max(8, Math.ceil(h / 4));
  Object.assign(RPW, { w, h, dpr });
  rpWorldInit();
}

function rpWorldDraw(now, dt) {
  const cv = RPW.cv || $("rp-world");
  if (!cv || !RPW.w || !RPW.cur) return;
  RPW.t += dt;
  const t = RPW.t, { w, h, dpr } = RPW;
  // The colours ease towards the slide's.
  const ease = dt > 0 ? 1 - Math.exp(-dt * 3.2) : 0;
  for (const k of Object.keys(RPW.want)) RPW.cur[k] = rpMix(RPW.cur[k], RPW.want[k], ease);
  const C = RPW.cur;
  // Each layer drifts by itself, and runs past with the intro's level while the cube runs.
  RPW.runNow += (RPW.run - RPW.runNow) * (dt > 0 ? 1 - Math.exp(-dt * 6) : 0);
  const s = RPW.scroll;
  s.back += (1.5 + RPW.runNow * 0.025) * dt;
  s.far += (3 + RPW.runNow * 0.05) * dt;
  s.near += (7 + RPW.runNow * 0.16) * dt;
  s.trees += (12 + RPW.runNow * 0.42) * dt;
  s.ground += RPW.runNow * dt;

  // Sky, its glow and the aurora: drawn small and stretched up (soft, and quick to draw); only every
  // other frame (it moves slowly), the last one stretched up in between.
  RPW.frame += 1;
  const low = RPW.low, lc = low.getContext("2d"), lw = low.width, lh = low.height;
  if (RPW.frame % 2 === 1 || dt === 0) {
  const sky = lc.createLinearGradient(0, 0, 0, lh);
  sky.addColorStop(0, rpRgb(C.top));
  sky.addColorStop(0.62, rpRgb(rpMix(C.top, C.bottom, 0.55)));
  sky.addColorStop(0.9, rpRgb(C.bottom));
  sky.addColorStop(1, rpRgb(C.bottom));
  lc.globalCompositeOperation = "source-over";
  lc.fillStyle = sky;
  lc.fillRect(0, 0, lw, lh);
  lc.globalCompositeOperation = "lighter";
  const glow = (cx, cy, r, col, a) => {
    const g = lc.createRadialGradient(cx, cy, 0, cx, cy, r);
    g.addColorStop(0, rpRgb(col, a));
    g.addColorStop(1, rpRgb(col, 0));
    lc.fillStyle = g;
    lc.fillRect(0, 0, lw, lh);
  };
  glow(lw * (0.22 + Math.sin(t * 0.05) * 0.06), lh * (0.3 + Math.cos(t * 0.04) * 0.05), lw * 0.55, C.glowA, 0.42);
  glow(lw * (0.8 + Math.cos(t * 0.045) * 0.05), lh * (0.62 + Math.sin(t * 0.05) * 0.05), lw * 0.5, C.glowB, 0.36);
  glow(lw * 0.82, lh * 0.16, lw * 0.16, rpMix(C.aur1, [255, 255, 255], 0.5), 0.22);   // the moon's halo
  if (!RPW.lite) {   // (not on a slower PC: rpPace in app-replay.js)
    // Aurora: curtains of light, brightest along their lower edge, folding as they move.
    for (let r = 0; r < 2; r++) {
      const curtain = rpCurtain(r, r ? C.aur2 : C.aur1);
      for (let x = 0; x < lw; x += 1) {
        const u = x / lw;
        const base = lh * (0.1 + r * 0.07) + Math.sin(u * 5.2 + t * 0.18 + r * 1.7) * lh * 0.06 + Math.sin(u * 13 - t * 0.33 + r) * lh * 0.018;
        const len = lh * (0.16 + 0.1 * Math.sin(u * 3.1 + t * 0.21 + r * 2.3));
        const fold = Math.pow(Math.sin(u * 17 + t * 0.5 + r * 4) * 0.5 + 0.5, 2);
        lc.globalAlpha = (0.12 + fold * 0.32) * (0.55 + 0.45 * Math.sin(u * 2.2 + t * 0.12 + r));
        lc.drawImage(curtain, x, base, 1, len);
      }
    }
    lc.globalAlpha = 1;
  }
  lc.globalCompositeOperation = "source-over";
  }

  const ctx = cv.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.imageSmoothingEnabled = true;
  ctx.imageSmoothingQuality = "high";
  ctx.drawImage(low, 0, 0, w, h);

  // Stars, twinkling, and now and then a shooting star.
  const tint = rpRgb(rpMix(C.aur1, [255, 255, 255], 0.5));
  for (const st of RPW.stars) {
    ctx.globalAlpha = 0.35 + 0.65 * Math.pow(Math.sin(t * st.sp + st.ph) * 0.5 + 0.5, 3);
    ctx.fillStyle = st.tint ? tint : "#fff";
    ctx.fillRect(st.x * w - st.r, st.y * h - st.r, st.r * 2, st.r * 2);
  }
  ctx.globalAlpha = 1;
  if (dt > 0 && t > RPW.nextShoot && !RPW.shoot) {
    const r = Math.random;
    RPW.shoot = { x: w * (0.3 + r() * 0.6), y: h * (0.04 + r() * 0.2), vx: -(520 + r() * 380), vy: 170 + r() * 140, age: 0 };
    RPW.nextShoot = t + 3.5 + r() * 5;
  }
  if (RPW.shoot) {
    const sh = RPW.shoot;
    sh.age += dt;
    sh.x += sh.vx * dt;
    sh.y += sh.vy * dt;
    const a = Math.max(0, 1 - sh.age / 0.9);
    const tx = sh.x - sh.vx * 0.16, ty = sh.y - sh.vy * 0.16;
    const g = ctx.createLinearGradient(sh.x, sh.y, tx, ty);
    g.addColorStop(0, `rgba(255,255,255,${a})`);
    g.addColorStop(1, "rgba(255,255,255,0)");
    ctx.strokeStyle = g;
    ctx.lineWidth = 1.8;
    ctx.lineCap = "round";
    ctx.beginPath();
    ctx.moveTo(sh.x, sh.y);
    ctx.lineTo(tx, ty);
    ctx.stroke();
    if (sh.age > 0.9) RPW.shoot = null;
  }

  // The moon: drawn once into its own little canvas (its glow is a costly blur), again only when
  // its colour or size changes.
  const mr = Math.max(13, Math.min(30, Math.min(w, h) * 0.034)), mx = w * 0.82, my = h * 0.16;
  const moonCol = rpMix(C.aur1, [255, 255, 255], 0.86).map((v) => Math.round(v / 3) * 3);
  const moonSig = `${mr}:${dpr}:${moonCol}`;
  if (!RPW.moon || RPW.moon.sig !== moonSig) {
    const m = RPW.moon && RPW.moon.cv ? RPW.moon.cv : document.createElement("canvas");
    const size = Math.ceil(mr * 5);
    m.width = m.height = Math.ceil(size * dpr);
    const mc = m.getContext("2d");
    mc.setTransform(dpr, 0, 0, dpr, 0, 0);
    mc.clearRect(0, 0, size, size);
    const c = size / 2;
    const g = mc.createRadialGradient(c - mr * 0.35, c - mr * 0.35, mr * 0.1, c, c, mr);
    g.addColorStop(0, "#ffffff");
    g.addColorStop(1, rpRgb(moonCol));
    mc.shadowColor = rpRgb(rpMix(C.aur1, [255, 255, 255], 0.7), 0.9);
    mc.shadowBlur = mr * 1.2;
    mc.fillStyle = g;
    mc.beginPath();
    mc.arc(c, c, mr, 0, 6.283);
    mc.fill();
    mc.shadowBlur = 0;
    mc.fillStyle = rpRgb(rpMix([200, 205, 220], C.far, 0.4), 0.22);
    for (const [cx, cy, cr] of [[-0.3, -0.1, 0.22], [0.25, 0.3, 0.16], [0.18, -0.38, 0.11], [-0.12, 0.42, 0.09]]) {
      mc.beginPath();
      mc.arc(c + cx * mr, c + cy * mr, cr * mr, 0, 6.283);
      mc.fill();
    }
    RPW.moon = { cv: m, sig: moonSig, size };
  }
  ctx.drawImage(RPW.moon.cv, mx - RPW.moon.size / 2, my - RPW.moon.size / 2, RPW.moon.size, RPW.moon.size);

  // Three mountain ranges, far to near: snow on the peaks (a band along the edge that fades out
  // lower down), and haze between them.
  const range = (key, r, period, base, amp, col, snow, scroll, snowTo) => {
    rpStrip(ctx, key, period, base - amp - 2, h, 0, scroll, [col, snow], (c, width) => {
      const pts = [];
      for (let x = 0; x <= width + 4; x += 4) pts.push([x, base - rpRidgeAt(r, x / period) * amp]);
      const g = c.createLinearGradient(0, base - amp, 0, base);
      g.addColorStop(0, rpRgb(rpMix(col, snow, 0.16)));
      g.addColorStop(0.5, rpRgb(col));
      g.addColorStop(1, rpRgb(col));
      c.fillStyle = g;
      c.beginPath();
      c.moveTo(0, h);
      for (const [x, y] of pts) c.lineTo(x, y);
      c.lineTo(width + 4, h);
      c.closePath();
      c.fill();
      // The snow: from the edge down a little way (rougher on some slopes than others).
      const sg = c.createLinearGradient(0, base - amp, 0, base - amp * (1 - snowTo));
      sg.addColorStop(0, rpRgb(snow, 0.95));
      sg.addColorStop(0.7, rpRgb(snow, 0.75));
      sg.addColorStop(1, rpRgb(snow, 0));
      c.fillStyle = sg;
      c.beginPath();
      pts.forEach(([x, y], k) => (k ? c.lineTo(x, y) : c.moveTo(x, y)));
      // (Whole waves in each time round, so the roughness meets itself where the strip starts again.)
      const n1 = Math.max(1, Math.round((period * 0.045) / 6.283)), n2 = Math.max(1, Math.round((period * 0.13) / 6.283));
      for (let k = pts.length - 1; k >= 0; k--) {
        const [x, y] = pts[k];
        c.lineTo(x, y + amp * (0.08 + 0.07 * Math.sin((6.283 * n1 * x) / period) + 0.04 * Math.sin((6.283 * n2 * x) / period)));
      }
      c.closePath();
      c.fill();
    });
  };
  const hazeBand = (y0, y1, a) => {
    const hz = ctx.createLinearGradient(0, y0, 0, y1);
    hz.addColorStop(0, rpRgb(C.bottom, 0));
    hz.addColorStop(1, rpRgb(C.bottom, a));
    ctx.fillStyle = hz;
    ctx.fillRect(0, y0, w, y1 - y0);
  };
  range("back", RPW.back, w * 2.3, h * 0.8, h * 0.24, rpMix(C.far, C.bottom, 0.45), rpMix(C.bottom, C.ground, 0.45), s.back, 0.55);
  hazeBand(h * 0.55, h * 0.84, 0.45);
  range("far", RPW.far, w * 1.7, h * 0.86, h * 0.3, rpMix(C.far, C.top, 0.2), rpMix(C.far, C.ground, 0.62), s.far, 0.5);
  hazeBand(h * 0.66, h * RP_GROUND, 0.5);
  range("near", RPW.near, w * 1.25, h * 0.95, h * 0.14, C.near, rpMix(C.near, C.ground, 0.42), s.near, 1);

  // Pine trees, snow on their branches: the ones further back (smaller, paler, a bit slower) first.
  const gy = h * RP_GROUND;
  const tp = w * 1.35, M = 70;
  const snowOnTrees = rpMix(C.trees, C.ground, 0.62);
  for (const back of [true, false]) {
    const col = back ? rpMix(C.trees, C.near, 0.45) : C.trees;
    rpStrip(ctx, back ? "trees-back" : "trees", tp, gy - h * 0.13, gy + 4, M, s.trees * (back ? 0.8 : 1), [col, snowOnTrees], (c, width) => {
      for (const tr of RPW.trees) {
        if (tr.back !== back) continue;
        for (let k = -1; k <= 2; k++) {
          const x = M + tr.u * tp + k * tp;
          if (x > -M && x < width + M) rpPine(c, x, gy + 3, tr.hgt * h * (back ? 0.78 : 1), rpRgb(col), rpRgb(snowOnTrees, 0.92));
        }
      }
    });
  }

  // The ground: snow, a soft bright edge, glints.
  const gr = ctx.createLinearGradient(0, gy, 0, h);
  gr.addColorStop(0, rpRgb(rpMix(C.ground, C.near, 0.36)));
  gr.addColorStop(0.25, rpRgb(rpMix(C.ground, C.near, 0.56)));
  gr.addColorStop(1, rpRgb(rpMix(C.ground, C.top, 0.82)));
  ctx.fillStyle = gr;
  ctx.fillRect(0, gy, w, h - gy);
  // Ripples in the snow, closer together further away.
  for (let k = 1; k <= 4; k++) {
    const y = gy + (h - gy) * Math.pow(k / 5, 1.6);
    ctx.fillStyle = rpRgb(C.ground, 0.07);
    ctx.fillRect(0, y, w, 1);
    ctx.fillStyle = rpRgb(C.top, 0.08);
    ctx.fillRect(0, y + 1, w, 1.5);
  }
  const rim = ctx.createLinearGradient(0, gy - 10, 0, gy + 2);
  rim.addColorStop(0, rpRgb(C.ground, 0));
  rim.addColorStop(1, rpRgb(C.ground, 0.18));
  ctx.fillStyle = rim;
  ctx.fillRect(0, gy - 10, w, 12);
  ctx.fillStyle = rpRgb(rpMix(C.ground, [255, 255, 255], 0.4), 0.85);
  ctx.fillRect(0, gy - 1, w, 1.6);
  const gp = w * 1.1;
  for (const gl of RPW.glints) {
    const a = Math.pow(Math.max(0, Math.sin(t * gl.sp + gl.ph)), 12);
    if (a < 0.05) continue;
    const x = rpMod(gl.u * gp - s.ground, gp), y = gy + 4 + gl.y * (h - gy - 8);
    ctx.fillStyle = `rgba(255,255,255,${a})`;
    ctx.fillRect(x - 0.6, y - 2.2, 1.2, 4.4);
    ctx.fillRect(x - 2.2, y - 0.6, 4.4, 1.2);
  }
  // The corners darker (drawn once for this size).
  const vigSig = `${w}x${h}`;
  if (!RPW.vignette || RPW.vignette.sig !== vigSig) {
    const v = document.createElement("canvas");
    v.width = Math.max(1, Math.round(w / 2));
    v.height = Math.max(1, Math.round(h / 2));
    const vc = v.getContext("2d");
    const g = vc.createRadialGradient(v.width / 2, v.height * 0.45, Math.min(v.width, v.height) * 0.35, v.width / 2, v.height * 0.45, Math.max(v.width, v.height) * 0.78);
    g.addColorStop(0, "rgba(0,0,0,0)");
    g.addColorStop(1, "rgba(0,0,0,.42)");
    vc.fillStyle = g;
    vc.fillRect(0, 0, v.width, v.height);
    RPW.vignette = { cv: v, sig: vigSig };
  }
  ctx.drawImage(RPW.vignette.cv, 0, 0, w, h);
}

// The same scene once, on a canvas of its own (GD Replay as a picture): what's on the stage isn't touched.
function rpWorldPicture(cv, theme) {
  rpWorldInit();
  const kept = { ...RPW };
  const colors = {};
  for (const [k, v] of Object.entries(RP_THEMES[theme])) colors[k] = rpHex(v);
  const low = document.createElement("canvas");
  low.width = Math.ceil(cv.width / 4);
  low.height = Math.ceil(cv.height / 4);
  try {
    Object.assign(RPW, { cv, w: cv.width, h: cv.height, dpr: 1, low, cur: colors, want: colors, t: 21, run: 0, runNow: 0, shoot: null, lite: false,
      scroll: { back: 300, far: 620, near: 180, trees: 90, ground: 0 }, layers: {}, moon: null, vignette: null });
    rpWorldDraw(0, 0);
  } finally {
    Object.assign(RPW, { cv: null }, kept);
  }
}

// How one of the aurora's curtains fades, top to bottom, in its colour: a thin strip, drawn again only when
// the colour changes, and stretched over each column of the curtain.
const RP_CURTAINS = [];
function rpCurtain(i, col) {
  const L = RP_CURTAINS[i] || (RP_CURTAINS[i] = { cv: document.createElement("canvas"), sig: "" });
  const sig = col.map(Math.round).join();
  if (L.sig !== sig) {
    L.sig = sig;
    L.cv.width = 1;
    L.cv.height = 32;
    const c = L.cv.getContext("2d"), g = c.createLinearGradient(0, 0, 0, 32);
    g.addColorStop(0, rpRgb(col, 0));
    g.addColorStop(0.92, rpRgb(col, 0.84));
    g.addColorStop(1, rpRgb(col, 0));
    c.fillStyle = g;
    c.fillRect(0, 0, 1, 32);
  }
  return L.cv;
}

// A layer that scrolls (a mountain range, a row of trees): drawn once into a strip as wide as one
// time round (`period`) plus the stage, then each frame only copied from where its scroll has got
// to. Drawn again when the stage's size changes, or its colours do (while one slide's blend into the
// next's: they're rounded, so that settles soon after). `margin`: room at the strip's left for things
// that hang over the start (a tree). Mountains at 1x and trees at most 1.5x, to keep the strips small.
function rpStrip(ctx, key, period, y0, y1, margin, scroll, colors, draw) {
  const { w, dpr } = RPW;
  const k = Math.min(dpr, key.startsWith("trees") ? 1.5 : 1);   // (mountains are soft: 1x is plenty)
  const width = margin + period + w + 8;
  const sig = `${Math.round(period)}:${Math.round(y0)}:${Math.round(y1)}:${w}:${k}:` + colors.map((c) => c.map((v) => Math.round(v / 3)).join(",")).join(";");
  let L = RPW.layers[key];
  // (While one slide's colours blend into the next's they change every frame: the strip is drawn
  // again at most every 150 ms then, which still looks smooth, instead of every frame.)
  const now = performance.now();
  if (!L || (L.sig !== sig && (!L.at || now - L.at > 150 || L.size !== `${w}:${k}`))) {
    L = L || { cv: document.createElement("canvas") };
    L.cv.width = Math.ceil(width * k);
    L.cv.height = Math.max(1, Math.ceil((y1 - y0) * k));
    const c = L.cv.getContext("2d");
    c.setTransform(k, 0, 0, k, 0, -y0 * k);
    c.clearRect(0, y0, width, y1 - y0);
    draw(c, width);
    L.sig = sig;
    L.at = now;
    L.size = `${w}:${k}`;
    RPW.layers[key] = L;
  }
  const sx = (margin + rpMod(scroll, period)) * k;
  ctx.drawImage(L.cv, sx, 0, w * k, L.cv.height, 0, y0, w, y1 - y0);
}

// One pine tree standing at (x, base): tiers of branches, a rim of snow on each.
function rpPine(ctx, x, base, hgt, col, snow) {
  const tiers = 4, wide = hgt * 0.46;
  ctx.fillStyle = col;
  ctx.fillRect(x - hgt * 0.035, base - hgt * 0.16, hgt * 0.07, hgt * 0.16);
  for (let i = 0; i < tiers; i++) {
    const top = base - hgt + i * hgt * 0.2, bot = top + hgt * 0.4, half = wide * (0.42 + i * 0.2);
    ctx.fillStyle = col;
    ctx.beginPath();
    ctx.moveTo(x, top);
    ctx.lineTo(x + half, bot);
    ctx.lineTo(x - half, bot);
    ctx.closePath();
    ctx.fill();
    ctx.fillStyle = snow;
    ctx.beginPath();
    ctx.moveTo(x - half, bot);
    ctx.quadraticCurveTo(x, bot - hgt * 0.09, x + half, bot);
    ctx.lineTo(x + half * 0.82, bot - hgt * 0.035);
    ctx.quadraticCurveTo(x, bot - hgt * 0.1, x - half * 0.82, bot - hgt * 0.035);
    ctx.closePath();
    ctx.fill();
    if (i === 0) {
      ctx.beginPath();
      ctx.moveTo(x, top - 1);
      ctx.lineTo(x + half * 0.38, top + hgt * 0.13);
      ctx.quadraticCurveTo(x, top + hgt * 0.1, x - half * 0.38, top + hgt * 0.13);
      ctx.closePath();
      ctx.fill();
    }
  }
}

// ---- snow over everything: far little flakes, nearer ones, crystals turning, big soft ones close up ----
const RP_SNOW = { flakes: [], w: 0, h: 0, dpr: 1, sprites: null, mx: null, my: null };
function rpSnowSprites() {
  const make = (size, draw) => {
    const c = document.createElement("canvas");
    c.width = c.height = size;
    draw(c.getContext("2d"), size);
    return c;
  };
  const soft = (inner, mid) => (g, s) => {
    const r = g.createRadialGradient(s / 2, s / 2, 0, s / 2, s / 2, s / 2);
    r.addColorStop(0, `rgba(255,255,255,${inner})`);
    r.addColorStop(0.5, `rgba(255,255,255,${mid})`);
    r.addColorStop(1, "rgba(255,255,255,0)");
    g.fillStyle = r;
    g.fillRect(0, 0, s, s);
  };
  return {
    dot: make(32, soft(1, 0.8)),
    bokeh: make(96, soft(0.5, 0.32)),
    crystal: make(64, (g, s) => {
      g.translate(s / 2, s / 2);
      g.strokeStyle = "#fff";
      g.lineCap = "round";
      g.lineWidth = s * 0.05;
      g.shadowColor = "rgba(200,235,255,.95)";
      g.shadowBlur = s * 0.1;
      for (let k = 0; k < 6; k++) {
        g.save();
        g.rotate((k * Math.PI) / 3);
        g.beginPath();
        g.moveTo(0, 0);
        g.lineTo(0, -s * 0.4);
        for (const [at, len] of [[0.24, 0.1], [0.13, 0.07]]) {
          g.moveTo(0, -s * at);
          g.lineTo(s * len, -s * (at + len));
          g.moveTo(0, -s * at);
          g.lineTo(-s * len, -s * (at + len));
        }
        g.stroke();
        g.restore();
      }
    }),
  };
}
function rpFlake(kind, z, anywhere) {
  const r = Math.random;
  return {
    kind, z, x: r(), y: anywhere ? r() : -0.06 - r() * 0.04, ph: r() * 6.28, sw: 0.4 + r() * 0.9, rot: r() * 6.28, vr: (r() - 0.5) * 1.4,
    size: kind === "bokeh" ? 18 + z * 24 : kind === "crystal" ? 9 + z * 7 : 0.9 + z * 2.6,
    vy: kind === "bokeh" ? 0.1 + r() * 0.05 : kind === "crystal" ? 0.06 + r() * 0.025 : 0.016 + z * 0.065 + r() * 0.01,
    // The little ones settle on the ground (at their own depth in it); the close ones fall past it.
    land: kind === "dot" ? RP_GROUND + 0.004 + r() * 0.07 : 1.12,
    a: kind === "bokeh" ? 0.1 + r() * 0.12 : kind === "crystal" ? 0.8 : 0.3 + z * 0.65,
  };
}
function rpSnowStart() {
  if (RP_SNOW.flakes.length) return;
  RP_SNOW.sprites = rpSnowSprites();
  const add = (n, kind, z0, z1) => {
    for (let i = 0; i < n; i++) RP_SNOW.flakes.push(rpFlake(kind, z0 + Math.random() * (z1 - z0), true));
  };
  add(120, "dot", 0, 0.35);
  add(70, "dot", 0.35, 0.8);
  add(12, "crystal", 0.6, 0.9);
  add(9, "bokeh", 0.9, 1);
}
function rpSnowDraw(now, dt) {
  const cv = $("rp-snow");
  if (!cv || !RP_SNOW.w || !RP_SNOW.sprites) return;
  const ctx = cv.getContext("2d");
  const { w, h, dpr, sprites, mx, my } = RP_SNOW;
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, w, h);
  if (RP_SNOW.off) return;   // (Settings > Winter limited)
  const t = now / 1000;
  const gust = Math.pow(Math.max(0, Math.sin(t * 0.13 + 1.3)), 6) * 1.5;
  const wind = Math.sin(t * 0.21) * 0.5 + Math.sin(t * 0.07) * 0.35 + gust;
  for (const f of RP_SNOW.flakes) {
    if (dt > 0) {
      f.y += f.vy * dt;
      f.x += (wind * 0.034 + Math.sin(t * f.sw + f.ph) * 0.012) * (0.35 + f.z) * dt;
      f.rot += f.vr * dt;
      // The pointer pushes the flakes near it away.
      if (mx !== null) {
        const dx = f.x * w - mx, dy = f.y * h - my, d2 = dx * dx + dy * dy;
        if (d2 < 8100 && d2 > 1) {
          const d = Math.sqrt(d2), push = (1 - d / 90) * 150 * dt * (0.4 + f.z);
          f.x += ((dx / d) * push) / w;
          f.y += ((dy / d) * push) / h;
        }
      }
      if (f.y > f.land) Object.assign(f, rpFlake(f.kind, f.z, false));
      if (f.x > 1.05) f.x -= 1.1;
      if (f.x < -0.05) f.x += 1.1;
    }
    const px = f.x * w, py = f.y * h, s = f.size;
    // (A settling flake fades as it lands.)
    const fade = f.kind === "dot" ? Math.min(1, Math.max(0, (f.land - f.y) / 0.012)) : 1;
    ctx.globalAlpha = f.a * fade;
    if (f.kind === "crystal") {
      ctx.save();
      ctx.translate(px, py);
      ctx.rotate(f.rot);
      ctx.drawImage(sprites.crystal, -s / 2, -s / 2, s, s);
      ctx.restore();
    } else {
      ctx.drawImage(f.kind === "bokeh" ? sprites.bokeh : sprites.dot, px - s, py - s, s * 2, s * 2);
    }
  }
  ctx.globalAlpha = 1;
}

// ---- the intro's level: a cube running through the snow ----
// Distances in blocks, times in seconds. The level is a loop, LENGTH blocks long; "jumps" are where the
// cube jumps by itself (when it's on the ground); pads and orbs throw it up as it passes.
const RP_RUN_PHYS = { G: 131.4, V: 23.5, PAD: 31.9, SPEED: 10.4, LENGTH: 44, DELAY: 1.7, TURN: 500 };
const RP_LEVEL = {
  spikes: [6, 11, 12, 25, 26, 27, 34, 35, 36],
  blocks: [[17, 3, 1]],              // [left, width, height]
  pads: [24],
  orbs: [[33.96, 2.6]],              // [centre, height of its centre]
  jumps: [4.6, 9.6, 15.3, 31.6],
};
// The level starts at 0 and loops from there; before it, `runup` blocks of empty ground, so the first
// spikes come in from past the right edge like the start of a real level.
function rpRunNew(runup = 24) {
  return { s: -runup, y: 4.2, vy: 0, ground: false, rot: 0, t: 0, speed: 0, orbLap: -1, pads: 0, orbs: 0, events: [] };
}
function rpRunFloor(lx) {
  let f = 0;
  for (const [bx, bw, bh] of RP_LEVEL.blocks) if (lx + 0.95 > bx && lx + 0.05 < bx + bw) f = Math.max(f, bh);
  return f;
}
// One step of the cube: it drops in, gets going, and from then on jumps where the level says.
function rpRunStep(st, dt) {
  const P = RP_RUN_PHYS;
  st.t += dt;
  st.speed = P.SPEED * Math.max(0, Math.min(1, (st.t - 0.3) / 0.25));
  const prev = rpMod(st.s, P.LENGTH);
  st.s += st.speed * dt;
  const lx = rpMod(st.s, P.LENGTH), lap = Math.floor(st.s / P.LENGTH);
  const started = st.s >= 0;   // (in the run-up: nothing to jump)
  const passed = (p) => started && (lx >= prev ? p > prev && p <= lx : p > prev || p <= lx);
  st.events.length = 0;
  // (A jump starts from its own spot even when that's partway through this step: the cube has been in
  // the air only since then. So the path is the same at any frame rate.)
  let air = dt;
  if (st.ground) {
    const j = RP_LEVEL.jumps.find(passed);
    if (j !== undefined) {
      st.vy = P.V;
      st.ground = false;
      st.events.push("jump");
      if (st.speed > 0) air = Math.min(dt, rpMod(lx - j, P.LENGTH) / st.speed);
    } else if (started && RP_LEVEL.pads.some((p) => lx + 0.9 > p + 0.1 && lx + 0.1 < p + 0.9)) {
      st.vy = P.PAD;
      st.ground = false;
      st.pads += 1;
      st.events.push("pad");
    }
  } else if (started && st.orbLap !== lap) {
    for (const [ox, oy] of RP_LEVEL.orbs) {
      const dx = lx + 0.5 - ox, dy = st.y + 0.5 - oy;
      if (dx * dx + dy * dy < 0.49) {
        st.vy = P.V;
        st.orbLap = lap;
        st.orbs += 1;
        st.events.push("orb");
      }
    }
  }
  st.y += st.vy * air - (P.G * air * air) / 2;
  st.vy -= P.G * air;
  const floor = started ? rpRunFloor(lx) : 0;
  if (st.y <= floor && st.vy <= 0) {
    if (!st.ground) st.events.push(st.vy < -8 ? "land" : "step");
    st.y = floor;
    st.vy = 0;
    st.ground = true;
  } else if (st.y > floor + 1e-4) {
    st.ground = false;
  }
  // Turning: half a turn a jump in the air, then flat on the ground.
  if (st.ground) st.rot += (Math.round(st.rot / 90) * 90 - st.rot) * Math.min(1, dt * 30);
  else st.rot += P.TURN * dt;
}
// What the cube is touching that it shouldn't ("" for nothing: the tests check it never does).
function rpRunHit(st) {
  if (st.s < -1) return "";
  const lx = rpMod(st.s, RP_RUN_PHYS.LENGTH);
  const x0 = lx + 0.1, x1 = lx + 0.9, y0 = st.y + 0.05, y1 = st.y + 0.95;
  for (const sx of RP_LEVEL.spikes) if (x1 > sx + 0.3 && x0 < sx + 0.7 && y0 < 0.55) return `spike at ${sx}`;
  for (const [bx, bw, bh] of RP_LEVEL.blocks) if (x1 > bx && x0 < bx + bw && y0 < bh - 0.08 && y1 > 0) return `block at ${bx}`;
  return "";
}

const RP_RUN = { st: null, cv: null, w: 0, h: 0, dpr: 1, B: 30, y0: 0, parts: [], dust: 0, trail: 0, wait: 0,
  padHit: { lap: -1, age: 9 }, orbHit: { lap: -1, age: 9 } };
function rpRunReset() {
  RP_RUN.st = rpRunNew();
  RP_RUN.wait = RP_RUN_PHYS.DELAY;
  RP_RUN.parts = [];
  RP_RUN.padHit = { lap: -1, age: 9 };
  RP_RUN.orbHit = { lap: -1, age: 9 };
}
function rpRunSize(stageW, stageH, dpr) {
  const cv = $("rp-runner");
  if (!cv) return;
  const B = Math.max(22, Math.min(42, stageH * 0.047));
  const ground = stageH * (1 - RP_GROUND);
  const h = Math.round(B * 6.6 + ground);
  cv.style.height = `${h}px`;
  cv.width = Math.round(stageW * dpr);
  cv.height = Math.round(h * dpr);
  Object.assign(RP_RUN, { cv, w: stageW, h, dpr, B, y0: h - ground });
  const stage = $("rp-stage");
  if (stage) stage.style.setProperty("--rp-run-h", `${h}px`);
}
function rpRunBurst(n, at, opts) {
  for (let i = 0; i < n; i++) {
    const r = Math.random;
    RP_RUN.parts.push({
      x: at.x + (r() - 0.5) * (opts.spread || 0.8), y: at.y, vx: opts.vx[0] + r() * (opts.vx[1] - opts.vx[0]), vy: opts.vy[0] + r() * (opts.vy[1] - opts.vy[0]),
      g: opts.g === undefined ? 14 : opts.g, age: 0, life: opts.life[0] + r() * (opts.life[1] - opts.life[0]), size: opts.size * (0.6 + r() * 0.8), col: opts.col, kind: opts.kind || "puff",
    });
  }
}
function rpRunEffects(st, dt) {
  const R = RP_RUN;
  // A stream of small squares behind it, in its colours.
  if (st.speed > 0) {
    R.trail -= dt;
    while (R.trail <= 0) {
      R.trail += 0.018;
      const r = Math.random;
      R.parts.push({ x: st.s + 0.15, y: st.y + 0.25 + r() * 0.5, vx: -1.5 - r() * 2, vy: (r() - 0.5) * 1.2, g: 0, age: 0,
        life: 0.22 + r() * 0.16, size: 0.1 + r() * 0.12, col: r() < 0.6 ? "#22b8ff" : "#ffc83d", kind: "bit" });
    }
  }
  R.padHit.age += dt;
  R.orbHit.age += dt;
  const lapNow = Math.floor(st.s / RP_RUN_PHYS.LENGTH);
  if (st.events.includes("pad")) R.padHit = { lap: lapNow, age: 0 };
  if (st.events.includes("orb")) R.orbHit = { lap: lapNow, age: 0 };
  for (const ev of st.events) {
    const foot = { x: st.s + 0.5, y: st.y };
    if (ev === "land") rpRunBurst(8, foot, { vx: [-2.5, 1.5], vy: [2, 5], life: [0.3, 0.5], size: 0.09, col: "#f4faff", g: 30 });
    if (ev === "jump") rpRunBurst(4, foot, { vx: [-2, 0], vy: [1, 3], life: [0.2, 0.35], size: 0.07, col: "#f4faff", g: 30 });
    if (ev === "pad") rpRunBurst(10, foot, { vx: [-1.5, 1.5], vy: [5, 12], life: [0.25, 0.4], size: 0.1, col: "#ffd23f", kind: "bit", g: 20 });
    if (ev === "orb") {
      const [ox, oy] = RP_LEVEL.orbs[0];
      const base = Math.floor(st.s / RP_RUN_PHYS.LENGTH) * RP_RUN_PHYS.LENGTH;
      R.parts.push({ x: base + ox, y: oy, vx: 0, vy: 0, g: 0, age: 0, life: 0.3, size: 0.4, col: "#ffd23f", kind: "ring" });
      rpRunBurst(8, { x: base + ox, y: oy - 0.1 }, { vx: [-4, 4], vy: [-3, 4], life: [0.2, 0.35], size: 0.1, col: "#ffd23f", kind: "bit", g: 10, spread: 0.3 });
    }
  }
  // Snow kicked up behind it as it runs.
  if (st.ground && st.speed > 0) {
    R.dust -= dt;
    if (R.dust <= 0) {
      R.dust = 0.07;
      rpRunBurst(1, { x: st.s - 0.05, y: st.y + 0.05 }, { vx: [-3, -1], vy: [1, 3], life: [0.2, 0.32], size: 0.06, col: "#f4faff", spread: 0.12, g: 30 });
    }
  }
  for (const p of R.parts) {
    p.age += dt;
    p.vy -= p.g * dt;
    p.x += p.vx * dt;
    p.y += p.vy * dt;
  }
  R.parts = R.parts.filter((p) => p.age < p.life);
}

function rpRunDraw(now, dt) {
  const R = RP_RUN, st = R.st;
  if (!R.cv || !st) {
    RPW.run = 0;
    return;
  }
  const ctx = R.cv.getContext("2d");
  ctx.setTransform(R.dpr, 0, 0, R.dpr, 0, 0);
  ctx.clearRect(0, 0, R.w, R.h);
  if (R.wait > 0) {
    R.wait -= dt;
    RPW.run = 0;
    st.s = -Math.ceil((R.w * 0.7) / R.B + 3);
    if (R.wait > 0) return;
  }
  if (dt > 0) {
    rpRunStep(st, dt);
    rpRunEffects(st, dt);
  }
  RPW.run = st.speed * R.B;
  const B = R.B, cx = R.w * 0.3, y0 = R.y0, t = now / 1000, L = RP_RUN_PHYS.LENGTH;
  const X = (wx) => cx + (wx - st.s) * B;
  const Y = (wy) => y0 - wy * B;
  const lap0 = Math.floor((st.s - cx / B - 2) / L), lap1 = Math.floor((st.s + (R.w - cx) / B + 2) / L);
  for (let lap = Math.max(0, lap0); lap <= lap1; lap++) {
    const base = lap * L;
    for (const [bx, bw, bh] of RP_LEVEL.blocks) rpRunBlock(ctx, X(base + bx), Y(bh), bw * B, bh * B, B);
    for (const sx of RP_LEVEL.spikes) rpRunSpike(ctx, X(base + sx), y0, B);
    for (const p of RP_LEVEL.pads) rpRunPad(ctx, X(base + p), y0, B, t, R.padHit.lap === lap ? R.padHit.age : 9);
    for (const [ox, oy] of RP_LEVEL.orbs) rpRunOrb(ctx, X(base + ox), Y(oy), B, t, R.orbHit.lap === lap ? R.orbHit.age : 9);
  }
  // Its shadow on the snow (smaller the higher it is).
  const floor = rpRunFloor(rpMod(st.s, L)), up = Math.min(1, (st.y - floor) / 4);
  ctx.fillStyle = `rgba(4,6,24,${0.38 * (1 - up)})`;
  ctx.beginPath();
  ctx.ellipse(X(st.s + 0.5), Y(floor) + B * 0.06, B * 0.5 * (1 - up * 0.5), B * 0.1 * (1 - up * 0.5), 0, 0, 6.283);
  ctx.fill();
  rpRunCube(ctx, X(st.s + 0.5), Y(st.y + 0.5), B, st.rot);
  // Snow puffs, sparks and the orb's ring.
  for (const p of R.parts) {
    const f = 1 - p.age / p.life;
    if (p.kind === "ring") {
      ctx.strokeStyle = `rgba(255,210,63,${f})`;
      ctx.lineWidth = Math.max(2, B * 0.08);
      ctx.beginPath();
      ctx.arc(X(p.x), Y(p.y), B * (0.5 + (1 - f) * 1.1), 0, 6.283);
      ctx.stroke();
    } else if (p.kind === "bit") {
      const sz = Math.max(1.5, B * p.size * (0.4 + 0.6 * f));
      ctx.fillStyle = p.col;
      ctx.globalAlpha = Math.min(1, f * 1.4);
      ctx.fillRect(Math.round(X(p.x) - sz / 2), Math.round(Y(p.y) - sz / 2), sz, sz);
      ctx.globalAlpha = 1;
    } else {
      ctx.fillStyle = p.col;
      ctx.globalAlpha = f * 0.9;
      ctx.beginPath();
      ctx.arc(X(p.x), Y(p.y), B * p.size * (0.7 + (1 - f) * 0.6), 0, 6.283);
      ctx.fill();
      ctx.globalAlpha = 1;
    }
  }
}

function rpRoundRect(ctx, x, y, w, h, r) {
  ctx.beginPath();
  if (ctx.roundRect) ctx.roundRect(x, y, w, h, r);
  else ctx.rect(x, y, w, h);
}
// The cube: a beveled tile (light top and left edges, dark bottom and right), a thick outline and a
// blue diamond with a glint in the middle.
function rpRunCube(ctx, x, y, B, rot) {
  const s = Math.round(B), h = s / 2, line = Math.max(2, Math.round(B * 0.085)), bev = Math.max(2, Math.round(B * 0.13));
  ctx.save();
  ctx.translate(x, y);
  ctx.rotate((rot * Math.PI) / 180);
  const o = -h + line, in1 = s - line * 2;
  ctx.fillStyle = "#11100f";
  ctx.fillRect(-h, -h, s, s);
  ctx.fillStyle = "#ffb627";
  ctx.fillRect(o, o, in1, in1);
  // The bevel: two flat light edges, two flat dark ones, meeting at the corners.
  ctx.fillStyle = "#ffd977";
  ctx.beginPath();
  ctx.moveTo(o, o);
  ctx.lineTo(o + in1, o);
  ctx.lineTo(o + in1 - bev, o + bev);
  ctx.lineTo(o + bev, o + bev);
  ctx.lineTo(o + bev, o + in1 - bev);
  ctx.lineTo(o, o + in1);
  ctx.closePath();
  ctx.fill();
  ctx.fillStyle = "#d9800b";
  ctx.beginPath();
  ctx.moveTo(o + in1, o + in1);
  ctx.lineTo(o, o + in1);
  ctx.lineTo(o + bev, o + in1 - bev);
  ctx.lineTo(o + in1 - bev, o + in1 - bev);
  ctx.lineTo(o + in1 - bev, o + bev);
  ctx.lineTo(o + in1, o);
  ctx.closePath();
  ctx.fill();
  // The diamond.
  const d = s * 0.27;
  ctx.beginPath();
  ctx.moveTo(0, -d);
  ctx.lineTo(d, 0);
  ctx.lineTo(0, d);
  ctx.lineTo(-d, 0);
  ctx.closePath();
  ctx.fillStyle = "#29c5ff";
  ctx.fill();
  ctx.lineWidth = Math.max(1.5, line * 0.8);
  ctx.lineJoin = "miter";
  ctx.strokeStyle = "#11100f";
  ctx.stroke();
  ctx.fillStyle = "#e6f9ff";
  ctx.beginPath();
  ctx.moveTo(-d * 0.18, -d * 0.62);
  ctx.lineTo(d * 0.12, -d * 0.32);
  ctx.lineTo(-d * 0.18, -d * 0.02);
  ctx.lineTo(-d * 0.48, -d * 0.32);
  ctx.closePath();
  ctx.fill();
  ctx.restore();
}
// A spike: dark, a light outline, a little snow on the tip.
function rpRunSpike(ctx, x, y0, B) {
  const w = B * 0.94, hgt = B * 0.94, l = x + (B - w) / 2, tip = l + w / 2;
  ctx.beginPath();
  ctx.moveTo(l, y0);
  ctx.lineTo(tip, y0 - hgt);
  ctx.lineTo(l + w, y0);
  ctx.closePath();
  ctx.fillStyle = "#0b0f22";
  ctx.fill();
  ctx.lineWidth = Math.max(1.5, B * 0.065);
  ctx.lineJoin = "miter";
  ctx.strokeStyle = "#e6f0ff";
  ctx.stroke();
  ctx.beginPath();
  ctx.moveTo(tip, y0 - hgt);
  ctx.lineTo(tip + w * 0.12, y0 - hgt * 0.75);
  ctx.lineTo(tip - w * 0.12, y0 - hgt * 0.75);
  ctx.closePath();
  ctx.fillStyle = "#ffffff";
  ctx.fill();
}
// A block: dark, a light outline and a square inside each, snow on top.
function rpRunBlock(ctx, x, top, w, hgt, B) {
  const line = Math.max(1.5, B * 0.065), n = Math.max(1, Math.round(w / B));
  ctx.fillStyle = "#0b0f22";
  ctx.fillRect(x, top, w, hgt);
  ctx.strokeStyle = "#e6f0ff";
  ctx.lineWidth = line;
  ctx.strokeRect(x + line / 2, top + line / 2, w - line, hgt - line);
  ctx.strokeStyle = "rgba(230,240,255,.32)";
  ctx.lineWidth = 1;
  for (let i = 0; i < n; i++) {
    const bx = x + i * B;
    ctx.strokeRect(Math.round(bx + B * 0.26) + 0.5, Math.round(top + B * 0.26) + 0.5, Math.round(B * 0.48), Math.round(Math.min(hgt, B) * 0.48));
    if (i) {
      ctx.beginPath();
      ctx.moveTo(Math.round(bx) + 0.5, top + line);
      ctx.lineTo(Math.round(bx) + 0.5, top + hgt - line);
      ctx.stroke();
    }
  }
  ctx.fillStyle = "#ffffff";
  ctx.fillRect(x - B * 0.05, top - B * 0.12, w + B * 0.1, B * 0.16);
  for (let i = 0; i < n; i++) ctx.fillRect(x + i * B + B * (0.25 + ((i * 0.37) % 0.4)), top + B * 0.04, B * 0.1, B * 0.12);
}
// A jump pad: a dark base with a yellow spring plate on it and two arrows blinking upwards. When the
// cube hits it the plate squashes down and springs back.
function rpRunPad(ctx, x, y0, B, t, hitAge) {
  const line = Math.max(1.5, B * 0.06), cx = x + B / 2;
  const squash = hitAge < 0.2 ? Math.sin((hitAge / 0.2) * Math.PI) : 0;
  const baseW = B * 0.86, baseH = B * 0.14, plateW = B * 0.74, plateH = B * 0.1;
  const plateY = y0 - baseH - plateH - B * 0.05 + squash * B * 0.05;
  ctx.fillStyle = "#11100f";
  ctx.beginPath();
  ctx.moveTo(cx - baseW / 2, y0);
  ctx.lineTo(cx - baseW / 2 + baseH, y0 - baseH);
  ctx.lineTo(cx + baseW / 2 - baseH, y0 - baseH);
  ctx.lineTo(cx + baseW / 2, y0);
  ctx.closePath();
  ctx.fill();
  ctx.fillStyle = "#3a3f55";
  ctx.fillRect(cx - B * 0.08, plateY + plateH, B * 0.16, y0 - baseH - plateY - plateH);   // (the spring under the plate)
  ctx.fillStyle = "#ffcf2e";
  ctx.fillRect(cx - plateW / 2, plateY, plateW, plateH);
  ctx.lineWidth = line;
  ctx.strokeStyle = "#11100f";
  ctx.strokeRect(cx - plateW / 2, plateY, plateW, plateH);
  // Arrows: one after the other, going up and fading.
  ctx.strokeStyle = "#ffcf2e";
  ctx.lineWidth = Math.max(1.5, B * 0.06);
  ctx.lineCap = "square";
  for (let k = 0; k < 2; k++) {
    const ph = (t * 1.8 + k * 0.5) % 1, ay = plateY - B * 0.12 - ph * B * 0.42, aw = B * 0.16;
    ctx.globalAlpha = Math.sin(ph * Math.PI);
    ctx.beginPath();
    ctx.moveTo(cx - aw, ay + aw * 0.7);
    ctx.lineTo(cx, ay);
    ctx.lineTo(cx + aw, ay + aw * 0.7);
    ctx.stroke();
  }
  ctx.globalAlpha = 1;
  ctx.lineCap = "butt";
}
// An orb: a yellow ball with a black outline inside a turning dashed ring. It stays as it is after a hit
// (a quick pulse, and a ring going out).
function rpRunOrb(ctx, x, y, B, t, hitAge) {
  const pulse = hitAge < 0.18 ? 1 + 0.25 * Math.sin((hitAge / 0.18) * Math.PI) : 1;
  const r = B * 0.3 * pulse;
  ctx.save();
  ctx.translate(x, y);
  ctx.rotate(t * 1.4);
  ctx.lineWidth = Math.max(2, B * 0.07);
  ctx.strokeStyle = "#ffcf2e";
  ctx.setLineDash([B * 0.16, B * 0.1]);
  ctx.beginPath();
  ctx.arc(0, 0, r * 1.55, 0, 6.283);
  ctx.stroke();
  ctx.setLineDash([]);
  ctx.restore();
  ctx.fillStyle = "#ffcf2e";
  ctx.beginPath();
  ctx.arc(x, y, r, 0, 6.283);
  ctx.fill();
  ctx.lineWidth = Math.max(2, B * 0.07);
  ctx.strokeStyle = "#11100f";
  ctx.stroke();
  ctx.fillStyle = "#fff3c4";
  ctx.beginPath();
  ctx.arc(x - r * 0.32, y - r * 0.32, r * 0.22, 0, 6.283);
  ctx.fill();
}
