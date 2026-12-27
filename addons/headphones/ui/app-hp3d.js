// GD Quiet page script: the 3D headphones on the Headphones add-on's tab.
//
// Every model is built here from simple shapes (turned ear cups, a swept headband,
// cushions, buttons), shaped after photos of the real headphones: the cups hang straight
// from the band's hinges, the band is one smooth arc. Drawn with three.js (addons/headphones/vendor/three.min.js, MIT), which is only
// loaded when the Headphones tab is first opened. Drag to turn them, scroll to zoom,
// click their buttons. Each noise mode has its own effect: sound waves stopped at the
// cups (noise cancelling), let through (ambient sound), or none (off).

const HP3D = (() => {
  let three = null;          // the THREE namespace once loaded
  let loading = null;
  let renderer = null, scene = null, camera = null, envMap = null;
  let host = null, canvas = null, tip = null, floor = null;
  let stage = null;          // holds the model (turned by dragging)
  let current = null;        // { group, parts, info }
  let fx = null;             // the mode effect (waves, shields)
  let raf = 0, running = false, last = 0, clock = 0;
  let drift = 0;             // the clock of what moves by itself: it stops when less motion is wanted
  const lessMotion = window.matchMedia ? window.matchMedia("(prefers-reduced-motion: reduce)") : { matches: false };
  let mode = "off", level = 10, connected = false, onAction = null;
  let shown = { id: "", color: "" };
  // Earbuds open their case the first time each pair is shown: the lid swings open, then
  // the buds lift out to where they float. (intro: { t, dur } while it plays)
  let intro = null;
  const introPlayed = new Set();
  let fxGate = 1;   // the mode effects fade in after the opening
  const view = { yaw: -0.16, pitch: 0.1, dist: 44, tYaw: -0.16, tPitch: 0.1, tDist: 44, vYaw: 0, idleAt: 0, fit: 44 };
  const pointer = { down: false, x: 0, y: 0, moved: 0, id: null, hover: null };
  const picks = [];          // meshes you can click, each with userData.action

  // ---------- models and colors ----------

  const MODELS = {
    // (Shaped after the real ones: Sony WH-1000XM4 and XM5, Soundcore Life Q30, Galaxy Buds2
    // Pro, Sony WF-1000XM5. The third color is each one's accent: Sony's gold, Soundcore's
    // rose gold, the WF-1000XM5's copper.)
    "sony-classic": { kind: "overear", label: "Sony WH-1000XM4", style: "classic", view: { yaw: 0.7, pitch: 0.14, fov: 40, zoom: 0.78 },
      colors: { black: ["#2f2f33", "#29292c", "#c48a46"], silver: ["#d6d0c4", "#cbc4b7", "#b38f5b"], blue: ["#222c44", "#273149", "#b08d5e"] } },
    "sony-sleek": { kind: "overear", label: "Sony WH-1000XM5", style: "sleek", view: { yaw: 0.7, pitch: 0.14, fov: 40, zoom: 0.78 },
      colors: { black: ["#202022", "#2a2a2c", "#4a4c52"], silver: ["#e4e0d8", "#d4cfc5", "#bdb8af"], blue: ["#26324a", "#2c3955", "#3d4a66"] } },
    "soundcore": { kind: "overear", label: "Soundcore Life Q30", style: "fork", view: { yaw: 0.7, pitch: 0.14, fov: 40, zoom: 0.78 },
      colors: { black: ["#18191b", "#232427", "#c9997f"], blue: ["#2a4d7a", "#1d2f4a", "#d6dbe3"], pink: ["#e8b8c0", "#d9a3ad", "#f3e3e6"] } },
    "buds-round": { kind: "earbuds", label: "Samsung Galaxy Buds2 Pro", style: "round", view: { yaw: 0, pitch: 0.95, zoom: 1.3 },
      colors: { graphite: ["#3a3a3d", "#47474a", "#28282a"], white: ["#eeeeec", "#f6f6f4", "#d4d4cf"], purple: ["#b7a6d6", "#cbbde6", "#9d8fbc"] } },
    "buds-disc": { kind: "earbuds", label: "Sony WF-1000XM5", style: "disc", view: { yaw: 0.55, pitch: 0.62, zoom: 1.08 },
      colors: { black: ["#1d1d1f", "#2a2a2c", "#b07a52"], silver: ["#e2ddd3", "#f1ede6", "#c2a67c"] } },
  };

  // ---------- loading three.js (only when the tab is opened) ----------

  function load() {
    if (three) return Promise.resolve(three);
    if (loading) return loading;
    loading = new Promise((resolve, reject) => {
      if (window.THREE) { three = window.THREE; resolve(three); return; }
      const s = document.createElement("script");
      s.src = "addons/headphones/vendor/three.min.js";   // (the add-on's own copy)
      s.onload = () => { three = window.THREE; resolve(three); };
      s.onerror = () => { loading = null; reject(new Error("three.js didn't load")); };
      document.head.appendChild(s);
    });
    return loading;
  }

  // ---------- setup ----------

  async function mount(el) {
    host = el;
    await load();
    if (renderer) {
      host.appendChild(canvas);
      host.appendChild(tip);
      resize();
      return true;
    }
    const T = three;
    // Colors written as "#1c1c1e" are sRGB: convert them (three.js 0.149 doesn't by default).
    if (T.ColorManagement) T.ColorManagement.legacyMode = false;
    try {
      renderer = new T.WebGLRenderer({ antialias: true, alpha: true, powerPreference: "low-power", preserveDrawingBuffer: true });
    } catch (_) {
      return false;   // no WebGL: the tab shows the controls without the model
    }
    renderer.setPixelRatio(Math.min(2, window.devicePixelRatio || 1));
    renderer.outputEncoding = T.sRGBEncoding;
    renderer.toneMapping = T.ACESFilmicToneMapping;
    renderer.toneMappingExposure = 0.95;
    renderer.physicallyCorrectLights = true;
    // Soft real shadows: the headband on the cups, the buds on their case, all of it on the floor.
    renderer.shadowMap.enabled = true;
    renderer.shadowMap.type = T.PCFSoftShadowMap;
    canvas = renderer.domElement;
    canvas.className = "hp3d-canvas";
    canvas.setAttribute("aria-label", "3D headphones: drag to turn, click a button to use it");
    canvas.tabIndex = 0;
    tip = document.createElement("div");
    tip.className = "hp3d-tip";
    tip.hidden = true;
    host.appendChild(canvas);
    host.appendChild(tip);

    scene = new T.Scene();
    camera = new T.PerspectiveCamera(32, 1, 0.5, 400);
    envMap = studioEnvironment();
    scene.environment = envMap;

    scene.add(new T.HemisphereLight(0xffffff, 0x343436, 0.55));
    const key = new T.DirectionalLight(0xffffff, 2.1);
    key.position.set(12, 28, 20);
    key.castShadow = true;
    key.shadow.mapSize.set(2048, 2048);
    Object.assign(key.shadow.camera, { left: -24, right: 24, top: 24, bottom: -24, near: 2, far: 90 });
    key.shadow.bias = -0.0004;
    key.shadow.normalBias = 0.03;
    key.shadow.radius = 5;
    scene.add(key);
    const rim = new T.DirectionalLight(0xe4e8ec, 1.4);
    rim.position.set(-22, 10, -18);
    scene.add(rim);
    const fill = new T.DirectionalLight(0xffe8d0, 0.35);
    fill.position.set(-10, -6, 20);
    scene.add(fill);

    stage = new T.Group();
    scene.add(stage);
    scene.add(groundShadow());
    // The floor only shows the model's shadow (it's otherwise see-through).
    floor = new T.Mesh(new T.PlaneGeometry(80, 80), new T.ShadowMaterial({ opacity: 0.32 }));
    floor.rotation.x = -Math.PI / 2;
    floor.receiveShadow = true;
    floor.name = "shadow";
    scene.add(floor);

    bindPointer();
    resize();
    if (window.ResizeObserver) new ResizeObserver(resize).observe(host);
    return true;
  }

  // A small lit "studio" for reflections: a dark room with soft light panels.
  function studioEnvironment() {
    const T = three;
    const room = new T.Scene();
    const box = new T.Mesh(new T.BoxGeometry(60, 40, 60), new T.MeshBasicMaterial({ color: 0x404042, side: T.BackSide }));
    room.add(box);
    const panel = (w, h, color, x, y, z, ry, rx = 0) => {
      const m = new T.Mesh(new T.PlaneGeometry(w, h), new T.MeshBasicMaterial({ color, side: T.DoubleSide }));
      m.position.set(x, y, z);
      m.rotation.set(rx, ry, 0);
      room.add(m);
    };
    panel(30, 14, 0xffffff, 0, 19, 0, 0, Math.PI / 2);          // top softbox
    panel(30, 40, 0xc9cdd5, 6, 0, 29, Math.PI);                 // a big soft one in front, floor to ceiling
    panel(18, 24, 0xf2f2f2, -29, 4, 6, Math.PI / 2);            // left
    panel(14, 20, 0xfff1e0, 29, 2, -8, -Math.PI / 2);           // right, warm
    panel(40, 6, 0x8a8a8c, 0, -4, -29, 0);                      // a soft strip behind
    const pm = new T.PMREMGenerator(renderer);
    const tex = pm.fromScene(room, 0.03).texture;
    pm.dispose();
    return tex;
  }

  // A soft round shadow under the model (cheaper and softer than real shadows).
  function groundShadow() {
    const T = three;
    const c = document.createElement("canvas");
    c.width = c.height = 256;
    const g = c.getContext("2d");
    const grad = g.createRadialGradient(128, 128, 8, 128, 128, 128);
    grad.addColorStop(0, "rgba(0,0,0,0.55)");
    grad.addColorStop(0.5, "rgba(0,0,0,0.22)");
    grad.addColorStop(1, "rgba(0,0,0,0)");
    g.fillStyle = grad;
    g.fillRect(0, 0, 256, 256);
    const tex = new T.CanvasTexture(c);
    const m = new T.Mesh(new T.PlaneGeometry(30, 18), new T.MeshBasicMaterial({ map: tex, transparent: true, depthWrite: false }));
    m.rotation.x = -Math.PI / 2;
    m.position.y = -9.6;
    m.name = "shadow-blob";
    return m;
  }

  function resize() {
    if (!renderer || !host) return;
    const w = Math.max(10, host.clientWidth), h = Math.max(10, host.clientHeight);
    renderer.setSize(w, h, false);
    canvas.style.width = "100%";
    canvas.style.height = "100%";
    camera.aspect = w / h;
    camera.updateProjectionMatrix();
    frame(true);
  }

  // ---------- materials ----------

  function materials(colors) {
    const T = three;
    const [body, soft, accent] = colors;
    return {
      shell: new T.MeshPhysicalMaterial({ color: body, roughness: 0.5, metalness: 0, clearcoat: 0.25, clearcoatRoughness: 0.55, envMapIntensity: 1.25 }),
      matte: new T.MeshPhysicalMaterial({ color: body, roughness: 0.66, metalness: 0, envMapIntensity: 1.1 }),
      leather: new T.MeshPhysicalMaterial({ color: soft, roughness: 0.6, metalness: 0, sheen: 0.6, sheenRoughness: 0.5, sheenColor: new T.Color(0xffffff), envMapIntensity: 0.55, side: T.DoubleSide }),
      cloth: new T.MeshStandardMaterial({ color: 0x111215, roughness: 1, metalness: 0, side: T.DoubleSide }),
      clothInside: new T.MeshStandardMaterial({ color: 0x0c0d0f, roughness: 1, metalness: 0, side: T.BackSide }),
      metal: new T.MeshPhysicalMaterial({ color: accent, roughness: 0.28, metalness: 1, envMapIntensity: 1.2 }),
      steel: new T.MeshPhysicalMaterial({ color: 0x6d7179, roughness: 0.32, metalness: 1, envMapIntensity: 1.1 }),
      accent: new T.MeshPhysicalMaterial({ color: accent, roughness: 0.4, metalness: 0.6, clearcoat: 0.6, envMapIntensity: 1 }),
      button: new T.MeshPhysicalMaterial({ color: body, roughness: 0.35, metalness: 0.1, clearcoat: 0.8, emissive: new T.Color(0x000000) }),
      gloss: new T.MeshPhysicalMaterial({ color: body, roughness: 0.18, metalness: 0.05, clearcoat: 1, clearcoatRoughness: 0.08, envMapIntensity: 1.3 }),
      dark: new T.MeshStandardMaterial({ color: 0x050506, roughness: 0.6, metalness: 0.2 }),
      inside: new T.MeshStandardMaterial({ color: new T.Color(body).multiplyScalar(0.72), roughness: 0.85, metalness: 0 }),
      tip: new T.MeshPhysicalMaterial({ color: soft, roughness: 0.9, metalness: 0, transmission: 0, sheen: 0.4 }),
      led: new T.MeshBasicMaterial({ color: 0x1b1d20 }),
    };
  }

  // ---------- geometry helpers ----------

  // A rounded-rectangle outline (w x h, corner r), for sweeping along a curve.
  function roundedRect(w, h, r, seg = 4) {
    const pts = [];
    const corners = [[w / 2 - r, h / 2 - r, 0], [-w / 2 + r, h / 2 - r, Math.PI / 2], [-w / 2 + r, -h / 2 + r, Math.PI], [w / 2 - r, -h / 2 + r, Math.PI * 1.5]];
    corners.forEach(([cx, cy, a0]) => {
      for (let i = 0; i <= seg; i++) {
        const a = a0 + (i / seg) * (Math.PI / 2);
        pts.push([cx + Math.cos(a) * r, cy + Math.sin(a) * r]);
      }
    });
    return pts;
  }

  // Sweeps an outline (u across the curve, v along z) along a curve in the x-y plane.
  // `scale(t)` can taper it along the way. Ends are capped.
  function sweep(curve, outline, steps = 96, scale = () => 1) {
    const T = three;
    const pos = [], idx = [];
    const n = outline.length;
    const zAxis = new T.Vector3(0, 0, 1);
    for (let i = 0; i <= steps; i++) {
      const t = i / steps;
      const p = curve.getPoint(t);
      const tan = curve.getTangent(t).normalize();
      const nor = new T.Vector3().crossVectors(zAxis, tan).normalize();
      const s = scale(t);
      outline.forEach(([u, v]) => {
        pos.push(p.x + nor.x * u * s, p.y + nor.y * u * s, p.z + v * s);
      });
    }
    for (let i = 0; i < steps; i++) {
      for (let j = 0; j < n; j++) {
        const a = i * n + j, b = i * n + ((j + 1) % n), c = (i + 1) * n + j, d = (i + 1) * n + ((j + 1) % n);
        idx.push(a, c, b, b, c, d);
      }
    }
    // caps
    [0, steps].forEach((ring, k) => {
      const center = pos.length / 3;
      const p = curve.getPoint(ring / steps);
      pos.push(p.x, p.y, p.z);
      for (let j = 0; j < n; j++) {
        const a = ring * n + j, b = ring * n + ((j + 1) % n);
        if (k === 0) idx.push(center, b, a); else idx.push(center, a, b);
      }
    });
    const g = new T.BufferGeometry();
    g.setAttribute("position", new T.Float32BufferAttribute(pos, 3));
    g.setIndex(idx);
    g.computeVertexNormals();
    return g;
  }

  // A turned shape (profile of [radius, height] points) with its axis along x.
  function turned(profile, segs = 64, oval = 1) {
    const T = three;
    const g = new T.LatheGeometry(profile.map(([r, y]) => new T.Vector2(r, y)), segs);
    g.rotateZ(-Math.PI / 2);          // lathe axis y -> x
    g.scale(1, oval, 1);
    g.computeVertexNormals();
    return g;
  }

  function roundedBox(w, h, d, r) {
    const T = three;
    const shape = new T.Shape();
    const x = -w / 2, y = -h / 2;
    shape.moveTo(x + r, y);
    shape.lineTo(x + w - r, y);
    shape.quadraticCurveTo(x + w, y, x + w, y + r);
    shape.lineTo(x + w, y + h - r);
    shape.quadraticCurveTo(x + w, y + h, x + w - r, y + h);
    shape.lineTo(x + r, y + h);
    shape.quadraticCurveTo(x, y + h, x, y + h - r);
    shape.lineTo(x, y + r);
    shape.quadraticCurveTo(x, y, x + r, y);
    const bevel = Math.min(r * 0.8, d * 0.4);
    const g = new T.ExtrudeGeometry(shape, { depth: d - bevel * 2, bevelEnabled: true, bevelThickness: bevel, bevelSize: bevel, bevelSegments: 6, curveSegments: 16 });
    g.translate(0, 0, -(d - bevel * 2) / 2);
    g.computeVertexNormals();
    return g;
  }

  // Fine concentric rings (a touch panel's brushed look), drawn once.
  let ringTex = null;
  function ringTexture() {
    if (ringTex) return ringTex;
    const c = document.createElement("canvas");
    c.width = c.height = 256;
    const g = c.getContext("2d");
    g.fillStyle = "#fff";
    g.fillRect(0, 0, 256, 256);
    for (let r = 4; r < 128; r += 3) {
      g.strokeStyle = `rgba(0,0,0,${0.05 + (r % 2) * 0.03})`;
      g.beginPath();
      g.arc(128, 128, r, 0, Math.PI * 2);
      g.stroke();
    }
    ringTex = new three.CanvasTexture(c);
    ringTex.encoding = three.sRGBEncoding;
    return ringTex;
  }

  // A printed mark (a logo's lettering, an emblem) on a transparent plane, w x h.
  function printed(draw, w, h, px = 512) {
    const T = three;
    const c = document.createElement("canvas");
    c.width = px;
    c.height = Math.round(px * h / w);
    draw(c.getContext("2d"), c.width, c.height);
    const tex = new T.CanvasTexture(c);
    tex.encoding = T.sRGBEncoding;
    tex.anisotropy = 4;
    // (A little light of its own: printed metallic ink went black under the studio lights.)
    const mat = new T.MeshStandardMaterial({ map: tex, emissiveMap: tex, emissive: new T.Color(0xffffff), emissiveIntensity: 0.5,
      transparent: true, roughness: 0.45, metalness: 0.25, depthWrite: false });
    return new T.Mesh(new T.PlaneGeometry(w, h), mat);
  }

  function lettering(text, color, w, h, weight = 700, family = '"Segoe UI", Arial, sans-serif') {
    return printed((g, cw, ch) => {
      g.fillStyle = color;
      g.textAlign = "center";
      g.textBaseline = "middle";
      g.font = `${weight} ${Math.round(ch * 0.78)}px ${family}`;
      if ("letterSpacing" in g) g.letterSpacing = `${Math.round(ch * 0.08)}px`;
      g.fillText(text, cw / 2, ch / 2 + ch * 0.04);
    }, w, h);
  }

  function mesh(geo, mat, name) {
    const m = new three.Mesh(geo, mat);
    if (name) m.name = name;
    return m;
  }

  // A clickable control: a small pill or dot that lights up under the pointer.
  function control(action, label, geo, mat, normal) {
    const m = mesh(geo, mat.clone(), action);
    m.userData.action = action;
    m.userData.label = label;
    m.userData.normal = normal ? normal.clone().normalize() : new three.Vector3(0, 0, 1);
    picks.push(m);
    return m;
  }

  // ---------- the models (1 unit = 10 mm) ----------

  const sgnPow = (v, p) => Math.sign(v) * Math.pow(Math.abs(v), p);
  const smooth = (e0, e1, x) => { const t = Math.max(0, Math.min(1, (x - e0) / (e1 - e0))); return t * t * (3 - 2 * t); };
  const mix = (a, b, t) => a + (b - a) * t;

  // An ear cup's outline as you look at its outer face: half width a (front to back), half
  // height b, squareness n (2 = an oval), and egg (> 0: narrower at the top). phi is numbered
  // the way LatheGeometry numbers it; the seam sits at the back, where it doesn't show.
  function outline(O) {
    return (phi) => {
      const y = O.b * sgnPow(Math.sin(phi), 2 / O.n);
      let z = O.a * sgnPow(-Math.cos(phi), 2 / O.n);
      z *= 1 - (O.egg || 0) * (y / O.b);
      return [y, z];
    };
  }

  // A shell on the outline: profile [[s, x], ...] from the middle of the outer face (s = 0) out
  // to the outline (s = 1), x going deeper toward the head. Outer face toward -x.
  function shellOn(O, profile, segs = 112) {
    const T = three;
    const g = new T.LatheGeometry(profile.map(([s, x]) => new T.Vector2(Math.max(s, 1e-4), x)), segs);
    const f = outline(O);
    const p = g.attributes.position;
    for (let i = 0; i < p.count; i++) {
      const X = p.getX(i), Y = p.getY(i), Z = p.getZ(i);
      const r = Math.hypot(X, Z), phi = Math.atan2(X, Z);
      const [oy, oz] = f(phi);
      p.setXYZ(i, Y, r * oy, r * oz);
    }
    g.computeVertexNormals();
    return g;
  }

  // A ring swept round the outline (a cushion, a rim): section [[u, v], ...], closed, u outward
  // from the outline scaled by k, v deeper (x), starting at x0.
  function ringOn(O, k, x0, section, segs = 112) {
    const T = three;
    const f = outline(O);
    const pos = [], idx = [];
    const n = section.length;
    for (let i = 0; i <= segs; i++) {
      const phi = (i / segs) * Math.PI * 2;
      const [y, z] = f(phi);
      const [y2, z2] = f(phi + 0.002);
      const [y0, z0] = f(phi - 0.002);
      let ty = y2 - y0, tz = z2 - z0;
      const tl = Math.hypot(ty, tz) || 1;
      ty /= tl; tz /= tl;
      let ny = tz, nz = -ty;
      if (ny * y + nz * z < 0) { ny = -ny; nz = -nz; }
      section.forEach(([u, v]) => pos.push(x0 + v, y * k + ny * u, z * k + nz * u));
    }
    for (let i = 0; i < segs; i++) {
      for (let j = 0; j < n; j++) {
        const a = i * n + j, b = i * n + ((j + 1) % n), c = (i + 1) * n + j, d = (i + 1) * n + ((j + 1) % n);
        idx.push(a, b, c, b, d, c);
      }
    }
    const g = new T.BufferGeometry();
    g.setAttribute("position", new T.Float32BufferAttribute(pos, 3));
    g.setIndex(idx);
    g.computeVertexNormals();
    return g;
  }

  // A plump cushion's cross-section: W wide (u from -W to 0: the outline is its outer edge),
  // H thick (v from 0 to H), squarer with lower `round`, swelling outward by `bulge`.
  function padSection(W, H, round = 0.62, bulge = 0.18, segs = 36) {
    const pts = [];
    for (let i = 0; i < segs; i++) {
      const t = (i / segs) * Math.PI * 2;
      const c = Math.cos(t), s = Math.sin(t);
      const swell = 1 + bulge * Math.max(0, Math.sin(Math.PI * (0.5 + 0.5 * s)));
      const u = -W / 2 + (W / 2) * sgnPow(c, round) * (c > 0 ? swell : 1);
      const v = H / 2 + (H / 2) * sgnPow(s, round);
      pts.push([u, v]);
    }
    return pts;
  }

  // Sweeps a cross-section that changes along the way: section(t) gives [[u, v], ...] (always
  // the same number of points), u outward from the curve (in the x-y plane), v along z.
  function sweepVar(curve, steps, section) {
    const T = three;
    const pos = [], idx = [];
    const zAxis = new T.Vector3(0, 0, 1);
    let n = 0;
    for (let i = 0; i <= steps; i++) {
      const t = i / steps;
      const p = curve.getPointAt(t);
      const tan = curve.getTangentAt(t).normalize();
      const nor = new T.Vector3().crossVectors(zAxis, tan).normalize();
      const sec = section(t);
      n = sec.length;
      sec.forEach(([u, v]) => pos.push(p.x + nor.x * u, p.y + nor.y * u, p.z + v));
    }
    for (let i = 0; i < steps; i++) {
      for (let j = 0; j < n; j++) {
        const a = i * n + j, b = i * n + ((j + 1) % n), c = (i + 1) * n + j, d = (i + 1) * n + ((j + 1) % n);
        idx.push(a, c, b, b, c, d);
      }
    }
    [0, steps].forEach((ring, k) => {
      const center = pos.length / 3;
      let cx = 0, cy = 0, cz = 0;
      for (let j = 0; j < n; j++) { cx += pos[(ring * n + j) * 3]; cy += pos[(ring * n + j) * 3 + 1]; cz += pos[(ring * n + j) * 3 + 2]; }
      pos.push(cx / n, cy / n, cz / n);
      for (let j = 0; j < n; j++) {
        const a = ring * n + j, b = ring * n + ((j + 1) % n);
        if (k === 0) idx.push(center, b, a); else idx.push(center, a, b);
      }
    });
    const g = new T.BufferGeometry();
    g.setAttribute("position", new T.Float32BufferAttribute(pos, 3));
    g.setIndex(idx);
    g.computeVertexNormals();
    return g;
  }

  // A rounded rectangle section (thickness t across u, width w along v, corners r), with a
  // fixed point count so sections of different sizes can be blended along a sweep.
  function rrSection(t, w, r, seg = 5) {
    return roundedRect(t, w, Math.min(r, t / 2 - 0.001, w / 2 - 0.001), seg);
  }

  // A rounded footprint (top view) extruded up: w wide (x), d deep (z), h high, squareness n,
  // its edges rounded by bevel. Bottom at y = 0.
  function puck(w, d, h, n, bevel, segs = 96) {
    const T = three;
    const shape = new T.Shape();
    const ww = w / 2 - bevel, dd = d / 2 - bevel;
    for (let i = 0; i <= segs; i++) {
      const t = (i / segs) * Math.PI * 2;
      const x = ww * sgnPow(Math.cos(t), 2 / n), z = dd * sgnPow(Math.sin(t), 2 / n);
      if (i === 0) shape.moveTo(x, z); else shape.lineTo(x, z);
    }
    const g = new T.ExtrudeGeometry(shape, { depth: Math.max(0.01, h - bevel * 2), bevelEnabled: true, bevelThickness: bevel,
      bevelSize: bevel, bevelSegments: 16, curveSegments: segs });
    g.rotateX(Math.PI / 2);          // extruded along -y from 0: put it upright
    g.translate(0, h - bevel, 0);
    g.computeVertexNormals();
    return g;
  }

  // A turned shape on a rounded footprint (top view: w wide, d deep, squareness n), profile
  // [[s, y], ...] from the middle of the bottom outward and up: an earbud case or its lid.
  function tub(w, d, n, profile, segs = 112) {
    const T = three;
    const g = new T.LatheGeometry(profile.map(([s, y]) => new T.Vector2(Math.max(s, 1e-4), y)), segs);
    const p = g.attributes.position;
    for (let i = 0; i < p.count; i++) {
      const X = p.getX(i), Y = p.getY(i), Z = p.getZ(i);
      const r = Math.hypot(X, Z), phi = Math.atan2(X, Z);
      // (turned half round: the lathe's seam goes at the back, out of sight)
      p.setXYZ(i, -r * (w / 2) * sgnPow(Math.sin(phi), 2 / n), Y, -r * (d / 2) * sgnPow(Math.cos(phi), 2 / n));
    }
    g.computeVertexNormals();
    return g;
  }

  // ---------- over-ear headphones ----------

  // Each over-ear model's shape, worked out from photos of the real ones. Units: 1 = 10 mm.
  // The cups hang straight down from the ends of the band, facing each other (as they sit on a
  // stand). The band is one smooth arc: a straight slider arm up out of each cup's hinge, then
  // a curve over the top (a superellipse: squareness n), the same on both sides.
  //   O: the cup's outline as you look at its outer face; shell: its profile from the middle of
  //   the face out and back; depth: how deep the shell is; pad: the cushion; gap: half the space
  //   between the two cushions; yoke: how the band holds the cup; band: z (front/back: + is the
  //   front), straight (the slider arm's straight part), top (the height of its middle line),
  //   n, and its cross-sections along the way.
  const OVEREAR = {
    // Sony WH-1000XM4: a big egg-shaped cup whose outer face is a flat round touch plate set in
    // a frame (wider at the top, where the copper microphone slit is); a plump cushion; a hinge
    // block on top of each cup, centered, the flat slider arm coming out of it; plastic down the
    // sides of the band and a leather-covered padded section over the top.
    classic: {
      O: { a: 3.2, b: 3.85, n: 2.1, egg: 0.06 },
      shell: [[0, 0.03], [0.8, 0.03], [0.86, 0.05], [0.91, 0.1], [0.95, 0.2], [0.98, 0.38], [0.995, 0.65], [1.0, 1.0], [1.0, 1.6], [0.99, 2.2]],
      depth: 2.2, pad: { W: 1.75, H: 2.5, k: 1.03, round: 0.56, bulge: 0.24 },
      gap: 4.9,
      plate: { a: 0.8, b: 0.72, y: -0.08, z: 0.02 },
      yoke: { kind: "block", top: 1.2 },
      band: { z: 0, straight: 1.35, top: 13.4, n: 2.25, arm: { len: 0.85, t: 0.42, w: 2.2 },
        core: { t: 0.52, w: 2.7 }, sleeve: { from: 0.27, t: 1.22, w: 2.95, out: 0.08 } },
    },
    // Sony WH-1000XM5: a taller, smoother cup, narrower at the top, with a large flat oval on
    // its face and a deep, softly rounded shell; a slim cushion. A thin bar (SONY on it) rises
    // out of a slot toward the back of each cup's top into a rounded collar, and the band (one
    // soft padded piece, round-edged) carries on from the collars over the top.
    sleek: {
      O: { a: 3.3, b: 3.95, n: 2.2, egg: 0.1 },
      shell: [[0, 0], [0.62, 0.02], [0.7, 0.06], [0.78, 0.15], [0.86, 0.33], [0.93, 0.62], [0.975, 1.0], [0.995, 1.5], [1.0, 2.0], [0.99, 2.6]],
      depth: 2.6, pad: { W: 1.7, H: 2.4, k: 1.012, round: 0.78, bulge: 0.1 },
      gap: 4.7,
      panel: { a: 0.76, b: 0.68, y: -0.1, z: 0.05 },
      yoke: { kind: "slot" },
      band: { z: -1.2, straight: 2.45, top: 13.6, n: 2.1, arm: { len: 1.75, t: 0.46, w: 0.95, r: 0.2 },
        collar: { len: 0.55, t: 1.0, w: 1.55 }, core: { t: 1.16, w: 2.1, tEnd: 1.0, wEnd: 1.75 } },
    },
    // Soundcore Life Q30: a big round cup with a raised round plate (the emblem on it) on its
    // flat face, a very thick cushion; a bracket that comes down onto the top of the cup and
    // hugs its back edge down to a pivot; plastic sliders and a thick padded top to the band.
    fork: {
      O: { a: 3.7, b: 3.95, n: 2.25, egg: 0.03 },
      shell: [[0, 0.04], [0.7, 0.04], [0.74, 0.07], [0.86, 0.13], [0.94, 0.33], [0.985, 0.75], [1.0, 1.3], [0.99, 2.3]],
      depth: 2.3, pad: { W: 1.95, H: 2.7, k: 1.04, round: 0.55, bulge: 0.26 },
      gap: 4.8,
      yoke: { kind: "fork", top: 1.05, off: 0.42 },
      band: { z: 0, straight: 1.7, top: 13.6, n: 2.3, arm: { len: 1.5, t: 0.5, w: 1.85 },
        core: { t: 0.62, w: 2.45 }, sleeve: { from: 0.26, t: 1.55, w: 2.6, out: 0.14 } },
    },
  };

  // Something on a cup's outer face: on the right cup, part of its touch panel (clicking it
  // there works like clicking the panel).
  function touchPart(side, geo, mat, name) {
    return side === "right"
      ? control("touch", "Touch panel: tap and swipe for music (GD Quiet doesn't use it)", geo, mat, new three.Vector3(-1, 0, 0))
      : mesh(geo, mat, name);
  }

  function earCup(side, m, S, style) {
    const T = three;
    const g = new T.Group();
    const O = S.O, D = S.depth;
    // The right cup's whole outer face is its touch panel (looks the same as the shell).
    const shellMat = style === "sleek" ? m.matte : m.shell;
    const shellGeo = shellOn(O, S.shell);
    const shell = side === "right" && style !== "fork"
      ? control("touch", "Touch panel: tap and swipe for music (GD Quiet doesn't use it)", shellGeo, shellMat, new T.Vector3(-1, 0, 0))
      : mesh(shellGeo, shellMat, "shell");
    g.add(shell);
    // The cushion, on the open side.
    const P = S.pad;
    const cush = mesh(ringOn(O, P.k, D - 0.18, padSection(P.W, P.H, P.round, P.bulge)), m.leather, "cushion");
    g.add(cush);
    // The fabric inside the cushion, with the driver's shape just showing through.
    const inner = mesh(shellOn({ ...O, a: O.a * (P.k - P.W / O.a * 0.82), b: O.b * (P.k - P.W / O.b * 0.82) },
      [[0, 0], [0.7, 0.04], [1, 0]]), m.cloth, "cloth");
    inner.position.x = D + 0.35;
    inner.scale.x = -1;
    g.add(inner);
    if (style === "classic") {
      // The round touch plate, a little proud of its frame, with a dark seam round it.
      const Pl = S.plate;
      const pO = { a: O.a * Pl.a, b: O.b * Pl.b, n: 2.05, egg: 0 };
      const plate = touchPart(side, shellOn(pO, [[0, -0.02], [0.95, -0.02], [0.985, -0.006], [1.0, 0.025]]), shellMat, "plate");
      plate.position.set(0, O.b * Pl.y, O.a * Pl.z);
      g.add(plate);
      const seam = touchPart(side, shellOn({ ...pO, a: pO.a + 0.05, b: pO.b + 0.05 }, [[0, 0.018], [1, 0.018]]), m.inside, "seam");
      seam.position.copy(plate.position);
      g.add(seam);
      // The copper microphone slit, lying along the top of the frame above the plate, a little
      // toward the front; and a small microphone hole low on the frame.
      const slit = mesh(new T.CapsuleGeometry(0.085, 0.42, 6, 14), m.metal, "mic");
      slit.rotation.set(Math.PI / 2 + 0.14, 0, 0);
      slit.scale.set(0.5, 1, 1);
      slit.position.set(faceX(S.shell, 0.86) - 0.025, O.b * 0.845, O.a * 0.15);
      g.add(slit);
      const hole = mesh(new T.CircleGeometry(0.06, 14), m.dark, "mic-hole");
      hole.rotation.y = -Math.PI / 2;
      hole.position.set(faceX(S.shell, 0.86) - 0.012, -O.b * 0.86, -O.a * 0.05);
      g.add(hole);
    } else if (style === "sleek") {
      // The flat oval on its face (the touch area), low and toward the front, its edge just showing.
      const Pn = S.panel;
      const panelMat = m.matte.clone();
      panelMat.roughness = 0.5;
      panelMat.color.offsetHSL(0, 0, -0.012);
      const panel = touchPart(side, shellOn({ a: O.a * Pn.a, b: O.b * Pn.b, n: 2.15, egg: 0 }, [[0, -0.012], [0.96, -0.012], [1.0, 0.01]]), panelMat, "panel");
      panel.position.set(0, O.b * Pn.y, O.a * Pn.z);
      g.add(panel);
      // The copper microphone slit on the top front shoulder, and the tiny microphone holes.
      const slit = mesh(new T.CapsuleGeometry(0.07, 0.34, 6, 12), m.metal, "mic");
      slit.rotation.set(Math.PI / 2 + 0.3, 0, 0);
      slit.scale.set(0.5, 1, 1);
      slit.position.set(faceX(S.shell, 0.88) - 0.03, O.b * 0.84, O.a * 0.3);
      g.add(slit);
      const holeGeo = new T.CircleGeometry(0.055, 12);
      [[0.62, 0.55], [-0.3, 0.86], [-0.78, 0.42], [0.2, -0.95]].forEach(([fy, fz]) => {
        const h = mesh(holeGeo, m.dark);
        const y = O.b * fy * 0.9, z = O.a * fz * 0.9;
        h.position.set(faceX(S.shell, 0.9) - 0.03, y, z);
        h.lookAt(h.position.clone().add(new T.Vector3(-0.4, y, z)));
        g.add(h);
      });
    } else if (style === "fork") {
      // The raised round plate, with the rose-gold emblem.
      const plate = mesh(shellOn({ ...O, a: O.a * 0.7, b: O.a * 0.7, n: 2, egg: 0 },
        [[0, -0.07], [0.93, -0.07], [0.985, -0.045], [1.0, 0.0], [1.0, 0.06]]), m.shell, "plate");
      g.add(plate);
      const accent = "#" + m.metal.color.getHexString();
      const mark = printed((c, cw, ch) => {
        c.strokeStyle = accent;
        c.lineCap = "round";
        c.lineWidth = cw * 0.1;
        c.beginPath();
        c.arc(cw * 0.42, ch * 0.62, cw * 0.2, 0, Math.PI * 2);
        c.stroke();
        c.beginPath();
        c.moveTo(cw * 0.52, ch * 0.2);
        c.lineTo(cw * 0.82, ch * 0.15);
        c.stroke();
        c.beginPath();
        c.moveTo(cw * 0.6, ch * 0.62);
        c.lineTo(cw * 0.6, ch * 0.18);
        c.stroke();
      }, 1.35, 1.35, 256);
      mark.position.set(-0.085, -O.a * 0.08, -O.a * 0.02);
      mark.rotation.y = -Math.PI / 2;
      if (side === "right") mark.scale.x = -1;   // (the right cup is the left one mirrored: unmirror the print)
      g.add(mark);
    }
    if (side === "right") g.scale.x = -1;
    return g;
  }

  // How far back a cup's shell is at part s of the way out from the middle of its face.
  function faceX(profile, s) {
    for (let i = 1; i < profile.length; i++) {
      const [s0, x0] = profile[i - 1], [s1, x1] = profile[i];
      if (s <= s1 && s1 > s0) return x0 + (x1 - x0) * ((s - s0) / (s1 - s0));
    }
    return profile[profile.length - 1][1];
  }

  // A point on a cup's side wall (cup space: outer face toward -x) at angle a (0 = top,
  // PI/2 = back), part of the way back from the face, and the way out from it there.
  function wallPoint(S, a, depthPart = 0.55) {
    const T = three;
    const f = outline(S.O);
    // outline(phi): y = b*sin(phi)^, z = -a*cos(phi)^: top is phi = PI/2, back is phi = 0
    const phi = Math.PI / 2 - a;
    const [y, z] = f(phi);
    const [y2, z2] = f(phi + 0.01);
    let ny = -(z2 - z), nz = y2 - y;
    if (ny * y + nz * z < 0) { ny = -ny; nz = -nz; }
    const l = Math.hypot(ny, nz) || 1;
    return { pos: new T.Vector3(S.depth * depthPart, y * 1.005, z * 1.005), normal: new T.Vector3(0, ny / l, nz / l) };
  }

  // The top of a cup's outline at z (front/back), as you look at its face.
  function topY(O, z) {
    const f = outline(O);
    let best = null;
    for (let i = 0; i <= 600; i++) {
      const [y, zz] = f((i / 600) * Math.PI);
      if (y >= 0 && (!best || Math.abs(zz - z) < best[1])) best = [y, Math.abs(zz - z)];
    }
    return best ? best[0] : O.b;
  }

  // The band's middle line: straight up out of one hinge (at -xb), a superellipse over the top,
  // straight down into the other (at +xb). In the x-y plane at z; t goes left to right.
  function bandCurve(xb, y0, y1, top, z, n) {
    const T = three;
    const up = y1 - y0, h = top - y1;
    const arcLen = Math.PI * Math.sqrt((xb * xb + h * h) / 2);   // (roughly: only shares t out by length)
    const a = up / (arcLen + up * 2);
    const c = new T.Curve();
    c.getPoint = (t, target = new T.Vector3()) => {
      if (t <= a) return target.set(-xb, y0 + up * (t / a), z);
      if (t >= 1 - a) return target.set(xb, y0 + up * ((1 - t) / a), z);
      const th = Math.PI * (1 - (t - a) / (1 - 2 * a));
      return target.set(xb * sgnPow(Math.cos(th), 2 / n), y1 + h * sgnPow(Math.sin(th), 2 / n), z);
    };
    c.arcLengthDivisions = 800;
    return c;
  }

  function overEar(def, m) {
    const T = three;
    const style = def.style;
    const S = OVEREAR[style];
    const O = S.O, B = S.band, Y = S.yoke, A = B.arm, C = B.core;
    const g = new T.Group();
    const parts = {};
    const xOuter = S.gap + S.pad.H + S.depth - 0.18;     // each cup's outer face
    const xb = xOuter - S.depth * 0.5;                  // the middle of each cup's shell: the arms come down here
    const zb = B.z || 0;
    const cupTop = topY(O, zb);
    // Where each arm meets its hinge.
    const yArm = Y.kind === "slot" ? cupTop - 0.08 : O.b + Y.top;

    // The cups, hanging straight down, toed in a touch at the bottom.
    ["left", "right"].forEach((side) => {
      const sign = side === "left" ? -1 : 1;
      const cup = earCup(side, m, S, style);
      cup.position.set(sign * xOuter, 0, 0);
      cup.rotation.z = -sign * 0.03;
      g.add(cup);
      parts[side] = cup;
    });

    // The band: one sweep from one hinge, up over the top, to the other. Near each end its
    // cross-section is the slider arm (the XM5's bar, then its collar); then the band itself.
    const curve = bandCurve(xb, yArm, yArm + B.straight, B.top, zb, B.n);
    const L = curve.getLength();
    const section = (t) => {
      const e = Math.min(t, 1 - t) * L;
      if (B.collar) {
        const Cl = B.collar;
        const k1 = smooth(A.len - 0.05, A.len + 0.05, e);
        const k2 = smooth(A.len + Cl.len, A.len + Cl.len + 0.45, e);
        const kEnd = smooth(A.len + Cl.len, L * 0.26, e);
        const tB = mix(C.tEnd, C.t, kEnd), wB = mix(C.wEnd, C.w, kEnd);
        const th = mix(mix(A.t, Cl.t, k1), tB, k2), w = mix(mix(A.w, Cl.w, k1), wB, k2);
        return rrSection(th, w, mix(mix(A.r, Cl.t * 0.47, k1), tB * 0.47, k2), 7);
      }
      const k = smooth(A.len, A.len + 0.16, e);
      const th = mix(A.t, C.t, k), w = mix(A.w, C.w, k);
      return rrSection(th, w, th * 0.45, 7);
    };
    g.add(mesh(sweepVar(curve, 420, section), m.matte, "band"));

    // The padded, leather-covered section over the top (XM4, Q30): its top just proud of the
    // band, the padding underneath, a rounded seam at each end.
    if (B.sleeve) {
      const Sv = B.sleeve;
      const pts = [];
      for (let i = 0; i <= 64; i++) pts.push(curve.getPointAt(Sv.from + (1 - 2 * Sv.from) * (i / 64)));
      const sc = new T.CatmullRomCurve3(pts);
      const sl = sc.getLength();
      const sec = (t) => {
        const e = Math.min(t, 1 - t) * sl;
        const k = smooth(0, 0.6, e);
        const th = mix(C.t + 0.06, Sv.t, k), w = mix(C.w + 0.04, Sv.w, k);
        const off = C.t / 2 + Sv.out - th / 2;
        return rrSection(th, w, Math.min(th, w) * 0.42, 7).map(([u, v]) => [u + off, v]);
      };
      g.add(mesh(sweepVar(sc, 160, sec), m.leather, "pad"));
    }

    ["left", "right"].forEach((side) => {
      const sign = side === "left" ? -1 : 1;
      if (Y.kind === "block") {
        // XM4: a hinge block on the top of the cup, wide at the cup and narrowing to the arm,
        // SONY on its outer side.
        const y0 = O.b - 0.6, y1 = yArm + 0.04;
        const line = new T.LineCurve3(new T.Vector3(sign * xb, y0, zb), new T.Vector3(sign * xb, y1, zb));
        const th = (t) => mix(1.2, A.t + 0.36, smooth(0.3, 1, t));
        const blockGeo = sweepVar(line, 24, (t) => {
          const w = mix(2.95, A.w + 0.3, smooth(0.25, 1, t));
          return rrSection(th(t), w, Math.min(th(t), w) * 0.45, 7);
        });
        g.add(mesh(blockGeo, m.matte, "hinge"));
        const ly = O.b + 0.32;
        const tl = th((ly - y0) / (y1 - y0));
        const logo = lettering("SONY", "#" + m.metal.color.getHexString(), 1.6, 0.4, 800, "Georgia, 'Times New Roman', serif");
        logo.position.set(sign * (xb + tl / 2 + 0.012), ly, zb);
        logo.rotation.y = sign * Math.PI / 2;
        g.add(logo);
      } else if (Y.kind === "slot") {
        // XM5: the bar goes into a slot in the cup's top; SONY up the bar, light.
        const slot = mesh(roundedBox(A.t + 0.2, 0.16, A.w + 0.22, 0.07), m.dark, "slot");
        slot.position.set(sign * xb, cupTop - 0.02, zb);
        g.add(slot);
        const p = curve.getPointAt(side === "left" ? (A.len * 0.55) / L : 1 - (A.len * 0.55) / L);
        const logo = lettering("SONY", "#d9d9dc", 0.95, 0.28, 600);
        logo.position.set(p.x + sign * (A.t / 2 + 0.012), p.y, p.z);
        logo.rotation.set(0, sign * Math.PI / 2, -Math.PI / 2);
        g.add(logo);
        if (side === "left") {
          // the red dot on the left collar
          const q = curve.getPointAt((A.len + B.collar.len * 0.5) / L);
          const dot = mesh(new T.CircleGeometry(0.08, 16), new T.MeshBasicMaterial({ color: 0xc0262b }), "L");
          dot.position.set(q.x - B.collar.t / 2 - 0.012, q.y, q.z + 0.3);
          dot.rotation.y = -Math.PI / 2;
          g.add(dot);
        }
      } else {
        // Q30: the arm comes down onto a swivel on the top of the cup; from it a bracket hugs
        // the cup's top and back edge down to a pivot at the back. (Built in the y-z plane:
        // the curve's x holds z, turned into place.)
        const f = outline(O), off = Y.off;
        const pts = [];
        for (let i = 0; i <= 24; i++) {
          const phi = Math.PI / 2 - (i / 24) * (Math.PI / 2);   // from the top round to the back
          const [y, z] = f(phi);
          const r = Math.hypot(y, z) || 1;
          pts.push(new T.Vector3(z + (z / r) * off, y + (y / r) * off, 0));
        }
        const bracket = sweepVar(new T.CatmullRomCurve3(pts), 90, (t) => rrSection(0.5, mix(1.0, 0.85, t), 0.22, 5));
        bracket.rotateY(-Math.PI / 2);
        const br = mesh(bracket, m.shell, "fork");
        br.position.x = sign * xb;
        g.add(br);
        const pin = mesh(new T.CylinderGeometry(0.52, 0.52, 0.62, 28), m.shell, "pivot");
        pin.rotation.z = Math.PI / 2;
        pin.position.set(sign * xb, 0, -(O.a + off));
        g.add(pin);
        const cap = mesh(new T.CylinderGeometry(0.5, 0.62, yArm - (O.b + off) + 0.25, 28), m.shell, "swivel");
        cap.position.set(sign * xb, (yArm + O.b + off) / 2, 0);
        g.add(cap);
      }
    });

    // Controls on the left cup, on its lower back edge (as on the real ones): power and the
    // noise button, and the light by them.
    const left = parts.left;
    const pillGeo = new T.CapsuleGeometry(0.17, 0.42, 6, 14);
    const dotGeo = new T.CylinderGeometry(0.24, 0.24, 0.2, 24);
    const place = (geo, action, label, a, depthPart) => {
      const { pos, normal } = wallPoint(S, a, depthPart);
      const b = control(action, label, geo, m.button, normal);
      b.position.copy(pos);
      b.quaternion.setFromUnitVectors(new T.Vector3(0, 1, 0), normal);
      b.userData.rest = pos.clone();
      left.add(b);
      return b;
    };
    place(dotGeo, "power", "Power: battery and connection", Math.PI * 0.72, 0.55);
    place(pillGeo, "nc", style === "fork" ? "NC button: next noise mode" : "Custom (NC/AMB) button: next noise mode", Math.PI * 0.84, 0.55);
    const ledInfo = wallPoint(S, Math.PI * 0.64, 0.55);
    const led = mesh(new T.SphereGeometry(0.075, 12, 8), m.led.clone(), "led");
    led.position.copy(ledInfo.pos);
    left.add(led);
    parts.led = led;
    // the USB-C port at the bottom of the right cup
    const port = mesh(roundedBox(0.36, 0.12, 0.9, 0.05), m.dark, "port");
    port.position.set(S.depth * 0.45, -O.b * 1.0, 0);
    parts.right.add(port);

    parts.waveAnchors = [
      { side: "left", R: O.a, oval: O.b / O.a, depth: S.depth },
      { side: "right", R: O.a, oval: O.b / O.a, depth: S.depth },
    ];
    return { group: g, parts };
  }

  // ---------- earbuds, sitting in their open case ----------

  const BUDS = {
    // Samsung Galaxy Buds2 Pro: a rounded-square case (50 x 50 x 28 mm) with its lid flipped
    // back; the buds sit in it side by side toward the front, showing their smooth domed outsides
    // (a rounded egg seen from above), each with its dark crescent vent toward the back outer
    // corner and a pinhole microphone, the ear tips just showing in front; "Sound by AKG" on the
    // raised deck behind them. Inside the lid: two dimples over the buds and a pill-shaped pad
    // by its front edge.
    round: { case: { w: 5.0, d: 5.0, base: 1.75, lid: 1.05, n: 3.6, open: -1.92, deck: 0.5, wall: 0.95, rim: 0.08,
      bottom: [[0, 0], [0.7, 0], [0.84, 0.05], [0.93, 0.18], [0.98, 0.42], [1.0, 0.75]] }, bud: 2.0, gap: 0.16, budZ: 0.13, sink: 0.7 },
    // Sony WF-1000XM5: a smooth, low pebble of a case (64 x 40 x 27 mm), rounded all round (the
    // bottom curving under), its lid a soft dome; the small round buds sitting up in it, each a
    // glossy round face on a matte body.
    disc: { case: { w: 6.3, d: 3.95, base: 1.75, lid: 1.0, n: 2.6, open: -1.85, deck: 0.42, wall: 0.955, rim: 0.12,
      bottom: [[0, 0], [0.45, 0], [0.64, 0.04], [0.77, 0.12], [0.87, 0.26], [0.94, 0.45], [0.98, 0.68], [1.0, 0.95]] }, bud: 1.95, gap: 0.55, budZ: 0.04, sink: 0.42 },
  };

  // A soft dark patch (the shadow a bud casts into its pocket), R across, on the x-z plane.
  let softTex = null;
  function softShadow(R, opacity) {
    const T = three;
    if (!softTex) {
      const c = document.createElement("canvas");
      c.width = c.height = 128;
      const g = c.getContext("2d");
      const grad = g.createRadialGradient(64, 64, 6, 64, 64, 64);
      grad.addColorStop(0, "rgba(0,0,0,1)");
      grad.addColorStop(0.55, "rgba(0,0,0,0.6)");
      grad.addColorStop(1, "rgba(0,0,0,0)");
      g.fillStyle = grad;
      g.fillRect(0, 0, 128, 128);
      softTex = new T.CanvasTexture(c);
    }
    const m = new T.Mesh(new T.PlaneGeometry(R * 2, R * 2),
      new T.MeshBasicMaterial({ map: softTex, transparent: true, opacity, depthWrite: false }));
    m.rotation.x = -Math.PI / 2;
    m.userData.fx = true;   // (casts no shadow of its own)
    return m;
  }

  // A shallow dimple seen from below (the inside of a lid): R across, depth deep, with a soft
  // lip round it. Its middle is at y = 0 and it hangs down from there.
  function dimple(R, depth) {
    const T = three;
    const prof = [];
    for (let i = 0; i <= 16; i++) {
      const r = (i / 16) * R;
      prof.push(new T.Vector2(Math.max(r, 1e-4), -depth * (r / R) * (r / R)));
    }
    prof.push(new T.Vector2(R * 1.06, -depth * 0.62), new T.Vector2(R * 1.1, -depth * 0.2), new T.Vector2(R * 1.12, 0.005));
    const g = new T.LatheGeometry(prof, 64);
    g.computeVertexNormals();
    return g;
  }

  // A crescent (a vent): convex side toward +x, w across (along y), on the x-y plane.
  function crescentGeo(w) {
    const T = three;
    const sh = new T.Shape();
    const d = 0.75, rho = Math.hypot(0.5 + d, 0.866);   // (the inner arc meets the outer one at +-60 degrees)
    const phi = Math.atan2(0.866, 0.5 + d);
    sh.absarc(0, 0, 1, -Math.PI / 3, Math.PI / 3, false);
    sh.absarc(-d, 0, rho, phi, -phi, true);
    const g = new T.ShapeGeometry(sh, 24);
    const k = w / 1.732;
    g.scale(k, k, k);
    g.translate(-0.75 * k, 0, 0);   // (its middle at the origin)
    return g;
  }

  function bud(def, m, side, size) {
    const T = three;
    // (Built in g, inside the group handed back: the opening animation scales that one, and the
    // right Galaxy bud's mirroring, on g, has to stay.)
    const outer = new T.Group();
    const g = new T.Group();
    outer.add(g);
    const s = size / 2;
    const sign = side === "left" ? -1 : 1;
    if (def.style === "disc") {
      // WF-1000XM5: a small rounded body (matte) whose top is a round, softly domed glossy face
      // (the touch surface) with a fine seam round it; two tiny microphone holes on its upper
      // edge, and the ear tip under it.
      const sc = new T.Vector3(1.0, 0.8, 0.94);
      const body = mesh(new T.SphereGeometry(s, 64, 44), m.matte, "body");
      body.scale.copy(sc);
      g.add(body);
      const capA = 0.66;   // (how far down the face reaches, as an angle from the top)
      const face = control(`tap-${side}`, side === "left" ? "Left earbud: tap for the next noise mode" : "Right earbud: tap (music; GD Quiet doesn't use it)",
        new T.SphereGeometry(s * 1.012, 64, 24, 0, Math.PI * 2, 0, capA), m.gloss, new T.Vector3(0, 1, 0));
      face.scale.copy(sc);
      g.add(face);
      const seamMat = m.inside.clone();
      seamMat.color.multiplyScalar(0.8);
      const seam = mesh(new T.TorusGeometry(s * 1.012 * Math.sin(capA), s * 0.011, 8, 96), seamMat, "seam");
      seam.rotation.x = Math.PI / 2;
      seam.scale.set(sc.x, sc.z, 1);
      seam.position.y = s * 1.012 * Math.cos(capA) * sc.y;
      g.add(seam);
      // the microphone holes, on the face's upper outer edge
      [-0.35, 0.05].forEach((da) => {
        const a = Math.atan2(-0.55, sign * 0.85) + da;
        const dir = new T.Vector3(Math.cos(a) * Math.sin(capA * 0.82), Math.cos(capA * 0.82), Math.sin(a) * Math.sin(capA * 0.82));
        const at = dir.clone().multiply(sc).multiplyScalar(s * 1.016);
        const nrm = new T.Vector3(dir.x / sc.x, dir.y / sc.y, dir.z / sc.z).normalize();
        const hole = mesh(new T.CircleGeometry(s * 0.035, 14), m.dark, "mic");
        hole.position.copy(at);
        hole.lookAt(at.clone().add(nrm));
        g.add(hole);
      });
      const tipM = mesh(new T.SphereGeometry(s * 0.42, 28, 16), m.tip, "eartip");
      tipM.scale.set(1, 0.6, 0.9);
      tipM.position.set(-sign * s * 0.2, -s * 0.55, s * 0.55);
      g.add(tipM);
      return outer;
    }
    // Galaxy Buds2 Pro (built as the left one; the right one is it mirrored): a full, smooth
    // dome, a little taller toward the front, over a rounded-egg footprint (longer front to
    // back, fuller on the outer side); a short skirt below it goes down into the case. Its top
    // is the touch surface.
    const H = s * 0.95;                                   // how high the dome rises
    const PR = 0.72, PY = 0.85;                           // (its profile: a full, rounded dome)
    const prof = [[1.0, -0.55], [1.0, -0.2], [0.997, 0]];
    for (let i = 1; i <= 32; i++) {
      const a = (i / 32) * (Math.PI / 2);
      prof.push([Math.pow(Math.cos(a), PR), Math.pow(Math.sin(a), PY)]);
    }
    prof[prof.length - 1][0] = 0;
    const geo = new T.LatheGeometry(prof.map(([r, y]) => new T.Vector2(Math.max(r, 1e-4), y)), 112);
    const pos = geo.attributes.position;
    const foot = (th) => 1 + 0.035 * Math.cos(3 * th + 0.35) + 0.045 * Math.cos(th + 2.9) + 0.06 * Math.cos(2 * th + Math.PI);
    const lift = (z) => 1 + 0.08 * z;                     // (a little taller toward the front)
    for (let i = 0; i < pos.count; i++) {
      const X = pos.getX(i), Y = pos.getY(i), Z = pos.getZ(i);
      const k = foot(Math.atan2(Z, X)) * s;
      pos.setXYZ(i, X * k, Y >= 0 ? Y * H * lift(Z) : Y * s, Z * k);
    }
    geo.computeVertexNormals();
    const body = control(`tap-${side}`, side === "left" ? "Left earbud: touch and hold for the next noise mode" : "Right earbud: tap (music; GD Quiet doesn't use it)",
      geo, m.matte, new T.Vector3(0, 1, 0));
    g.add(body);
    // A point on the dome: direction th (around, from +x), height part h (0 = its foot), and
    // the way out from it there, and the way down its slope.
    const onDome = (th, h) => {
      const at = (hh) => {
        const a = Math.asin(Math.min(1, Math.max(0, hh)));
        const k = foot(th) * s, rr = Math.pow(Math.cos(a), PR);
        return new T.Vector3(Math.cos(th) * rr * k, Math.pow(Math.sin(a), PY) * H * lift(Math.sin(th) * rr), Math.sin(th) * rr * k);
      };
      const p = at(h), down = at(h - 0.02).sub(at(h + 0.02)).normalize();
      const around = new T.Vector3(-Math.sin(th), 0, Math.cos(th));
      const n = new T.Vector3().crossVectors(around, down).normalize();
      if (n.y < 0) n.negate();
      return { p, n, down };
    };
    const decal = (geo2, mat, th, h, lift2 = 0.012) => {
      const { p, n, down } = onDome(th, h);
      const x = down.clone().sub(n.clone().multiplyScalar(down.dot(n))).normalize();
      const y = new T.Vector3().crossVectors(n, x);
      const d = mesh(geo2, mat);
      d.quaternion.setFromRotationMatrix(new T.Matrix4().makeBasis(x, y, n));
      d.position.copy(p).addScaledVector(n, lift2);
      g.add(d);
      return d;
    };
    // the crescent vent near the back outer edge, bowed toward the edge (outer is -x on the
    // left bud, back is -z)
    decal(crescentGeo(s * 0.6), m.dark, Math.atan2(-0.78, -0.62), 0.74, 0.01).name = "vent";
    // the pinhole microphone, and the short slit below it, near the top
    decal(new T.CircleGeometry(s * 0.04, 14), m.dark, Math.atan2(0.2, 0.25), 0.9).name = "mic";
    const slit = decal(new T.PlaneGeometry(s * 0.2, s * 0.026), m.dark, Math.atan2(0.5, 0.3), 0.8);
    slit.rotateZ(0.2);
    // the ear tip, peeking out in front of the bud
    const tipM = mesh(new T.SphereGeometry(s * 0.46, 32, 18), m.tip, "eartip");
    tipM.scale.set(1, 0.62, 0.82);
    tipM.position.set(s * 0.12, s * 0.1, s * 0.86);
    g.add(tipM);
    if (side === "right") g.scale.x = -1;
    return outer;
  }

  function earbuds(def, m) {
    const T = three;
    const g = new T.Group();
    const parts = {};
    const B = BUDS[def.style], C = B.case;
    const disc = def.style === "disc";
    // The case: its base, and the lid on a hinge along the back edge, open.
    const caseGroup = new T.Group();
    g.add(caseGroup);
    // the base: rounded underneath, a rounded rim, a thin inner wall down to the deck
    const H = C.base, Wl = C.wall;
    const R = C.rim, fx = R / (C.w / 2);   // (the rim's rounding: as a part of the half width)
    const base = control("case", "Charging case: battery",
      tub(C.w, C.d, C.n, [...C.bottom, [1.0, H - R], [1.0 - fx * 0.3, H - R * 0.3], [1.0 - fx, H], [Wl + 0.004, H], [Wl, H - 0.03],
        [Wl - 0.005, H - C.deck], [0, H - C.deck]]), m.matte, new T.Vector3(0, 0, 1));
    caseGroup.add(base);
    // the deck, a shade darker
    const deckY = H - C.deck;
    const deck = mesh(tub(C.w * Wl, C.d * Wl, C.n, [[0, 0], [1, 0]]), m.inside, "deck");
    deck.position.y = deckY + 0.004;
    caseGroup.add(deck);
    // the hinge, a dark slot along the back of the rim
    const hinge = mesh(roundedBox(C.w * 0.36, 0.1, 0.22, 0.04), m.dark, "hinge");
    hinge.position.set(0, H - 0.02, -C.d / 2 + 0.16);
    caseGroup.add(hinge);
    const lid = new T.Group();
    lid.position.set(0, H, -C.d / 2 + 0.05);
    caseGroup.add(lid);
    // the lid: a shallow shell, rounded where it meets the base and over its top, its inside
    // showing when open
    const L = C.lid;
    const lidShell = mesh(tub(C.w, C.d, C.n, [[0, L - 0.16], [Wl - 0.04, L - 0.22], [Wl, 0.04], [Wl + 0.004, 0], [1.0 - fx, 0],
      [1.0 - fx * 0.3, R * 0.3], [1.0, R], [1.0, L * 0.42], [0.985, L * 0.68], [0.95, L * 0.85], [0.87, L * 0.95], [0.7, L], [0, L]]), m.matte, "lid");
    lidShell.position.set(0, 0, C.d / 2 - 0.05);
    lid.add(lidShell);
    lid.rotation.x = C.open;
    parts.lid = lid;
    parts.lidOpen = C.open;
    const caseLed = mesh(new T.SphereGeometry(0.06, 10, 8), m.led.clone(), "led");
    caseGroup.add(caseLed);
    parts.led = caseLed;
    if (disc) {
      caseLed.position.set(0, H * 0.55, C.d / 2 + 0.005);
    } else {
      caseLed.position.set(0, deckY + 0.012, C.d / 2 - 0.42);
      // the raised shelf across the back of the deck, where "Sound by AKG" is printed
      const shelf = mesh(puck(C.w * 0.86, C.d * 0.36, 0.26, 3.2, 0.08), m.matte, "shelf");
      shelf.position.set(0, deckY, -C.d * 0.2);
      caseGroup.add(shelf);
      const lightCase = m.matte.color.getHSL({}).l > 0.45;   // (printed darker on a light case)
      const akg = printed((c, cw, ch) => {
        c.fillStyle = lightCase ? "rgba(112,114,120,0.9)" : "rgba(200,202,206,0.85)";
        c.textAlign = "right";
        c.textBaseline = "middle";
        c.font = `400 ${Math.round(ch * 0.62)}px "Segoe UI", Arial, sans-serif`;
        c.fillText("Sound by ", cw * 0.73, ch * 0.52);
        c.font = `700 ${Math.round(ch * 0.66)}px "Segoe UI", Arial, sans-serif`;
        c.textAlign = "left";
        c.fillText("AKG", cw * 0.73, ch * 0.52);
      }, 2.1, 0.3, 512);
      akg.rotation.x = -Math.PI / 2;
      akg.position.set(-0.26, deckY + 0.27, -C.d * 0.14);   // (the words centered: they're drawn right of the picture's middle)
      caseGroup.add(akg);
      // the pill-shaped pad inside the lid, by its front edge
      const pill = mesh(new T.CapsuleGeometry(0.15, 1.3, 6, 16), m.inside, "lid-pad");
      pill.rotation.z = Math.PI / 2;
      pill.scale.set(0.55, 1, 1);   // (flat against the lid's inside)
      pill.position.set(0, L - 0.26, C.d - 0.6);
      lid.add(pill);
    }

    // The buds, sitting in their pockets (a soft shadow under each), and the dimples in the
    // lid that close over them.
    const size = B.bud;
    [["left", -1], ["right", 1]].forEach(([side, sx]) => {
      const x = sx * (size / 2 + B.gap / 2), z = C.d * B.budZ;
      const shade = softShadow(size * 0.62, disc ? 0.55 : 0.42);
      shade.position.set(x, deckY + 0.012, z + 0.05);
      caseGroup.add(shade);
      const dip = mesh(dimple(size * 0.47, 0.13), m.matte, "recess");
      dip.position.set(x, L - 0.19, C.d / 2 - 0.05 + z);
      dip.scale.set(1, 1, disc ? 0.98 : 1.06);
      lid.add(dip);
      const b = bud(def, m, side, size);
      b.position.set(x, H - B.sink, z);
      if (disc) b.rotation.set(0.22, sx * 0.18, -sx * 0.16);
      g.add(b);
      parts[side] = b;
      b.userData.rest = { pos: b.position.clone(), quat: b.quaternion.clone(), scale: 1 };
      b.userData.seat = { pos: b.position.clone(), quat: b.quaternion.clone(), scale: 1 };
    });
    parts.bump = disc ? 1.1 : 0.9;
    parts.waveAnchors = ["left", "right"].map((side) => {
      const p = parts[side].position;
      return { side, x: p.x, y: p.y + (disc ? 0.6 : 0.4), z: p.z, R: size * 0.62, oval: 1, bud: true, flat: true };
    });
    return { group: g, parts };
  }

  // ---------- mode effects ----------

  // ANC: rings of sound come in from outside and stop at a teal shield around each cup.
  // Ambient: warm rings pass through the cups toward you. Off: nothing.
  function buildEffects(parts) {
    const T = three;
    const group = new T.Group();
    const waves = [], shields = [];
    const ringGeo = new T.RingGeometry(0.97, 1, 96);
    (parts.waveAnchors || []).forEach((a) => {
      const holder = new T.Group();
      if (a.bud) {
        holder.position.set(a.x, a.y, a.z);
        if (a.flat) holder.rotation.x = -Math.PI / 2;
        else holder.rotation.y = a.side === "left" ? -0.7 : 0.7;
        group.add(holder);
      } else {
        // On the cup itself: its own axis is x (out of the face); toward the head is +x.
        holder.rotation.y = Math.PI / 2;
        holder.position.x = a.depth * 0.4;
        parts[a.side].add(holder);
      }
      // shield
      const shieldMat = new T.ShaderMaterial({
        transparent: true, depthWrite: false, side: T.DoubleSide, blending: T.AdditiveBlending,
        uniforms: { uColor: { value: new T.Color(0x41c6dc) }, uAlpha: { value: 0 }, uTime: { value: 0 } },
        vertexShader: "varying vec3 vN; varying vec3 vV; varying vec3 vP; void main(){ vec4 mv = modelViewMatrix*vec4(position,1.0); vN = normalize(normalMatrix*normal); vV = normalize(-mv.xyz); vP = position; gl_Position = projectionMatrix*mv; }",
        fragmentShader: "uniform vec3 uColor; uniform float uAlpha; uniform float uTime; varying vec3 vN; varying vec3 vV; varying vec3 vP; void main(){ float f = pow(1.0 - abs(dot(vN, vV)), 2.4); float lines = 0.55 + 0.45*sin(vP.y*7.0 - uTime*3.0); gl_FragColor = vec4(uColor, uAlpha * f * lines); }",
      });
      const shield = new T.Mesh(new T.SphereGeometry(1, 48, 32), shieldMat);
      shield.userData.fx = true;
      shield.userData.bud = Boolean(a.bud);
      shield.scale.set(a.R * 1.35, a.R * a.oval * 1.35, a.R * 0.9);
      if (a.bud) shield.scale.set(a.R * 1.2, a.R * 1.2, a.R * 1.2);
      holder.add(shield);
      shields.push(shield);
      for (let i = 0; i < 5; i++) {
        const mat = new T.MeshBasicMaterial({ color: 0x41c6dc, transparent: true, opacity: 0, depthWrite: false, side: T.DoubleSide, blending: T.AdditiveBlending });
        const r = new T.Mesh(ringGeo, mat);
        r.userData.fx = true;
        r.userData = { phase: i / 5, R: a.R, oval: a.oval, bud: !!a.bud, side: a.side };
        holder.add(r);
        waves.push(r);
      }
    });
    return { group, waves, shields };
  }

  // On a light page, light added on top doesn't show: draw the effects normally, darker.
  let fxLight = null;
  function effectsTheme() {
    const light = document.documentElement.dataset.theme === "light";
    if (light === fxLight || !fx) return light;
    fxLight = light;
    const blending = light ? three.NormalBlending : three.AdditiveBlending;
    fx.waves.forEach((w) => { w.material.blending = blending; w.material.needsUpdate = true; });
    fx.shields.forEach((sh) => {
      sh.material.blending = blending;
      sh.material.uniforms.uColor.value.setHex(light ? 0x1b8aa0 : 0x41c6dc);
      sh.material.needsUpdate = true;
    });
    return light;
  }

  function updateEffects(dt) {
    if (!fx) return;
    const light = effectsTheme();
    const anc = mode === "anc" || mode === "wind";
    const amb = mode === "ambient";
    const strength = amb ? 0.35 + (level / 20) * 0.65 : 1;
    fx.shields.forEach((s) => {
      // (Lighter round earbuds: a strong glow over something that small hid it.)
      const target = anc ? (s.userData.bud ? 0.32 : 0.75) * fxGate : 0;
      s.material.uniforms.uAlpha.value += (target - s.material.uniforms.uAlpha.value) * Math.min(1, dt * 4);
      s.material.uniforms.uTime.value = drift;
      s.visible = s.material.uniforms.uAlpha.value > 0.01;
    });
    fx.waves.forEach((w) => {
      const u = w.userData;
      const p = (u.phase + drift * (anc ? 0.32 : 0.26)) % 1;
      const base = u.bud ? 1.4 : 1.8;
      if (anc) {
        // in from far away, fading as they reach the shield
        const s = u.R * (base + (u.bud ? 1.1 : 2.2) * (1 - p));
        w.scale.set(s, s * (u.bud ? 1 : u.oval), 1);
        w.position.z = 0;
        w.material.color.setHex(light ? 0x1b8aa0 : 0x41c6dc);
        w.material.opacity = Math.max(0, Math.sin(Math.PI * Math.min(1, (1 - p) * 1.25))) * (light ? 0.7 : 0.55) * (u.bud ? 0.5 : 1) * fxGate;
      } else if (amb) {
        // through the cup and on toward your ear, getting smaller
        const s = u.R * (base * 1.25 - 0.9 * p);
        w.scale.set(s, s * (u.bud ? 1 : u.oval), 1);
        const dir = u.bud ? -1 : 1;
        w.position.z = dir * (p * 4 - 1.8) * (u.bud ? 0.6 : 1);
        w.material.color.setHex(light ? 0xc27c12 : 0xf0b45a);
        w.material.opacity = Math.sin(Math.PI * p) * (light ? 0.7 : 0.5) * strength * fxGate;
      } else {
        w.material.opacity *= Math.max(0, 1 - dt * 5);
      }
      w.visible = w.material.opacity > 0.005;
    });
  }

  // ---------- showing a model ----------

  function show(id, colorId) {
    if (!scene) return;
    const def = MODELS[id] || MODELS["sony-classic"];
    const colorKeys = Object.keys(def.colors);
    const color = def.colors[colorId] ? colorId : colorKeys[0];
    if (shown.id === id && shown.color === color) return;
    const sameModel = shown.id === id;
    shown = { id, color };
    if (current) {
      stage.remove(current.group);
      disposeTree(current.group);
    }
    if (fx) {
      stage.remove(fx.group);
      disposeTree(fx.group);
    }
    picks.length = 0;
    const m = materials(def.colors[color]);
    current = def.kind === "earbuds" ? earbuds(def, m) : overEar(def, m);
    current.def = def;
    stage.add(current.group);
    fx = buildEffects(current.parts);
    current.group.traverse((o) => {
      if (o.isMesh && !(o.userData && o.userData.fx)) {
        o.castShadow = true;
        o.receiveShadow = true;
      }
    });
    intro = null;
    fxGate = 1;
    fxLight = null;   // (the new effects take the page's theme on the next frame)
    stage.add(fx.group);
    setConnected(connected);
    // Leaning a little, as in a product photo; centered, and the camera far enough back for all of it.
    current.group.rotation.x = (def.view && def.view.tilt) || 0;
    current.group.position.y = 0;
    current.group.updateMatrixWorld(true);
    const box = new three.Box3().setFromObject(current.group);
    const sphere = box.getBoundingSphere(new three.Sphere());
    current.baseY = -sphere.center.y;
    current.radius = sphere.radius;
    current.group.position.y = current.baseY;
    placeFloor();   // (after centering: before it, the bottom of the model sank through the floor)
    if (!sameModel) fitView(def);
    exposure(def.kind);
    // (After framing it: the opening starts with the case shut, and framed shut, the open lid
    // went out of the picture.)
    if (def.kind === "earbuds" && !introPlayed.has(id)) {
      introPlayed.add(id);
      startIntro();
    }
    frame(true);
  }

  // The floor (and the soft blob under the model) just below its lowest point.
  function placeFloor() {
    if (!current || !floor) return;
    current.group.updateMatrixWorld(true);
    const box = new three.Box3().setFromObject(current.group);
    const y = box.min.y - 0.35;
    floor.position.y = y;
    const blob = scene.getObjectByName("shadow-blob");
    if (blob) blob.position.y = y + 0.01;
  }

  function disposeTree(obj) {
    obj.traverse((o) => {
      if (o.geometry) o.geometry.dispose();
      if (o.material) (Array.isArray(o.material) ? o.material : [o.material]).forEach((mt) => mt.dispose());
    });
  }

  function fitView(def) {
    const v = def.view || { yaw: 0.6, pitch: 0.15 };
    // A product-photo lens: a little wide, close in (the near cup big, the far one tucked behind).
    camera.fov = v.fov || 36;
    camera.updateProjectionMatrix();
    const fit = 1.02 / Math.sin((camera.fov * Math.PI) / 360);
    view.fit = (current ? current.radius : 12) * fit * (v.zoom || (def.kind === "earbuds" ? 0.8 : 0.72));
    view.tDist = view.fit;
    view.tYaw = view.yaw = v.yaw;
    view.tPitch = view.pitch = v.pitch;
    view.dist = view.tDist;
  }

  const ease = {
    outBack: (x) => { const c1 = 1.55, c3 = c1 + 1; return 1 + c3 * Math.pow(x - 1, 3) + c1 * Math.pow(x - 1, 2); },
    inOut: (x) => (x < 0.5 ? 4 * x * x * x : 1 - Math.pow(-2 * x + 2, 3) / 2),
    clamp: (x) => Math.max(0, Math.min(1, x)),
  };

  function startIntro() {
    if (!current || current.def.kind !== "earbuds") return;
    intro = { t: 0, dur: 2.6, start: performance.now() };
    fxGate = 0;
    stepIntro(0);
  }

  // The opening, at time t (seconds): the case shut with the buds inside, its light
  // blinking; the lid swings open (with a little overshoot); the buds rise out in an arc,
  // turning to face you; then the noise-mode effect fades in.
  function stepIntro(dt) {
    if (!intro || !current) return;
    const P = current.parts;
    // Real time, not frames: on a slow PC it still takes 2.6 s (screenshots step it by hand).
    if (intro.manual) intro.t += dt;
    else intro.t = (performance.now() - intro.start) / 1000;
    const p = ease.clamp(intro.t / intro.dur);
    const lidP = ease.clamp((p - 0.1) / 0.32);
    P.lid.rotation.x = P.lidOpen * ease.outBack(lidP);
    if (P.led) P.led.material.color.setHex(p < 0.45 && Math.sin(intro.t * 18) > 0 ? 0xffffff : (connected ? 0x3aa8ff : 0x1b1d20));
    ["left", "right"].forEach((side, i) => {
      const b = P[side];
      const { rest, seat } = b.userData;
      const k = ease.inOut(ease.clamp((p - 0.36 - i * 0.06) / 0.5));
      b.position.lerpVectors(seat.pos, rest.pos, k);
      b.position.y += Math.sin(Math.PI * k) * (P.bump || 1.8);   // up out of the case, then back in
      b.quaternion.slerpQuaternions(seat.quat, rest.quat, k);
      b.rotateY(Math.sin(Math.PI * k) * (side === "left" ? -0.35 : 0.35));   // a little twirl on the way
      b.scale.setScalar(seat.scale + (rest.scale - seat.scale) * k);
    });
    fxGate = ease.clamp((p - 0.86) / 0.14);
    if (p >= 1) {
      intro = null;
      fxGate = 1;
      setConnected(connected);
    }
  }

  function exposure(kind) {
    if (renderer) renderer.toneMappingExposure = kind === "earbuds" ? 1.15 : 1.45;
  }

  function setMode(next, nextLevel) {
    mode = next || "off";
    if (typeof nextLevel === "number") level = Math.max(0, Math.min(20, nextLevel));
    frame(true);
  }

  function setConnected(on) {
    connected = Boolean(on);
    if (current && current.parts.led) current.parts.led.material.color.setHex(connected ? 0x3aa8ff : 0x1b1d20);
  }

  // ---------- pointer: turn, zoom, hover, click ----------

  function bindPointer() {
    canvas.addEventListener("pointerdown", (e) => {
      pointer.down = true;
      pointer.x = e.clientX;
      pointer.y = e.clientY;
      pointer.moved = 0;
      pointer.id = e.pointerId;
      canvas.setPointerCapture(e.pointerId);
      view.idleAt = performance.now();
    });
    canvas.addEventListener("pointermove", (e) => {
      if (pointer.down && e.pointerId === pointer.id) {
        const dx = e.clientX - pointer.x, dy = e.clientY - pointer.y;
        pointer.moved += Math.abs(dx) + Math.abs(dy);
        pointer.x = e.clientX;
        pointer.y = e.clientY;
        view.tYaw -= dx * 0.009;
        view.tPitch = Math.max(-0.35, Math.min(1.3, view.tPitch + dy * 0.006));
        view.vYaw = -dx * 0.009;
        view.idleAt = performance.now();
        if (pointer.moved > 4) setHover(null);
      } else {
        setHover(pick(e));
        moveTip(e);
      }
      frame(true);
    });
    const up = (e) => {
      if (!pointer.down) return;
      pointer.down = false;
      try { canvas.releasePointerCapture(e.pointerId); } catch (_) {}
      if (pointer.moved < 5) {
        const hit = pick(e);
        if (hit) press(hit);
      }
    };
    canvas.addEventListener("pointerup", up);
    canvas.addEventListener("pointercancel", up);
    canvas.addEventListener("pointerleave", () => { setHover(null); tip.hidden = true; });
    canvas.addEventListener("wheel", (e) => {
      e.preventDefault();
      view.tDist = Math.max(view.fit * 0.55, Math.min(view.fit * 1.6, view.tDist * (1 + Math.sign(e.deltaY) * 0.08)));
      view.idleAt = performance.now();
      frame(true);
    }, { passive: false });
    canvas.addEventListener("keydown", (e) => {
      if (e.key === "ArrowLeft") view.tYaw += 0.2;
      else if (e.key === "ArrowRight") view.tYaw -= 0.2;
      else if (e.key === "Enter" || e.key === " ") { if (onAction) onAction(current && current.def.kind === "earbuds" ? "tap-left" : "nc"); }
      else return;
      e.preventDefault();
      view.idleAt = performance.now();
      frame(true);
    });
  }

  const ray = () => new three.Raycaster();
  function pick(e) {
    if (!picks.length) return null;
    const r = canvas.getBoundingClientRect();
    const v = new three.Vector2(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1);
    const rc = ray();
    rc.setFromCamera(v, camera);
    const hits = rc.intersectObjects(current ? [current.group] : [], true);
    for (const h of hits) {
      let o = h.object;
      while (o && !(o.userData && o.userData.action)) o = o.parent;
      if (o) return o;
      if (h.object.name && !h.object.name.startsWith("shadow")) return null;   // something solid in front
    }
    return null;
  }

  function setHover(obj) {
    if (pointer.hover === obj) return;
    if (pointer.hover && pointer.hover.material.emissive) pointer.hover.material.emissive.setHex(0x000000);
    pointer.hover = obj;
    if (obj && obj.material.emissive) obj.material.emissive.setHex(0x2a6f7d);
    canvas.style.cursor = obj ? "pointer" : (pointer.down ? "grabbing" : "grab");
    tip.hidden = !obj;
    if (obj) tip.textContent = obj.userData.label || "";
  }

  function moveTip(e) {
    if (tip.hidden) return;
    const r = host.getBoundingClientRect();
    const z = typeof uiZoom === "function" ? uiZoom() : 1;
    tip.style.left = `${(e.clientX - r.left) / z + 14}px`;
    tip.style.top = `${(e.clientY - r.top) / z + 14}px`;
  }

  function press(obj) {
    const n = obj.userData.normal;
    if (!obj.userData.baseScale) obj.userData.baseScale = obj.scale.clone();   // (its own shape: some are squashed)
    obj.userData.pressAt = clock;
    obj.userData.pressDir = n;
    if (onAction) onAction(obj.userData.action);
    frame(true);
  }

  // ---------- drawing ----------

  function frame(soon) {
    if (soon && running && !raf) raf = requestAnimationFrame(tick);
  }

  function tick(t) {
    raf = 0;
    if (!running || !renderer) return;
    const dt = Math.min(0.05, last ? (t - last) / 1000 : 0.016);
    last = t;
    clock += dt;
    if (!lessMotion.matches) drift += dt;
    // Idle: a slow sway after a few seconds without touching it.
    const idle = performance.now() - view.idleAt > 4000 && !pointer.down && !lessMotion.matches;
    if (!pointer.down) {
      view.tYaw += view.vYaw;
      view.vYaw *= 0.9;
      const home = current && current.def.view ? current.def.view.yaw : 0;
      if (idle) view.tYaw += (home + Math.sin(drift * 0.35) * 0.22 - view.tYaw) * Math.min(1, dt * 0.8);
    }
    view.yaw += (view.tYaw - view.yaw) * Math.min(1, dt * 8);
    view.pitch += (view.tPitch - view.pitch) * Math.min(1, dt * 8);
    view.dist += (view.tDist - view.dist) * Math.min(1, dt * 6);
    placeCamera();
    if (current) {
      // a gentle float
      current.group.position.y = (current.baseY || 0) + Math.sin(drift * 1.1) * 0.1;
      // pressed buttons pop back
      picks.forEach((p) => {
        if (p.userData.pressAt === undefined) return;
        const k = clock - p.userData.pressAt;
        const depth = k < 0.12 ? (k / 0.12) * 0.12 : Math.max(0, 0.12 * (1 - (k - 0.12) / 0.2));
        const base = p.userData.baseScale;
        if (p.userData.rest) p.position.copy(p.userData.rest).addScaledVector(p.userData.pressDir, -depth);
        else p.scale.copy(base).multiplyScalar(1 - depth);
        if (k > 0.4) { delete p.userData.pressAt; if (p.userData.rest) p.position.copy(p.userData.rest); else p.scale.copy(base); }
      });
    }
    stepIntro(dt);
    updateEffects(dt);
    renderer.render(scene, camera);
    raf = requestAnimationFrame(tick);
  }

  function placeCamera() {
    const cy = Math.cos(view.pitch);
    // A narrow stage needs the camera further back to fit the whole model in.
    const dist = view.dist * Math.max(1, 1 / camera.aspect);
    camera.position.set(Math.sin(view.yaw) * cy * dist, Math.sin(view.pitch) * dist, Math.cos(view.yaw) * cy * dist);
    camera.lookAt(0, 0, 0);
  }

  function start() {
    if (running) return;
    running = true;
    last = 0;
    view.idleAt = performance.now() - 3000;
    frame(true);
  }

  function stop() {
    running = false;
    if (raf) cancelAnimationFrame(raf);
    raf = 0;
  }

  return {
    MODELS,
    load,
    mount,
    show,
    setMode,
    setConnected,
    start,
    stop,
    resize,
    onAction: (fn) => { onAction = fn; },
    shown: () => ({ ...shown }),
    replayIntro: () => { startIntro(); frame(true); },
    introAt: (sec) => { startIntro(); intro.manual = true; stepIntro(sec); stop(); renderer.render(scene, camera); },
    // (for screenshots and tests: a fixed angle)
    pose: (yaw, pitch, dist) => { view.tYaw = view.yaw = yaw; view.tPitch = view.pitch = pitch; if (dist) view.tDist = view.dist = dist; view.idleAt = performance.now(); },
    draw: () => { if (!renderer) return; placeCamera(); if (current) current.group.position.y = current.baseY || 0; updateEffects(1); renderer.render(scene, camera); },
  };
})();
