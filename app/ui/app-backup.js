// GD Quiet page script: Settings > Back up and move (export everything to one file, import it).

let bkBusy = false;

function bkMsg(text, kind) {
  const el = $("bk-msg");
  el.textContent = text || "";
  el.className = "bk-msg" + (kind ? " " + kind : "");
}

function bkNum(n) {
  return Number(n || 0).toLocaleString();
}

// What a backup holds, as list rows (whole sentences, so they can be translated).
function bkCountRows(counts, hasHeart) {
  const c = counts || {};
  const rows = [
    c.levels === 1 ? "1 level" : `${bkNum(c.levels)} levels`,
    c.runs === 1 ? "1 run" : `${bkNum(c.runs)} runs`,
  ];
  if (c.rules) rows.push(c.rules === 1 ? "1 rule" : `${bkNum(c.rules)} rules`);
  if (c.goals) rows.push(c.goals === 1 ? "1 goal" : `${bkNum(c.goals)} goals`);
  if (hasHeart) {
    const n = c.heart_attempts;
    rows.push(n === null || n === undefined ? "Heart-rate history"
      : n === 1 ? "Heart rate for 1 attempt" : `Heart rate for ${bkNum(n)} attempts`);
  }
  return rows;
}

function renderBackup(bk) {
  if (!bk) return;
  $("bk-pending").hidden = !bk.pending;
  $("bk-export").disabled = bkBusy || Boolean(bk.busy);
  $("bk-import").disabled = bkBusy;
  renderCloudBackup(bk.cloud || {});
}

// Online backup (settings_cloud.py): only with the Discord sign-in.
let cbRestoreArmed = null;
let cbAsked = false;
function cbWhen(iso) {
  const t = Date.parse(iso || "");
  if (!t) return "";
  return new Date(t).toLocaleString(i18nLocale(), { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
}

function renderCloudBackup(cb) {
  const acct = (latestState && latestState.account) || {};
  const signedIn = acct.status === "signed_in" && acct.user;
  $("cb-out").hidden = Boolean(signedIn);
  $("cb-in").hidden = !signedIn;
  if (!signedIn) {
    cbAsked = false;
    return;
  }
  if (!cbAsked && !cb.online_checked && api() && api().cloud_check) {
    cbAsked = true;
    api().cloud_check();
  }
  const status = cb.status === "choose" ? "Waiting: restore your online settings, or Back up now to replace them with this PC's"
    : cb.status === "off" ? "Not backing up (switched off)"
    : cb.status === "saving" ? "Backing up..."
    : cb.status === "error" ? `Couldn't back up: ${cb.message || "try again later"}`
    : cb.saved_at ? `Backed up ${timeAgo(cb.saved_at)}`
    : cb.status === "saved" ? "Up to date" : "Waiting to back up";
  const st = $("cb-status");
  if (st.textContent !== status) st.textContent = status;
  st.className = cb.status === "error" ? "bad" : "";
  const on = cb.online;
  const online = on ? `${cbWhen(on.saved_at)}${on.app_version ? ` · GD Quiet ${on.app_version}` : ""}`
    : cb.online_checked ? "None yet" : "Checking...";
  if ($("cb-online").textContent !== online) $("cb-online").textContent = online;
  $("cb-restore").disabled = !on || Boolean(cb.pending);
  $("cb-pending").hidden = !cb.pending;
}

function bkShowConfirm(info) {
  const when = info.created
    ? new Date(info.created * 1000).toLocaleDateString(i18nLocale(), { year: "numeric", month: "short", day: "numeric" }) : "";
  const head = $("bk-confirm-head");
  head.textContent = "";
  const name = document.createElement("b");
  name.textContent = info.name;
  name.setAttribute("data-no-i18n", "");
  const said = document.createElement("span");
  said.textContent = when && info.app_version ? `Made ${when} with GD Quiet v${info.app_version}. It has:`
    : when ? `Made ${when}. It has:` : "It has:";
  head.append(name, " ", said);
  const list = $("bk-confirm-list");
  list.textContent = "";
  bkCountRows(info.counts, info.has_heart).forEach((t) => {
    const li = document.createElement("li");
    li.textContent = t;
    list.appendChild(li);
  });
  $("bk-confirm").hidden = false;
}

function backupBind() {
  $("cb-now").addEventListener("click", async () => {
    if (!api()) return;
    await api().cloud_backup_now();
    bkMsg("Backing up your settings...");
  });
  $("cb-restore").addEventListener("click", async () => {
    const btn = $("cb-restore");
    if (!cbRestoreArmed) {
      btn.textContent = "Click again to restore and restart";
      btn.classList.add("danger");
      $("cb-restore-note").hidden = false;
      cbRestoreArmed = setTimeout(() => {
        cbRestoreArmed = null;
        btn.textContent = "Restore on this PC";
        btn.classList.remove("danger");
        $("cb-restore-note").hidden = true;
      }, 6000);
      return;
    }
    clearTimeout(cbRestoreArmed);
    cbRestoreArmed = null;
    btn.disabled = true;
    try {
      const res = await api().cloud_restore();
      if (res && !res.ok) bkMsg(res.error || "Couldn't restore.", "bad");
      else if (res && res.restarting) bkMsg("Restarting to restore your settings...");
    } catch (_) {}
  });
  $("cb-undo").addEventListener("click", async () => {
    if (!api()) return;
    await api().cloud_restore_cancel();
  });
  $("bk-export").addEventListener("click", async () => {
    if (bkBusy || !api()) return;
    bkBusy = true;
    $("bk-export").disabled = true;
    bkMsg("Saving the backup...");
    try {
      const res = await api().export_backup();
      if (res && res.ok) bkMsg(`Saved ${res.name}.`, "ok");
      else if (res && res.cancelled) bkMsg("");
      else bkMsg((res && res.error) || "Couldn't save the backup.", "error");
    } catch (_) {
      bkMsg("Couldn't save the backup.", "error");
    } finally {
      bkBusy = false;
      $("bk-export").disabled = false;
    }
  });
  $("bk-import").addEventListener("click", async () => {
    if (bkBusy || !api()) return;
    $("bk-confirm").hidden = true;
    try {
      const res = await api().pick_backup_to_import();
      if (res && res.ok) {
        bkMsg("");
        bkShowConfirm(res);
      } else if (res && !res.cancelled) {
        bkMsg(res.error || "That backup can't be used.", "error");
      }
    } catch (_) {
      bkMsg("That backup can't be used.", "error");
    }
  });
  $("bk-cancel-btn").addEventListener("click", () => { $("bk-confirm").hidden = true; });
  $("bk-confirm-btn").addEventListener("click", async () => {
    if (bkBusy || !api()) return;
    bkBusy = true;
    $("bk-confirm-btn").disabled = true;
    try {
      const res = await api().confirm_backup_import();
      $("bk-confirm").hidden = true;
      if (res && res.ok && res.restarting) bkMsg("Restarting GD Quiet to import the backup...", "ok");
      else if (res && res.ok) bkMsg("Close GD Quiet and open it again to finish importing.", "ok");
      else bkMsg((res && res.error) || "Couldn't import the backup.", "error");
      $("bk-pending").hidden = !(res && res.ok);
    } catch (_) {
      bkMsg("Couldn't import the backup.", "error");
    } finally {
      bkBusy = false;
      $("bk-confirm-btn").disabled = false;
    }
  });
  $("bk-undo-btn").addEventListener("click", async () => {
    if (!api()) return;
    await api().cancel_backup_import();
    $("bk-pending").hidden = true;
    bkMsg("The import was cancelled. Nothing changed.");
  });
}
