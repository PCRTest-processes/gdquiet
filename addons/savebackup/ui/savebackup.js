// GD Quiet's Save backup add-on (svb_backup.py): backups of Geometry Dash's save, putting one back,
// filling in what the game forgot, and online copies for boosters.

let svbData = null;
let svbPreviewSig = "";

function svbWhen(at) {
  if (!at) return "?";
  const d = new Date(at * 1000);
  return d.toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
}

function svbSize(n) {
  return n >= 1048576 ? `${(n / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1024))} KB`;
}

const SVB_REASONS = { auto: "After playing", manual: "Backed up by hand", "before-restore": "Before a restore", "before-merge": "Before filling in", online: "Online copy", drive: "From Google Drive", damaged: "Damaged" };
const SVB_KEYS = { best: "Best %", attempts: "Attempts", practice: "Practice best %" };

function svbRender(d) {
  if (!d) return;
  svbData = d;
  addonText("svb-game", !d.save_found ? "No Geometry Dash save file on this PC yet." : d.game_running ? "Geometry Dash is open: backing up happens when it closes." : "");
  if (!document.querySelector("[data-svb-sure='1']")) $("svb-list").replaceChildren(...(d.backups || []).map((b) => {
    const row = addonRow(svbWhen(b.at), `${SVB_REASONS[b.reason] || b.reason} · ${svbSize(b.size)}`, b.reason === "damaged" ? "" : "Restore", { svbRestore: b.name });
    return row;
  }));
  if (!(d.backups || []).length) $("svb-list").replaceChildren(addonRow("No backups yet", "One is made when Geometry Dash closes, or with Back up now."));
  // Geometry Dash's own spare copy (CCGameManager2.dat).
  const spare = d.spare || {};
  $("svb-spare-note").hidden = !spare.at;
  if (!document.querySelector("[data-svb-sure='1']")) {
    $("svb-spare").replaceChildren(...(spare.at ? [addonRow(`Geometry Dash's spare copy · ${svbWhen(spare.at)}`,
      spare.ok ? `${spare.levels} levels` : "Damaged: can't be restored", spare.ok ? "Restore" : "", { svbSpare: "1" })] : []));
  }
  // Fill in: the list (kept as it is while you tick).
  const sig = JSON.stringify(d.preview || []);
  if (sig !== svbPreviewSig) {
    svbPreviewSig = sig;
    $("svb-merge").hidden = !(d.preview || []).length;
    $("svb-merge-list").replaceChildren(...(d.preview || []).map((c) => {
      const label = document.createElement("label");
      label.className = "svb-merge-row";
      const box = document.createElement("input");
      box.type = "checkbox";
      box.dataset.svbPick = `${c.id}:${c.key}`;
      const name = document.createElement("b");
      name.textContent = c.name || `Level ${c.id}`;
      name.dataset.noI18n = "";
      const what = document.createElement("span");
      what.textContent = `${SVB_KEYS[c.key] || c.key}: ${c.old.toLocaleString()} → ${c.new.toLocaleString()}`;
      label.append(box, name, what);
      return label;
    }));
  }
  const on = d.online || {};
  addonText("svb-online-why", !d.signed_in ? "Sign in with Discord (Settings) to use online copies."
    : on.allowed === false ? on.reason : on.allowed === null && on.reason ? on.reason : "");
  $("svb-online-list").replaceChildren(...(on.backups || []).map((b) => addonRow(svbWhen(b.at), `Online · ${svbSize(b.size)}`, "Download", { svbGet: b.id })));
  addonText("svb-msg", d.message);
  // Google Drive (everyone).
  const dr = d.drive || {};
  $("svb-drive-row").hidden = !dr.connected;
  $("svb-drive-off").hidden = !dr.connected;
  const btn = $("svb-drive-connect");
  btn.hidden = Boolean(dr.connected) || dr.available === false;
  btn.textContent = dr.signing_in ? "Waiting for Google... (cancel)" : "Connect Google Drive";
  addonText("svb-drive-msg", dr.message || (dr.available === false ? "Google isn't set up in this copy of GD Quiet." : dr.signing_in ? "Finish on Google's page in your browser." : ""));
  $("svb-drive-list").replaceChildren(...(dr.copies || []).map((c) => addonRow(svbWhen(c.at), `Google Drive · ${svbSize(c.size)}`, "Download", { svbDrive: c.id })));
  // A new PC with copies online: offered back.
  $("svb-offer").hidden = !d.offer;
  if (d.offer) addonText("svb-offer-when", `Newest online copy: ${svbWhen(d.offer.at)} · ${svbSize(d.offer.size)}`);
}

GDQ_ADDONS.savebackup = {
  bind() {
    if (!$("view-savebackup")) return;
    $("svb-now").addEventListener("click", async () => svbRender(await addonCall("savebackup", "backup_now")));
    $("svb-open").addEventListener("click", async () => svbRender(await addonCall("savebackup", "open_folder")));
    $("svb-preview").addEventListener("click", async () => svbRender(await addonCall("savebackup", "merge_preview")));
    $("svb-offer-yes").addEventListener("click", async () => svbRender(await addonCall("savebackup", "online_bring_back")));
    $("svb-offer-no").addEventListener("click", async () => svbRender(await addonCall("savebackup", "offer_dismiss")));
    $("svb-all").addEventListener("click", () => document.querySelectorAll("[data-svb-pick]").forEach((b) => { b.checked = true; }));
    $("svb-apply").addEventListener("click", async () => {
      const picked = [...document.querySelectorAll("[data-svb-pick]:checked")].map((b) => b.dataset.svbPick);
      svbPreviewSig = "";
      svbRender(await addonCall("savebackup", "merge_apply", picked));
    });
    $("svb-list").addEventListener("click", async (e) => {
      const btn = e.target.closest("[data-svb-restore]");
      if (!btn) return;
      // (Asked twice: the first click only asks "Sure?" for a few seconds.)
      if (btn.dataset.svbSure !== "1") {
        btn.dataset.svbSure = "1";
        btn.textContent = "Sure? Click again";
        setTimeout(() => { btn.dataset.svbSure = ""; btn.textContent = "Restore"; }, 4000);
        return;
      }
      svbRender(await addonCall("savebackup", "restore", btn.dataset.svbRestore));
    });
    $("svb-spare").addEventListener("click", async (e) => {
      const btn = e.target.closest("[data-svb-spare]");
      if (!btn) return;
      if (btn.dataset.svbSure !== "1") {
        btn.dataset.svbSure = "1";
        btn.textContent = "Sure? Click again";
        setTimeout(() => { btn.dataset.svbSure = ""; btn.textContent = "Restore"; }, 4000);
        return;
      }
      svbRender(await addonCall("savebackup", "restore_spare"));
    });
    $("svb-drive-connect").addEventListener("click", async () => {
      const signing = svbData && svbData.drive && svbData.drive.signing_in;
      svbRender(await addonCall("savebackup", signing ? "drive_cancel" : "drive_connect"));
    });
    $("svb-drive-off").addEventListener("click", async () => svbRender(await addonCall("savebackup", "drive_disconnect")));
    $("svb-drive-list").addEventListener("click", async (e) => {
      const b = e.target.closest("[data-svb-drive]");
      if (b) svbRender(await addonCall("savebackup", "drive_get", b.dataset.svbDrive));
    });
    $("svb-online-list").addEventListener("click", async (e) => {
      const btn = e.target.closest("[data-svb-get]");
      if (btn) svbRender(await addonCall("savebackup", "online_get", btn.dataset.svbGet));
    });
  },
  page(page) {
    if (page !== "savebackup") return;
    addonCall("savebackup", "online_refresh").then(svbRender).catch(() => {});
    addonCall("savebackup", "drive_refresh").then(svbRender).catch(() => {});
    addonLoop("savebackup", async () => svbRender(await addonCall("savebackup", "state")), 3000);
  },
};
