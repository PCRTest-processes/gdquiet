// GD Quiet page script: Settings > Creator tools (the developer's Discord account only; see
// app/app_owner.py). English only (data-no-i18n). Everything shown comes from the app; text
// from outside (release names, report notes, pull request titles) is escaped.

let ownerData = null;
let ownerLoading = false;
let ownerArmed = "";       // the release whose Install was clicked once (click again to go)
let ownerArmTimer = null;

function renderOwnerNav(state) {
  const on = Boolean(state.owner);
  $("nav-owner").hidden = !on;
  if (!on && navCurrent() === "owner") showPage("settings");
}

async function ownerLoad(refresh) {
  const a = api();
  if (!a || !a.get_owner_info || ownerLoading) return;
  ownerLoading = true;
  $("own-refresh").disabled = true;
  $("own-refresh").textContent = "Loading…";
  try {
    ownerData = await a.get_owner_info(Boolean(refresh));
    renderOwner();
  } catch (_) {
    // (stays as it was)
  } finally {
    ownerLoading = false;
    $("own-refresh").disabled = false;
    $("own-refresh").textContent = "Refresh";
  }
}

function ownAgo(iso) {
  const t = Date.parse(iso || "");
  if (!t) return "";
  const s = Math.max(0, Math.round((Date.now() - t) / 1000));
  if (s < 90) return `${s}s ago`;
  if (s < 5400) return `${Math.round(s / 60)} min ago`;
  if (s < 129600) return `${Math.round(s / 3600)} h ago`;
  return `${Math.round(s / 86400)} days ago`;
}

function ownErr(part) {
  return part && !Array.isArray(part) && part.error ? `<p class="sub-desc own-bad">Couldn't load: ${escapeHtml(part.error)}</p>` : "";
}

function ownKv(label, value, cls = "") {
  return `<div class="dev-kv"><span>${escapeHtml(label)}</span><b class="${cls}">${escapeHtml(value === "" || value == null ? "—" : String(value))}</b></div>`;
}

function renderOwner() {
  const d = ownerData || {};
  if (!d.owner) {
    $("own-local").innerHTML = '<p class="sub-desc">Sign in with the developer\'s Discord account to use this tab.</p>';
    return;
  }
  $("own-when").textContent = d.fetched_at ? `updated ${ownAgo(new Date(d.fetched_at * 1000).toISOString())}` : "";

  const l = d.local || {};
  $("own-local").innerHTML = [
    ownKv("Version", `${l.version} (${l.kind})`),
    ownKv("Beta pack", l.beta_pack || "none"),
    ownKv("Update pack", l.update_pack || "none"),
    ownKv("Stable underneath", l.base || l.version),
    ownKv("Launcher", l.launcher || (l.packaged ? "" : "not installed (running from the code)")),
    ownKv("Python", l.python),
    ownKv("Admin key on this PC", l.admin_key ? "yes (%USERPROFILE%\\.gdquiet-admin-key)" : "no", l.admin_key ? "own-ok" : ""),
  ].join("");

  // Releases
  const rel = Array.isArray(d.releases) ? d.releases : null;
  if (rel) {
    const stable = rel.find((r) => !r.prerelease && r.tag !== "installer");
    const beta = rel.find((r) => r.prerelease);
    const rows = rel.filter((r) => r.tag !== "installer").map((r) => {
      const what = [r.has_app ? "whole app" : "", r.beta_pack ? "beta pack" : "",
        r.patches.length ? `${r.patches.length} update pack${r.patches.length > 1 ? "s" : ""}` : ""].filter(Boolean).join(" + ");
      const mine = r.tag === `v${l.version}`;
      // The version under an active beta or update pack: installing it brings the pack back.
      const under = Boolean(l.under_pack) && r.tag === `v${l.under_pack}`;
      const btn = mine ? '<span class="own-tag">this copy</span>'
        : under ? '<span class="own-tag" title="Under this copy\'s pack: Settings › Beta updates › Go back to stable tests it">under the pack</span>'
        : r.has_app ? `<button type="button" class="btn ghost sm" data-own-install="${escapeHtml(r.tag)}">${ownerArmed === r.tag ? "Click to install" : "Install"}</button>` : "";
      return `<div class="own-row"><span class="own-main"><b>${escapeHtml(r.tag)}</b>${r.prerelease ? ' <span class="own-tag beta">beta</span>' : ""}<span class="sub-desc"> ${escapeHtml(ownAgo(r.published_at))} · ${escapeHtml(what || "—")}${r.setup ? ` · Setup ${escapeHtml(r.setup)}…` : ""}</span></span>${btn}<button type="button" class="link-btn" data-own-url="${escapeHtml(r.url)}">GitHub</button></div>`;
    }).join("");
    $("own-releases").innerHTML =
      `<div class="dev-kvs">${ownKv("Newest stable", stable ? stable.tag : "")}${ownKv("Newest beta", beta ? beta.tag : "")}</div>` + rows;
  } else {
    $("own-releases").innerHTML = ownErr(d.releases);
  }

  // GitHub
  const runs = Array.isArray(d.runs) ? d.runs : [];
  const pulls = Array.isArray(d.pulls) ? d.pulls : [];
  const repo = d.repo && !d.repo.error ? d.repo : {};
  const runRows = runs.map((r) => {
    const state = r.status !== "completed" ? "running" : r.conclusion === "success" ? "ok" : (r.conclusion || "?");
    const cls = state === "ok" ? "own-ok" : state === "running" ? "own-run" : "own-bad";
    return `<div class="own-row"><span class="own-main"><b class="${cls}">${escapeHtml(state)}</b> ${escapeHtml(r.name || "")}<span class="sub-desc"> · ${escapeHtml(r.title || r.branch || "")} · ${escapeHtml(ownAgo(r.at))}</span></span><button type="button" class="link-btn" data-own-url="${escapeHtml(r.url || "")}">Open</button></div>`;
  }).join("");
  const pullRows = pulls.map((p) => `<div class="own-row"><span class="own-main">#${escapeHtml(String(p.number))} ${escapeHtml(p.title || "")}<span class="sub-desc"> · ${escapeHtml(p.by || "")}</span></span><button type="button" class="link-btn" data-own-url="${escapeHtml(p.url || "")}">Open</button></div>`).join("");
  // An error says so (GitHub's rate limit used to look like "None": no builds, no pull requests).
  const none = '<p class="sub-desc">None</p>';
  $("own-github").innerHTML =
    (ownErr(d.repo) || `<div class="dev-kvs">${ownKv("Open issues + pull requests", repo.open_issues_count)}${ownKv("Stars", repo.stargazers_count)}</div>`) +
    `<div class="own-sub">Latest builds</div>${ownErr(d.runs) || runRows || none}` +
    `<div class="own-sub">Open pull requests</div>${ownErr(d.pulls) || pullRows || none}`;

  // Online services
  const h = d.health && !d.health.error ? d.health : null;
  const st = d.status && !d.status.error ? d.status : null;
  let svc = "";
  if (h) {
    svc += ownKv("Helper", h.ok ? "working" : "PROBLEM", h.ok ? "own-ok" : "own-bad");
    svc += ownKv("Latest it offers", h.latest || "");
    Object.entries(h.checks || {}).forEach(([k, v]) => { svc += ownKv(`  ${k}`, v, v === "ok" ? "own-ok" : "own-bad"); });
  } else {
    svc += ownErr(d.health);
  }
  if (!st) svc += ownErr(d.status);
  if (st) {
    const flagged = (st.flagged || []).map((f) => `${f.name}: ${f.status}`).join(", ");
    svc += ownKv("Flagged parts", flagged || "none", flagged ? "own-bad" : "own-ok");
    svc += ownKv("Open incidents", (st.incidents || []).map((i) => i.name || i.title || "incident").join(", ") || "none");
  }
  $("own-services").innerHTML = `<div class="dev-kvs">${svc}</div>`;

  // Players (needs the admin key file)
  const ad = d.admin;
  if (!l.admin_key) {
    $("own-players").innerHTML = '<p class="sub-desc">Reports and lag stats need the helper\'s admin key in <code>%USERPROFILE%\\.gdquiet-admin-key</code> on this PC (it only goes to GD Quiet\'s helper).</p>';
  } else if (!ad || ad.error) {
    $("own-players").innerHTML = ownErr(ad) || '<p class="sub-desc">No answer from the helper.</p>';
  } else {
    const t = ad.totals || {};
    const reports = (ad.reports || []).map((r) => `<div class="own-row"><span class="own-main"><b>${escapeHtml(r.kind || "")}</b> ${escapeHtml(r.app_version || "")}<span class="sub-desc"> · ${escapeHtml(ownAgo(new Date((r.created_at || 0) * 1000).toISOString()))}${r.files ? ` · ${r.files} file${r.files > 1 ? "s" : ""}` : ""} · ${escapeHtml(String(r.note || "").slice(0, 120))}</span></span><span class="own-tag">${escapeHtml(r.id || "")}</span></div>`).join("");
    const versions = (ad.versions || []).map((v) => `${v.app_version} (${v.installs ?? v.n ?? "?"})`).join(", ");
    $("own-players").innerHTML =
      `<div class="dev-kvs">${ownKv("PCs sharing lag stats (7 days)", t.installs_7d)}${ownKv("…in the last 24 h", t.installs_24h)}${ownKv("Reports (7 days)", t.reports_7d)}${ownKv("Average CPU (7 days)", t.cpu_7d == null ? "" : `${Number(t.cpu_7d).toFixed(1)}%`)}${versions ? ownKv("Versions in use", versions) : ""}</div>` +
      `<div class="own-sub">Newest reports (the full ones are on the helper dashboard)</div>${reports || '<p class="sub-desc">None</p>'}`;
  }
}

// ---- the console ----

const ownConsoleHistory = [];
let ownConsoleAt = -1;

function ownConsoleAdd(text, cls) {
  const out = $("own-console-out");
  const line = document.createElement("div");
  if (cls) line.className = cls;
  line.textContent = text;
  out.appendChild(line);
  while (out.childNodes.length > 400) out.removeChild(out.firstChild);
  out.scrollTop = out.scrollHeight;
}

async function ownConsoleRun() {
  const input = $("own-console-in");
  const line = input.value.trim();
  if (!line) return;
  input.value = "";
  input.rows = 1;
  if (ownConsoleHistory[ownConsoleHistory.length - 1] !== line) ownConsoleHistory.push(line);
  if (ownConsoleHistory.length > 100) ownConsoleHistory.shift();
  ownConsoleAt = -1;
  if (line === "clear") {
    $("own-console-out").textContent = "";
    return;
  }
  ownConsoleAdd(`> ${line}`, "cmd");
  const a = api();
  if (!a || !a.owner_console) return;
  try {
    const res = await a.owner_console(line);
    if (res && res.out) ownConsoleAdd(res.out, res.ok ? "" : "bad");
  } catch (err) {
    ownConsoleAdd(String(err), "bad");
  }
}

// Tab: finishes a command's name (the names from help, asked once).
let ownConsoleNames = null;
async function ownConsoleComplete(input) {
  if (ownConsoleNames === null && api() && api().owner_console) {
    try {
      const res = await api().owner_console("help");
      ownConsoleNames = String(res.out || "").split("\n").map((l) => l.trim().split(/\s+/)[0]).filter(Boolean);
    } catch (_) { ownConsoleNames = []; }
  }
  const typed = input.value.trim().toLowerCase();
  if (!typed || typed.includes(" ")) return;
  const hits = (ownConsoleNames || []).filter((n) => n.startsWith(typed));
  if (hits.length === 1) input.value = hits[0] + " ";
  else if (hits.length > 1) ownConsoleAdd(hits.join("  "), "hint");
}

function ownConsoleBind() {
  const input = $("own-console-in");
  $("own-console-run").addEventListener("click", ownConsoleRun);
  $("own-console-clear").addEventListener("click", () => { $("own-console-out").textContent = ""; input.focus(); });
  $("own-console-copy").addEventListener("click", async () => {
    const btn = $("own-console-copy");
    const ok = await copyText($("own-console-out").innerText || "");
    btn.textContent = ok ? "Copied" : "Couldn't copy";
    setTimeout(() => { btn.textContent = "Copy output"; }, 1500);
  });
  $("con-quick").addEventListener("click", (e) => {
    const b = e.target.closest("[data-con]");
    if (!b) return;
    input.value = b.dataset.con;
    ownConsoleRun();
  });
  input.addEventListener("input", () => { input.rows = Math.min(8, input.value.split("\n").length); });
  input.addEventListener("keydown", (e) => {
    if (e.key === "Tab" && !e.shiftKey) {
      e.preventDefault();
      ownConsoleComplete(input);
    } else if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      ownConsoleRun();
    } else if (e.key === "l" && e.ctrlKey) {
      e.preventDefault();
      $("own-console-out").textContent = "";
    } else if ((e.key === "ArrowUp" || e.key === "ArrowDown") && !input.value.includes("\n") && ownConsoleHistory.length) {
      e.preventDefault();
      if (e.key === "ArrowUp") ownConsoleAt = ownConsoleAt < 0 ? ownConsoleHistory.length - 1 : Math.max(0, ownConsoleAt - 1);
      else ownConsoleAt = ownConsoleAt < 0 ? -1 : ownConsoleAt + 1;
      if (ownConsoleAt >= ownConsoleHistory.length) ownConsoleAt = -1;
      input.value = ownConsoleAt < 0 ? "" : ownConsoleHistory[ownConsoleAt];
    }
  });
}

function ownerBind() {
  ownConsoleBind();
  $("own-refresh").addEventListener("click", () => ownerLoad(true));
  $("view-owner").addEventListener("click", async (e) => {
    const open = e.target.closest("[data-own-open]");
    if (open) {
      const a = api();
      if (a && a.owner_open) a.owner_open(open.dataset.ownOpen);
      return;
    }
    const link = e.target.closest("[data-own-url]");
    if (link) {   // (the app only opens pages of GD Quiet's own repo)
      const a = api();
      if (a && a.owner_open) a.owner_open(link.dataset.ownUrl || "");
      return;
    }
    const inst = e.target.closest("[data-own-install]");
    if (inst) {
      const tag = inst.dataset.ownInstall;
      if (ownerArmed !== tag) {   // first click arms it (installing restarts GD Quiet)
        ownerArmed = tag;
        clearTimeout(ownerArmTimer);
        ownerArmTimer = setTimeout(() => { ownerArmed = ""; renderOwner(); }, 4000);
        renderOwner();
        return;
      }
      ownerArmed = "";
      inst.disabled = true;
      inst.textContent = "Restarting…";
      await mutate((a) => a.owner_install(tag));
    }
  });
}
