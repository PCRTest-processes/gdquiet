// GD Quiet's Level notes add-on (nts_levels.py): your notes for each level.

let ntsData = null;
let ntsGone = "";   // a level that isn't in your levels any more, picked to edit its note

function ntsPick(key) {   // pick a level, also one that's gone (its note is still here)
  const sel = $("nts-level");
  sel.value = key;
  if (sel.value === key) return;
  ntsGone = key;
  const o = document.createElement("option");
  o.value = key;
  o.textContent = key;
  o.dataset.noI18n = "";
  sel.append(o);
  sel.value = key;
}

function ntsRender(d, keepText) {
  if (!d) return;
  ntsData = d;
  const sel = $("nts-level");
  const sig = JSON.stringify(d.levels);
  if (sel.dataset.sig !== sig) {
    const was = sel.value || d.current;
    sel.dataset.sig = sig;
    sel.replaceChildren(...(d.levels || []).map((lv) => { const o = document.createElement("option"); o.value = lv.key; o.textContent = lv.name; o.dataset.noI18n = ""; return o; }));
    if ((d.levels || []).some((lv) => lv.key === was)) sel.value = was;
    else if (ntsGone === was && (d.notes || {})[was]) ntsPick(was);
    keepText = false;
  }
  if (!keepText && document.activeElement !== $("nts-text")) $("nts-text").value = (d.notes || {})[sel.value] || "";
  const names = Object.fromEntries((d.levels || []).map((lv) => [lv.key, lv.name]));
  const rows = Object.entries(d.notes || {}).map(([k, t]) => addonRow(names[k] || k, t.split("\n")[0], "Edit", { ntsEdit: k }));
  $("nts-list").replaceChildren(...rows);
  addonText("nts-empty", rows.length ? "" : "No notes yet.");
}

GDQ_ADDONS.notes = {
  bind() {
    const view = $("view-notes");
    if (!view) return;
    $("nts-level").addEventListener("change", () => { $("nts-text").value = ((ntsData && ntsData.notes) || {})[$("nts-level").value] || ""; });
    $("nts-save").addEventListener("click", async () => {
      ntsRender(await addonCall("notes", "notes_save", $("nts-level").value, $("nts-text").value), true);
      addonText("nts-msg", "Saved.");
      if (latestState) renderLevels(latestState.levels || []);
    });
    view.addEventListener("click", (e) => {
      const b = e.target.closest("[data-nts-edit]");
      if (!b) return;
      ntsPick(b.dataset.ntsEdit);
      $("nts-text").value = ((ntsData && ntsData.notes) || {})[b.dataset.ntsEdit] || "";
      $("nts-text").focus();
    });
    addonCall("notes", "state").then((d) => { ntsData = d; }).catch(() => {});
  },
  page(page) {
    if (page === "notes") addonLoop("notes", async () => ntsRender(await addonCall("notes", "state"), true), 5000);
  },
  levelBits(l) {
    const note = ntsData && ntsData.notes && ntsData.notes[l.key];
    return note ? [`<span class="lvl-extra" title="${escapeHtml(note)}">Notes</span>`] : [];
  },
  levelSig() {
    return ntsData ? Object.keys(ntsData.notes || {}).join(",") : "";
  },
};
