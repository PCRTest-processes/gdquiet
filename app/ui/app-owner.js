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
    const stable = rel.find((r) => !r.prerelease && !r.held && r.tag !== "installer");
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
      return `<div class="own-row"><span class="own-main"><b>${escapeHtml(r.tag)}</b>${r.prerelease ? ' <span class="own-tag beta">beta</span>' : ""}${r.held ? ' <span class="own-tag beta">held back</span>' : ""}<span class="sub-desc"> ${escapeHtml(ownAgo(r.published_at))} · ${escapeHtml(what || "—")}${r.setup ? ` · Setup ${escapeHtml(r.setup)}…` : ""}</span></span>${btn}<button type="button" class="link-btn" data-own-url="${escapeHtml(r.url)}">GitHub</button></div>`;
    }).join("");
    $("own-releases").innerHTML =
      `<div class="dev-kvs">${ownKv("Newest stable", stable ? stable.tag : "")}${ownKv("Newest beta", beta ? beta.tag : "")}</div>` + rows;
  } else {
    $("own-releases").innerHTML = ownErr(d.releases);
  }

  renderOwnerBack(d, l);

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

// Going back a version: which one's approved, or the ones that could be.
let ownerBackSays = "";
function renderOwnerBack(d, l) {
  const box = $("own-back"), back = d.go_back;
  const says = ownerBackSays ? `<p class="sub-desc own-bad">${escapeHtml(ownerBackSays)}</p>` : "";
  if (!l.admin_key || !back || back.error) {
    box.innerHTML = says + (!l.admin_key ? '<p class="sub-desc">This needs the admin key file on this PC.</p>' : ownErr(back) || '<p class="sub-desc">No answer from the helper.</p>');
    return;
  }
  const armed = (what, text, go) => `<button type="button" class="btn ghost sm" data-own-back="${what}" data-from="${escapeHtml(back.newest)}">${ownerArmed === `back-${what}` ? go : text}</button>`;
  if (back.on) {
    const fixed = back.newest !== back.on.bad;
    box.innerHTML = `${says}<div class="dev-kvs">${ownKv("Players can go back to", back.on.good, "own-ok")}${ownKv("Held back", back.on.bad, "own-bad")}`
      + `${ownKv("What they read", back.on.message || "(nothing about what's wrong)")}${ownKv("Since", ownAgo(new Date(back.on.at * 1000).toISOString()))}</div>`
      + (fixed ? `<p class="sub-desc">${escapeHtml(back.newest)} is out since: everyone gets it. This can be switched off.</p>` : "")
      + `<div class="row-btns own-btns">${armed("off", "Switch off", `Click again: ${escapeHtml(back.newest)} is offered again`)}</div>`;
    return;
  }
  const kept = ["select", "input"].map((x) => (box.querySelector(x) || { value: "" }).value);
  const could = (Array.isArray(d.releases) ? d.releases : []).filter((r) => r.has_app && !r.prerelease && /^v\d/.test(r.tag) && r.tag !== back.newest);
  if (!could.length) {
    box.innerHTML = `${says}<p class="sub-desc">There's no older version to go back to.</p>`;
    return;
  }
  box.innerHTML = `${says}<div class="own-back"><label>From ${escapeHtml(back.newest)} back to <select class="inp">${could.map((r) => `<option>${escapeHtml(r.tag)}</option>`).join("")}</select></label>`
    + `<input class="inp" maxlength="200" placeholder="What's wrong, for players. Like: It doesn't unmute after a level." aria-label="What's wrong, for players"></div>`
    + `<div class="row-btns own-btns">${armed("on", "Let players go back", `Click again: ${escapeHtml(back.newest)} is held back`)}</div>`;
  if (could.some((r) => r.tag === kept[0])) box.querySelector("select").value = kept[0];
  box.querySelector("input").value = kept[1];
}

function ownerArm(what) {   // the first click arms it, for 4 seconds
  ownerArmed = what;
  clearTimeout(ownerArmTimer);
  ownerArmTimer = setTimeout(() => { ownerArmed = ""; renderOwner(); }, 4000);
  renderOwner();
}

function ownerBind() {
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
    const back = e.target.closest("[data-own-back]");
    if (back) {
      const what = back.dataset.ownBack;
      if (ownerArmed !== `back-${what}`) {
        ownerArm(`back-${what}`);
        return;
      }
      ownerArmed = "";
      const [to, why] = ["select", "input"].map((x) => ($("own-back").querySelector(x) || { value: "" }).value);
      back.disabled = true;
      const got = await (what === "on" ? api().owner_go_back(to, back.dataset.from, why) : api().owner_go_back_off());
      ownerBackSays = got.ok ? got.note || "" : `Not changed: ${got.error}`;
      await ownerLoad(true);
      return;
    }
    const inst = e.target.closest("[data-own-install]");
    if (inst) {
      const tag = inst.dataset.ownInstall;
      if (ownerArmed !== tag) {   // first click arms it (installing restarts GD Quiet)
        ownerArm(tag);
        return;
      }
      ownerArmed = "";
      inst.disabled = true;
      inst.textContent = "Restarting…";
      await mutate((a) => a.owner_install(tag));
    }
  });
}
