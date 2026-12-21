// GD Quiet page script: Settings > Beta updates (a sub-tab while beta updates are on). The
// stable version running, the beta add-on on it (addons.py: one add-on works on every
// stable version), what it downloaded, and the add-on's versions.

let betasTimer = null;
let betasData = null;
let btBackArmed = null;   // "Go back to stable" asks for a second click

function betasShown(state) {
  const s = state || latestState || {};
  return !!((s.cfg || {}).beta_updates || s.is_beta_build);
}

function renderBetasNav(state) {
  const nav = $("nav-betas");
  const show = betasShown(state);
  nav.hidden = !show;
  if (!show && $("view-betas").classList.contains("on")) showPage("settings");
}

function btSize(bytes) {
  const n = Number(bytes) || 0;
  if (n >= 1024 * 1024) return `${(n / 1024 / 1024).toFixed(1)} MB`;
  if (n >= 1024) return `${Math.max(1, Math.round(n / 1024))} KB`;
  return `${n} B`;
}

function btText(id, text) {
  const el = $(id);
  if (el.textContent !== text) el.textContent = text;
}

// The pack's files in three groups: GD Quiet's own code, the page, and Windows libraries.
const BT_GROUPS = [
  ["app/", "GD Quiet's code"],
  ["ui/", "The page"],
  ["site/", "Libraries the beta needs"],
];

function btFiles(files) {
  return BT_GROUPS.map(([prefix, title]) => {
    const list = files.filter((f) => f.path.startsWith(prefix));
    if (!list.length) return "";
    const bytes = list.reduce((sum, f) => sum + (Number(f.size) || 0), 0);
    const rows = list.map((f) => `<div class="bt-file"><b data-no-i18n>${escapeHtml(f.path.slice(prefix.length))}</b><span data-no-i18n>${btSize(f.size)}</span></div>`).join("");
    const count = list.length === 1 ? `1 file, ${btSize(bytes)}` : `${list.length} files, ${btSize(bytes)}`;
    return `<details class="bt-files-group"><summary><span class="bt-g-name">${escapeHtml(title)}</span> <span class="bt-g-n">${count}</span></summary>${rows}</details>`;
  }).join("");
}

function btRelease(r) {
  const tags = [];
  if (r.running) tags.push('<span class="bt-tag on">Running</span>');
  else if (r.ready) tags.push('<span class="bt-tag on">Downloaded</span>');
  else if (r.newer) tags.push('<span class="bt-tag">New</span>');
  const size = r.pack_size ? `Beta add-on ${btSize(r.pack_size)}, for every stable version` : "";
  const notes = (r.notes || []).map((n) => `<li>${escapeHtml(n)}</li>`).join("");
  return `<div class="bt-rel"><div class="bt-rel-head"><b data-no-i18n>${escapeHtml(r.version)}</b><span class="bt-date" data-no-i18n>${escapeHtml(r.date)}</span>${tags.join("")}</div>`
    + (size ? `<div class="bt-rel-size">${escapeHtml(size)}</div>` : "")
    + (notes ? `<ul class="bt-list">${notes}</ul>` : "") + "</div>";
}

function renderBetas(d) {
  if (!d) return;
  const pack = d.pack || {};
  btText("bt-version", d.running || "");
  const patch = d.patch || {};
  const stable = patch.active ? `Stable ${patch.version} (update pack on ${patch.base})` : "The stable app";
  let made;
  if (d.mode === "pack") made = `${stable} + beta add-on ${pack.version}`;
  else if (d.mode === "full") made = "The whole beta app";
  else made = stable;
  btText("bt-made", made);
  $("bt-size-row").hidden = d.mode !== "pack";
  if (d.mode === "pack") btText("bt-size", btSize(pack.bytes));
  let note = "";
  if (!d.on) note = "Beta updates are off, so GD Quiet runs as the stable version.";
  else if (pack.present && !pack.active && pack.reason) note = pack.reason;
  else if (d.mode === "full") note = "This is a whole beta app from before beta add-ons. The next update installs the stable version, and the beta add-on goes on top.";
  else if (d.mode === "stable") note = "The beta add-on isn't downloaded yet. GD Quiet gets it with the next update check, and it works on every stable version.";
  btText("bt-note", note);
  const ready = d.ready && d.ready.version && d.ready.version !== pack.version ? d.ready : null;
  $("bt-ready").hidden = !ready;
  if (ready) btText("bt-ready-txt", `Beta add-on ${ready.version} is downloaded. It's used the next time GD Quiet opens.`);
  $("bt-back-row").hidden = d.mode === "stable";
  $("bt-error").hidden = !d.error;
  btText("bt-error", d.error || "");

  const features = pack.active ? pack.features || [] : [];
  $("bt-features-group").hidden = !features.length;
  const fsig = features.join("\n");
  const fl = $("bt-features");
  if (fl.dataset.sig !== fsig) {
    fl.dataset.sig = fsig;
    fl.innerHTML = features.map((f) => `<li>${escapeHtml(f)}</li>`).join("");
  }

  const files = pack.active ? pack.files || [] : [];
  $("bt-files-group").hidden = !files.length;
  const sig = files.map((f) => f.path + ":" + f.size).join("|");
  const box = $("bt-files");
  if (box.dataset.sig !== sig) {
    box.dataset.sig = sig;
    box.innerHTML = btFiles(files);
  }

  const rel = $("bt-releases");
  const rsig = JSON.stringify([d.loading, d.releases]);
  if (rel.dataset.sig !== rsig) {
    rel.dataset.sig = rsig;
    rel.innerHTML = d.loading ? '<p class="bt-note">Loading beta updates...</p>'
      : (d.releases || []).length ? d.releases.map(btRelease).join("")
      : '<p class="bt-note">No beta updates to show right now.</p>';
  }
  btText("bt-check", d.busy || (latestState && latestState.update_btn_text) || "Check for updates");
}

async function betasLoad() {
  const a = api();
  if (!a || !a.get_beta_updates) return;
  try {
    betasData = await a.get_beta_updates();
    renderBetas(betasData);
  } catch (_) {}
}

function betasLoop() {
  clearTimeout(betasTimer);
  if (navCurrent() !== "betas") return;
  betasLoad();
  const quick = betasData && (betasData.loading || betasData.busy);
  betasTimer = setTimeout(betasLoop, quick ? 1500 : pageHidden() ? 60000 : 15000);
}

function betasBind() {
  $("bt-check").addEventListener("click", async () => {
    await mutate((a) => a.check_or_install_update());
    setTimeout(betasLoad, 1200);
  });
  $("bt-back").addEventListener("click", async () => {
    const btn = $("bt-back");
    if (!btBackArmed) {
      btn.textContent = "Click again to go back to stable";
      btn.classList.add("danger");
      btBackArmed = setTimeout(() => {
        btBackArmed = null;
        btn.textContent = "Go back to stable";
        btn.classList.remove("danger");
      }, 4000);
      return;
    }
    clearTimeout(btBackArmed);
    btBackArmed = null;
    btn.disabled = true;
    await mutate((a) => a.beta_back_to_stable());
  });
  $("bt-restart").addEventListener("click", async () => {
    $("bt-restart").disabled = true;
    await mutate((a) => a.restart_for_beta_pack());
  });
}
