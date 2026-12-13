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
