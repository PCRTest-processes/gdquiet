// GD Quiet page script: the 3D headphones on the Headphones tab (beta).
//
// Every model is built here from simple shapes (turned ear cups, a swept headband,
// cushions, buttons): original models in the style of each kind of headphones, with no
// logos or copied artwork. Drawn with three.js (vendor/three.min.js, MIT), which is only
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
    "sony-classic": { kind: "overear", label: "Sony WH-1000XM4", style: "classic",
      colors: { black: ["#1c1c1e", "#2b2b2d", "#b0844f"], silver: ["#d9d4cb", "#c9c2b6", "#b38f5b"], blue: ["#1f2b45", "#25324f", "#b08d5e"] } },
    "sony-sleek": { kind: "overear", label: "Sony WH-1000XM5", style: "sleek",
      colors: { black: ["#202022", "#2a2a2c", "#4a4c52"], silver: ["#e4e0d8", "#d4cfc5", "#bdb8af"], blue: ["#26324a", "#2c3955", "#3d4a66"] } },
    "soundcore": { kind: "overear", label: "Soundcore Life Q30", style: "fork",
      colors: { black: ["#18191b", "#232427", "#c9997f"], blue: ["#2a4d7a", "#1d2f4a", "#d6dbe3"], pink: ["#e8b8c0", "#d9a3ad", "#f3e3e6"] } },
    "buds-round": { kind: "earbuds", label: "Samsung Galaxy Buds2 Pro", style: "round",
      colors: { graphite: ["#3d3f44", "#4a4c52", "#2a2b2f"], white: ["#eeeeec", "#f6f6f4", "#d4d4cf"], purple: ["#b7a6d6", "#cbbde6", "#9d8fbc"] } },
    "buds-disc": { kind: "earbuds", label: "Sony WF-1000XM5", style: "disc",
      colors: { black: ["#1d1d1f", "#2a2a2c", "#b07a52"], silver: ["#e2ddd3", "#f1ede6", "#c2a67c"] } },
  };

  // ---------- loading three.js (only when the tab is opened) ----------

  function load() {
    if (three) return Promise.resolve(three);
    if (loading) return loading;
    loading = new Promise((resolve, reject) => {
      if (window.THREE) { three = window.THREE; resolve(three); return; }
      const s = document.createElement("script");
      s.src = "vendor/three.min.js";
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

    scene.add(new T.HemisphereLight(0xffffff, 0x30343c, 0.55));
    const key = new T.DirectionalLight(0xffffff, 1.7);
    key.position.set(12, 28, 20);
    key.castShadow = true;
    key.shadow.mapSize.set(2048, 2048);
    Object.assign(key.shadow.camera, { left: -24, right: 24, top: 24, bottom: -24, near: 2, far: 90 });
    key.shadow.bias = -0.0004;
    key.shadow.normalBias = 0.03;
    key.shadow.radius = 5;
    scene.add(key);
    const rim = new T.DirectionalLight(0x9fd6e8, 1.6);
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
    const box = new T.Mesh(new T.BoxGeometry(60, 40, 60), new T.MeshBasicMaterial({ color: 0x23262b, side: T.BackSide }));
    room.add(box);
    const panel = (w, h, color, x, y, z, ry, rx = 0) => {
      const m = new T.Mesh(new T.PlaneGeometry(w, h), new T.MeshBasicMaterial({ color, side: T.DoubleSide }));
      m.position.set(x, y, z);
      m.rotation.set(rx, ry, 0);
      room.add(m);
    };
    panel(30, 14, 0xffffff, 0, 19, 0, 0, Math.PI / 2);          // top softbox
    panel(18, 24, 0xe8f6ff, -29, 4, 6, Math.PI / 2);            // left
    panel(14, 20, 0xfff1e0, 29, 2, -8, -Math.PI / 2);           // right, warm
    panel(40, 6, 0x6fbfd3, 0, -4, -29, 0);                      // a teal strip behind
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
      shell: new T.MeshPhysicalMaterial({ color: body, roughness: 0.48, metalness: 0, clearcoat: 0.35, clearcoatRoughness: 0.5, envMapIntensity: 0.9 }),
      matte: new T.MeshPhysicalMaterial({ color: body, roughness: 0.78, metalness: 0, envMapIntensity: 0.6 }),
      leather: new T.MeshPhysicalMaterial({ color: soft, roughness: 0.62, metalness: 0, sheen: 0.6, sheenRoughness: 0.5, sheenColor: new T.Color(0xffffff), envMapIntensity: 0.5 }),
      cloth: new T.MeshStandardMaterial({ color: 0x111215, roughness: 1, metalness: 0, side: T.DoubleSide }),
      clothInside: new T.MeshStandardMaterial({ color: 0x0c0d0f, roughness: 1, metalness: 0, side: T.BackSide }),
      metal: new T.MeshPhysicalMaterial({ color: accent, roughness: 0.28, metalness: 1, envMapIntensity: 1.2 }),
      steel: new T.MeshPhysicalMaterial({ color: 0x6d7179, roughness: 0.32, metalness: 1, envMapIntensity: 1.1 }),
      accent: new T.MeshPhysicalMaterial({ color: accent, roughness: 0.4, metalness: 0.6, clearcoat: 0.6, envMapIntensity: 1 }),
      button: new T.MeshPhysicalMaterial({ color: body, roughness: 0.35, metalness: 0.1, clearcoat: 0.8, emissive: new T.Color(0x000000) }),
      gloss: new T.MeshPhysicalMaterial({ color: body, roughness: 0.18, metalness: 0.05, clearcoat: 1, clearcoatRoughness: 0.08, envMapIntensity: 1.3 }),
      dark: new T.MeshStandardMaterial({ color: 0x050506, roughness: 0.6, metalness: 0.2 }),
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

  function lettering(text, color, w, h, weight = 700) {
    return printed((g, cw, ch) => {
      g.fillStyle = color;
      g.textAlign = "center";
      g.textBaseline = "middle";
      g.font = `${weight} ${Math.round(ch * 0.78)}px "Segoe UI", Arial, sans-serif`;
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

  // ---------- over-ear headphones ----------

  function cupProfile(R, depth, style) {
    if (style === "sleek") {
      return [[0, 0], [R * 0.45, 0.04], [R * 0.78, 0.22], [R * 0.95, 0.62], [R, depth * 0.55], [R * 0.99, depth * 0.85], [R * 0.95, depth]];
    }
    if (style === "fork") {
      return [[0, 0], [R * 0.5, 0.02], [R * 0.86, 0.18], [R * 0.99, 0.55], [R, depth * 0.6], [R * 0.97, depth]];
    }
    return [[0, 0], [R * 0.5, 0.06], [R * 0.82, 0.3], [R * 0.97, 0.86], [R, depth * 0.62], [R * 0.96, depth]];
  }

  function earCup(side, m, style, P) {
    const T = three;
    const g = new T.Group();
    const R = P.R, depth = P.depth, oval = P.oval;
    // The shell, its outer face toward -x (left) or +x (right): built facing -x, mirrored for the right.
    const shell = mesh(turned(cupProfile(R, depth, style), 72, oval), style === "sleek" ? m.matte : m.shell, "shell");
    g.add(shell);
    const inside = mesh(shell.geometry, m.clothInside);   // the inside of the shell
    inside.scale.set(1, 0.965, 0.965);
    inside.position.x = 0.08;
    g.add(inside);
    // The cushion: a soft ring on the open side, toward the head.
    const cush = mesh(new T.TorusGeometry(R * 0.8, P.cushion, 24, 72), m.leather, "cushion");
    cush.rotation.y = Math.PI / 2;
    cush.scale.set(0.72, oval * 1.02, 1.04);
    cush.position.x = depth + P.cushion * 0.18;
    g.add(cush);
    const inner = mesh(new T.CircleGeometry(R * 0.82, 48), m.cloth, "cloth");
    inner.rotation.y = Math.PI / 2;
    inner.scale.set(1, oval, 1);
    inner.position.x = depth + 0.05;
    g.add(inner);
    // Microphone holes around the outer face.
    const holeGeo = new T.CircleGeometry(0.11, 12);
    for (let i = 0; i < (style === "sleek" ? 4 : 2); i++) {
      const a = (style === "sleek" ? -0.9 + i * 0.6 : -0.35 + i * 0.7) + Math.PI / 2;
      const r = R * (style === "sleek" ? 0.84 : 0.62);
      const hole = mesh(holeGeo, m.dark);
      hole.position.set(-0.02 + (style === "sleek" ? 0.12 : 0.03), Math.cos(a) * r * oval, Math.sin(a) * r);
      hole.lookAt(hole.position.clone().add(new T.Vector3(-1, 0, 0)));
      g.add(hole);
    }
    if (style === "classic") {
      // The gold microphone slit on the front of each cup's outer face.
      const slit = mesh(new T.CapsuleGeometry(0.12, 0.55, 6, 12), m.metal, "mic");
      slit.scale.set(1, 1, 0.35);
      const a = Math.PI * 0.32, r = R * 0.5;
      slit.position.set(0.07, Math.cos(a) * r * oval, Math.sin(a) * r);
      slit.rotation.set(0, Math.PI / 2, -0.5);
      g.add(slit);
    }
    if (style === "fork") {
      // A round face plate with the emblem (a ring and a stroke), in the accent color.
      const plate = mesh(new T.CylinderGeometry(R * 0.6, R * 0.62, 0.14, 64), m.gloss, "plate");
      plate.rotation.z = Math.PI / 2;
      plate.scale.set(1, 1, 1);
      plate.position.x = -0.04;
      g.add(plate);
      const accent = "#" + m.metal.color.getHexString();
      const mark = printed((c, cw, ch) => {
        c.strokeStyle = accent;
        c.lineCap = "round";
        c.lineWidth = cw * 0.06;
        c.beginPath();
        c.arc(cw * 0.47, ch * 0.56, cw * 0.17, 0, Math.PI * 2);
        c.stroke();
        c.beginPath();
        c.moveTo(cw * 0.5, ch * 0.24);
        c.lineTo(cw * 0.78, ch * 0.2);
        c.stroke();
      }, 1.5, 1.5, 256);
      mark.position.x = -0.13;
      mark.rotation.y = -Math.PI / 2;
      g.add(mark);
    }
    if (side === "right") g.scale.x = -1;
    return g;
  }

  // A point on a cup's rim (in the cup's own space, outer face toward -x) at angle a
  // (0 = top, PI/2 = back), and the way out from the surface there.
  function rimPoint(P, a, depthPart = 0.55, inset = 0) {
    const T = three;
    const r = P.R - inset;
    const x = P.depth * depthPart;
    return { pos: new T.Vector3(x, Math.cos(a) * r * P.oval, Math.sin(a) * r), normal: new T.Vector3(0, Math.cos(a) * P.oval, Math.sin(a)).normalize() };
  }

  function overEar(def, m) {
    const T = three;
    const style = def.style;
    const g = new T.Group();
    const P = style === "sleek" ? { R: 3.4, depth: 2.6, oval: 1.17, cushion: 0.85, gap: 8.0 }
      : style === "fork" ? { R: 3.8, depth: 2.7, oval: 1.06, cushion: 1.0, gap: 8.7 }
        : { R: 3.55, depth: 2.4, oval: 1.18, cushion: 0.9, gap: 8.3 };
    const cupTop = P.R * P.oval;
    const parts = { swivel: {} };
    const xEnd = P.gap + 0.4;

    // Each cup hangs on a swivel under its end of the headband, with its yoke or fork, and
    // is turned a little toward you (like on a display stand) so its face shows from the front.
    ["left", "right"].forEach((side) => {
      const sign = side === "left" ? -1 : 1;
      const swivel = new T.Group();
      swivel.position.x = sign * xEnd;
      swivel.rotation.y = -sign * 0.72;
      g.add(swivel);
      parts.swivel[side] = swivel;
      const cup = earCup(side, m, style, P);
      // The outer face looks away from the head, the cushion toward it.
      cup.position.x = sign * (P.gap + P.depth * 0.5) - sign * xEnd;
      cup.rotation.z = sign * 0.04;
      swivel.add(cup);
      parts[side] = cup;
    });

    // Headband
    const yTop = cupTop + (style === "sleek" ? 6.6 : style === "fork" ? 6.9 : 6.2);
    const yEnd = cupTop + (style === "fork" ? 2.6 : 2.2);
    const band = new T.CatmullRomCurve3([
      new T.Vector3(-xEnd, yEnd, 0), new T.Vector3(-xEnd * 0.92, yTop * 0.78, 0), new T.Vector3(-xEnd * 0.6, yTop * 0.97, 0),
      new T.Vector3(0, yTop + 0.2, 0),
      new T.Vector3(xEnd * 0.6, yTop * 0.97, 0), new T.Vector3(xEnd * 0.92, yTop * 0.78, 0), new T.Vector3(xEnd, yEnd, 0),
    ], false, "centripetal");
    if (style === "sleek") {
      g.add(mesh(sweep(band, roundedRect(0.62, 2.5, 0.3, 5), 140), m.matte, "band"));
      g.add(mesh(sweep(band, roundedRect(0.5, 2.0, 0.24, 5).map(([u, v]) => [u - 0.42, v]), 140, (t) => (t > 0.12 && t < 0.88 ? 1 : 0.001)), m.leather, "pad"));
    } else if (style === "fork") {
      g.add(mesh(sweep(band, roundedRect(1.0, 3.2, 0.45, 5), 140), m.shell, "band"));
      g.add(mesh(sweep(band, roundedRect(1.0, 2.7, 0.48, 6).map(([u, v]) => [u - 0.85, v]), 140, (t) => (t > 0.18 && t < 0.82 ? 1 : 0.001)), m.leather, "pad"));
    } else {
      g.add(mesh(sweep(band, roundedRect(0.9, 3.1, 0.42, 5), 140), m.shell, "band"));
      g.add(mesh(sweep(band, roundedRect(0.8, 2.6, 0.38, 6).map(([u, v]) => [u - 0.72, v]), 140, (t) => (t > 0.16 && t < 0.84 ? 1 : 0.001)), m.leather, "pad"));
    }

    // Sliders and how the cups hang from them
    ["left", "right"].forEach((side) => {
      const sign = side === "left" ? -1 : 1;
      const x = sign * xEnd;
      if (style === "sleek") {
        // a thin rod into a small hinge on top of the cup
        const rod = mesh(new T.CylinderGeometry(0.16, 0.16, yEnd - cupTop + 1.4, 18), m.steel, "slider");
        rod.position.set(x - sign * 0.05, (yEnd + cupTop) / 2 + 0.6, 0);
        const cap = mesh(new T.CapsuleGeometry(0.42, 1.8, 6, 16), m.matte, "band-end");
        cap.rotation.x = Math.PI / 2;
        cap.position.set(x - sign * 0.05, yEnd + 0.15, 0);
        g.add(cap);
        g.add(rod);
        const logo = lettering("SONY", "#" + m.accent.color.getHexString(), 1.4, 0.36, 600);
        logo.position.set(x - sign * 0.05 + sign * 0.44 * Math.cos(0.6), yEnd + 0.15, 0.44 * Math.sin(0.6));
        logo.rotation.y = sign * Math.PI / 2 - sign * 0.6;
        g.add(logo);
        const hinge = mesh(new T.CapsuleGeometry(0.34, 0.9, 6, 16), m.matte, "hinge");
        hinge.rotation.x = Math.PI / 2;
        hinge.position.set(-sign * 0.05, cupTop + 0.15, 0);
        parts.swivel[side].add(hinge);
      } else if (style === "fork") {
        // a U-shaped fork around the cup
        // the fork comes down both sides of the cup to pins at its middle
        const fork = new T.CatmullRomCurve3([
          new T.Vector3(0, 0.1, -(P.R + 0.25)), new T.Vector3(0, cupTop * 0.7, -(P.R + 0.3)), new T.Vector3(0, cupTop + 0.9, -P.R * 0.55),
          new T.Vector3(0, cupTop + 1.25, 0),
          new T.Vector3(0, cupTop + 0.9, P.R * 0.55), new T.Vector3(0, cupTop * 0.7, P.R + 0.3), new T.Vector3(0, 0.1, P.R + 0.25),
        ]);
        const forkGeo = new T.TubeGeometry(fork, 96, 0.34, 14, false);
        parts.swivel[side].add(mesh(forkGeo, m.shell, "fork"));
        const stem = mesh(new T.CylinderGeometry(0.42, 0.42, yEnd - cupTop - 0.4, 18), m.steel, "slider");
        stem.position.set(x, (yEnd + cupTop) / 2 + 1.0, 0);
        g.add(stem);
        [-1, 1].forEach((zs) => {
          const pin = mesh(new T.CylinderGeometry(0.36, 0.36, 0.7, 16), m.shell);
          pin.rotation.z = Math.PI / 2;
          pin.position.set(sign * 0.05, 0.1, zs * (P.R + 0.25));
          parts.swivel[side].add(pin);
        });
      } else {
        // a flat metal slider into a yoke that holds the cup at its top
        const slide = mesh(roundedBox(0.34, yEnd - cupTop + 1.6, 1.3, 0.14), m.steel, "slider");
        slide.position.set(x, (yEnd + cupTop) / 2 + 0.75, 0);
        const cap = mesh(roundedBox(1.25, 1.1, 3.25, 0.4), m.shell, "band-end");
        cap.position.set(x, yEnd + 0.25, 0);
        cap.rotation.y = -sign * 0.5;   // (turned toward you a little, like the cups)
        g.add(cap);
        g.add(slide);
        const logo = lettering("SONY", "#" + m.metal.color.getHexString(), 2.3, 0.62);
        const out = 0.625 + 0.32 + 0.012;   // (half its width plus its rounded edge: roundedBox grows by the bevel)
        logo.position.set(x + sign * out * Math.cos(0.5), yEnd + 0.25, out * Math.sin(0.5));
        logo.rotation.y = sign * Math.PI / 2 - sign * 0.5;
        g.add(logo);
        const yoke = mesh(new T.CapsuleGeometry(0.42, 1.6, 6, 16), m.shell, "hinge");
        yoke.rotation.x = Math.PI / 2;
        yoke.position.set(-sign * 0.1, cupTop + 0.05, 0);
        parts.swivel[side].add(yoke);
      }
    });

    // Controls on the left cup (as on the real kind): power and the noise button on the
    // back edge; the right cup's outer face is a touch panel.
    const left = parts.left;
    const pillGeo = new T.CapsuleGeometry(0.2, style === "fork" ? 0.55 : 0.42, 6, 14);
    const dotGeo = new T.CylinderGeometry(0.28, 0.28, 0.22, 24);
    const place = (geo, action, label, a, depthPart) => {
      const { pos, normal } = rimPoint(P, a, depthPart, -0.02);
      const b = control(action, label, geo, m.button, normal);
      b.position.copy(pos);
      b.quaternion.setFromUnitVectors(new T.Vector3(0, 1, 0), normal);
      b.userData.rest = pos.clone();
      left.add(b);
      return b;
    };
    place(dotGeo, "power", "Power: battery and connection", Math.PI * 0.72, 0.55);
    place(pillGeo, "nc", "NC/AMB button: next noise mode", Math.PI * 0.86, 0.55);
    // LED next to the power button
    const ledInfo = rimPoint(P, Math.PI * 0.64, 0.55, -0.01);
    const led = mesh(new T.SphereGeometry(0.09, 12, 8), m.led.clone(), "led");
    led.position.copy(ledInfo.pos);
    left.add(led);
    parts.led = led;

    // Touch panel: the outer face of the right cup (the Life Q30 has buttons instead).
    const right = parts.right;
    if (style !== "fork") {
    const panelGeo = new T.CircleGeometry(P.R * (style === "sleek" ? 0.7 : 0.74), 64);
    // A satin panel with fine rings, a shade off the shell (not a mirror).
    const panelMat = m.shell.clone();
    panelMat.roughness = 0.32;
    panelMat.clearcoat = 0.5;
    panelMat.clearcoatRoughness = 0.35;
    panelMat.color.offsetHSL(0, 0, -0.025);
    panelMat.map = ringTexture();
    const touch = control("touch", "Touch panel: tap and swipe for music (GD Quiet doesn't use it)", panelGeo, panelMat, new T.Vector3(-1, 0, 0));
    touch.rotation.y = -Math.PI / 2;
    touch.scale.set(1, P.oval, 1);
    touch.position.x = -0.02;
    right.add(touch);
    }

    parts.waveAnchors = [
      { side: "left", R: P.R, oval: P.oval, depth: P.depth },
      { side: "right", R: P.R, oval: P.oval, depth: P.depth },
    ];
    g.position.y = -2.4;
    return { group: g, parts };
  }

  // ---------- earbuds and their case ----------

  function bud(def, m, side) {
    const T = three;
    const g = new T.Group();
    if (def.style === "disc") {
      // WF-1000XM5: a small rounded glossy bud with a matte, gently domed touch face.
      const body = mesh(new T.SphereGeometry(1.0, 48, 32), m.gloss, "body");
      body.scale.set(1, 0.96, 0.86);
      g.add(body);
      const face = control(`tap-${side}`, side === "left" ? "Left earbud: tap for the next noise mode" : "Right earbud: tap (music; GD Quiet doesn't use it)",
        new T.SphereGeometry(1.0, 48, 20, 0, Math.PI * 2, 0, Math.PI * 0.3), m.matte, new T.Vector3(0, 0, 1));
      // (The bud's own front cap, a hair bigger: flush with it. Built around +y, turned to face you.)
      face.rotation.x = Math.PI / 2;
      face.scale.set(1.008, 0.86 * 1.008, 0.96 * 1.008);
      g.add(face);
      // The copper microphone dot on the glossy edge, near the top.
      const mx = side === "left" ? 0.46 : -0.46, my = 0.52;
      const mz = 0.86 * Math.sqrt(Math.max(0, 1 - mx * mx - (my / 0.96) ** 2));
      const mic = mesh(new T.CircleGeometry(0.13, 24), m.metal, "mic");
      mic.position.set(mx * 1.01, my * 1.01, mz * 1.01);
      mic.lookAt(mic.position.clone().add(new T.Vector3(mx, my / 0.92, mz / 0.74)));
      g.add(mic);
    } else {
      const body = mesh(new T.SphereGeometry(1.0, 40, 28), m.shell, "body");
      body.scale.set(1.08, 0.92, 0.78);
      g.add(body);
      // Galaxy Buds2 Pro: a glossy bean with a flat-ish matte touch area on the outside.
      body.material = m.gloss;
      const face = control(`tap-${side}`, side === "left" ? "Left earbud: touch and hold for the next noise mode" : "Right earbud: tap (music; GD Quiet doesn't use it)",
        new T.SphereGeometry(1.0, 40, 20, 0, Math.PI * 2, 0, Math.PI * 0.27), m.matte, new T.Vector3(0, 0, 1));
      face.rotation.x = Math.PI / 2;
      face.scale.set(1.08 * 1.008, 0.78 * 1.008, 0.92 * 1.008);
      g.add(face);
      const mic = mesh(new T.CircleGeometry(0.09, 14), m.dark);
      mic.position.set(-0.55, 0.42, 0.62);
      g.add(mic);
    }
    // the ear tip, toward the ear
    const tipGeo = new T.LatheGeometry([new T.Vector2(0.01, 0), new T.Vector2(0.5, 0.05), new T.Vector2(0.58, 0.32), new T.Vector2(0.45, 0.62), new T.Vector2(0.22, 0.7), new T.Vector2(0.01, 0.7)], 36);
    const tipM = mesh(tipGeo, m.tip, "eartip");
    tipM.rotation.x = -Math.PI / 2 - 0.35;
    tipM.position.set(side === "left" ? 0.25 : -0.25, -0.15, -0.75);
    g.add(tipM);
    const nozzle = mesh(new T.CylinderGeometry(0.3, 0.36, 0.5, 20), m.matte);
    nozzle.rotation.x = -Math.PI / 2 - 0.35;
    nozzle.position.set(side === "left" ? 0.2 : -0.2, -0.08, -0.55);
    g.add(nozzle);
    return g;
  }

  function earbuds(def, m) {
    const T = three;
    const g = new T.Group();
    const parts = {};
    // The case, open, behind the buds.
    const caseGroup = new T.Group();
    const disc = def.style === "disc";
    const w = disc ? 6.6 : 5.2, h = disc ? 2.4 : 2.7, d = disc ? 3.5 : 5.0;
    const cr = disc ? 1.18 : 1.35;
    const base = control("case", "Charging case: battery", roundedBox(w, h, d, cr), m.matte, new T.Vector3(0, 0, 1));
    caseGroup.add(base);
    const lid = new T.Group();
    const lidMesh = mesh(roundedBox(w, h * 0.62, d, disc ? 1.1 : cr), m.matte, "lid");
    lidMesh.position.set(0, h * 0.31, d / 2);
    lid.add(lidMesh);
    lid.position.set(0, h / 2, -d / 2);
    lid.rotation.x = -1.95;
    caseGroup.add(lid);
    // The two wells the buds sit in.
    [-1, 1].forEach((sx) => {
      const well = mesh(new T.CylinderGeometry(disc ? 0.9 : 0.95, disc ? 0.9 : 0.95, 0.06, 40), m.dark);
      well.scale.set(1, 1, disc ? 1 : 1.22);
      well.position.set(sx * w * 0.22, h / 2 + 0.01, disc ? 0 : 0.15);
      caseGroup.add(well);
    });
    const caseLed = mesh(new T.SphereGeometry(0.08, 10, 8), m.led.clone(), "led");
    caseLed.position.set(0, -h * 0.05, d / 2 + 0.02);
    caseGroup.add(caseLed);
    parts.led = caseLed;
    caseGroup.position.set(0, -4.2, -3.2);
    caseGroup.rotation.y = 0.08;
    g.add(caseGroup);
    parts.lid = lid;
    parts.lidOpen = -1.95;

    // The two buds, floating in front, angled like they'd sit in your ears.
    [["left", -3.1], ["right", 3.1]].forEach(([side, x]) => {
      const b = bud(def, m, side);
      b.position.set(x * 1.05, 0.6, 1.8);
      // turned so their touch surfaces face you
      b.rotation.set(0.1, side === "left" ? -0.35 : 0.35, side === "left" ? 0.2 : -0.2);
      b.scale.setScalar(1.35);
      g.add(b);
      parts[side] = b;
      // Where it sits in the case (touch surface up), for the opening animation.
      b.userData.rest = { pos: b.position.clone(), quat: b.quaternion.clone(), scale: 1.35 };
      b.userData.seat = {
        pos: new T.Vector3((side === "left" ? -1 : 1) * w * 0.2, -4.2 + h / 2 + 0.25, -3.2 + 0.15),
        quat: new T.Quaternion().setFromEuler(new T.Euler(-1.45, side === "left" ? 0.25 : -0.25, 0)),
        scale: 0.72,
      };
    });
    parts.waveAnchors = [
      { side: "left", x: -3.25, y: 0.6, z: 1.8, R: 1.5, oval: 1, bud: true },
      { side: "right", x: 3.25, y: 0.6, z: 1.8, R: 1.5, oval: 1, bud: true },
    ];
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
        holder.rotation.y = a.side === "left" ? -0.7 : 0.7;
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
      const target = anc ? 0.75 * fxGate : 0;
      s.material.uniforms.uAlpha.value += (target - s.material.uniforms.uAlpha.value) * Math.min(1, dt * 4);
      s.material.uniforms.uTime.value = clock;
      s.visible = s.material.uniforms.uAlpha.value > 0.01;
    });
    fx.waves.forEach((w) => {
      const u = w.userData;
      const p = (u.phase + clock * (anc ? 0.32 : 0.26)) % 1;
      const base = u.bud ? 1.4 : 1.8;
      if (anc) {
        // in from far away, fading as they reach the shield
        const s = u.R * (base + 2.2 * (1 - p));
        w.scale.set(s, s * (u.bud ? 1 : u.oval), 1);
        w.position.z = 0;
        w.material.color.setHex(light ? 0x1b8aa0 : 0x41c6dc);
        w.material.opacity = Math.max(0, Math.sin(Math.PI * Math.min(1, (1 - p) * 1.25))) * (light ? 0.7 : 0.55) * fxGate;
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
    placeFloor();
    intro = null;
    fxGate = 1;
    if (def.kind === "earbuds" && !introPlayed.has(id)) {
      introPlayed.add(id);
      startIntro();
    }
    fxLight = null;   // (the new effects take the page's theme on the next frame)
    stage.add(fx.group);
    setConnected(connected);
    if (!sameModel) fitView(def.kind);
    exposure(def.kind);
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

  function fitView(kind) {
    view.fit = kind === "earbuds" ? 29 : 44;
    view.tDist = view.fit;
    view.tYaw = kind === "earbuds" ? -0.12 : -0.06;
    view.tPitch = kind === "earbuds" ? 0.26 : 0.1;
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
      b.position.y += Math.sin(Math.PI * k) * 1.8;            // up out of the case, then down
      b.quaternion.slerpQuaternions(seat.quat, rest.quat, k);
      b.rotateY(Math.sin(Math.PI * k) * (side === "left" ? -0.6 : 0.6));   // a little twirl on the way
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
    if (renderer) renderer.toneMappingExposure = kind === "earbuds" ? 1.25 : 0.95;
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
        view.tPitch = Math.max(-0.35, Math.min(0.9, view.tPitch + dy * 0.006));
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
    // Idle: a slow sway after a few seconds without touching it.
    const idle = performance.now() - view.idleAt > 4000 && !pointer.down;
    if (!pointer.down) {
      view.tYaw += view.vYaw;
      view.vYaw *= 0.9;
      if (idle) view.tYaw += (Math.sin(clock * 0.35) * 0.28 - 0.1 - view.tYaw) * Math.min(1, dt * 0.8);
    }
    view.yaw += (view.tYaw - view.yaw) * Math.min(1, dt * 8);
    view.pitch += (view.tPitch - view.pitch) * Math.min(1, dt * 8);
    view.dist += (view.tDist - view.dist) * Math.min(1, dt * 6);
    const cy = Math.cos(view.pitch);
    // A narrow stage needs the camera further back to fit the whole model in.
    const dist = view.dist * Math.max(1, (current && current.def.kind === "earbuds" ? 1.2 : 1.42) / camera.aspect);
    camera.position.set(Math.sin(view.yaw) * cy * dist, Math.sin(view.pitch) * dist + 1.2, Math.cos(view.yaw) * cy * dist);
    camera.lookAt(0, current && current.def.kind === "earbuds" ? -0.6 : -0.3, 0);
    if (current) {
      // a gentle float
      current.group.position.y = (current.def.kind === "earbuds" ? 0 : -2.4) + Math.sin(clock * 1.1) * 0.12;
      // pressed buttons pop back
      picks.forEach((p) => {
        if (p.userData.pressAt === undefined) return;
        const k = clock - p.userData.pressAt;
        const depth = k < 0.12 ? (k / 0.12) * 0.12 : Math.max(0, 0.12 * (1 - (k - 0.12) / 0.2));
        if (p.userData.rest) p.position.copy(p.userData.rest).addScaledVector(p.userData.pressDir, -depth);
        else p.scale.setScalar(1 - depth);
        if (k > 0.4) { delete p.userData.pressAt; if (p.userData.rest) p.position.copy(p.userData.rest); else p.scale.setScalar(1); }
      });
    }
    stepIntro(dt);
    updateEffects(dt);
    renderer.render(scene, camera);
    raf = requestAnimationFrame(tick);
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
  };
})();
