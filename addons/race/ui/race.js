// GD Quiet's Friend race add-on (rce_race.py): you and your friends on the same level.

function rceLeft(s) {
  if (s <= 0) return "over";
  if (s >= 86400) return `${Math.floor(s / 86400)} d ${Math.floor((s % 86400) / 3600)} h left`;
  return s >= 3600 ? `${Math.floor(s / 3600)} h ${Math.floor((s % 3600) / 60)} min left` : `${Math.max(1, Math.floor(s / 60))} min left`;
}

function rceRace(r) {
  const box = document.createElement("div");
  box.className = "rce-race";
  const head = addonRow(r.level, `${r.code} · ${rceLeft(r.left)}`, "Leave", { rceLeave: r.code });
  head.classList.add("rce-head");
  const copy = document.createElement("button");
  copy.type = "button";
  copy.className = "btn ghost sm";
  copy.textContent = "Copy code";
  copy.dataset.rceCopy = r.code;
  head.insertBefore(copy, head.lastElementChild);
  box.append(head);
  r.members.forEach((m, i) => {
    const row = addonRow(`${i + 1}. ${m.name}`, `${m.finished ? "Beaten!" : `${m.best}%`} · ${m.attempts} attempts`);
    row.classList.toggle("rce-you", m.you);
    box.append(row);
  });
  if (!r.saved && r.left > 0) {
    const p = document.createElement("p");
    p.className = "sub-desc";
    p.textContent = "Open this level in Geometry Dash once, so GD Quiet knows it.";
    box.append(p);
  }
  return box;
}

function rceRender(d) {
  if (!d) return;
  $("rce-signin").hidden = d.signed_in;
  const sel = $("rce-level"), levels = JSON.stringify(d.levels);
  if (sel.dataset.sig !== levels) {
    const was = sel.value || d.current;
    sel.dataset.sig = levels;
    sel.replaceChildren(...(d.levels || []).map((lv) => { const o = document.createElement("option"); o.value = lv.key; o.textContent = lv.name; o.dataset.noI18n = ""; return o; }));
    if ((d.levels || []).some((lv) => lv.key === was)) sel.value = was;
  }
  const sig = JSON.stringify((d.races || []).map((r) => ({ ...r, left: rceLeft(r.left) })));
  if ($("rce-list").dataset.sig !== sig) {
    $("rce-list").dataset.sig = sig;
    $("rce-list").replaceChildren(...(d.races || []).map(rceRace));
  }
  addonText("rce-none", d.signed_in && !(d.races || []).length ? "You're not in a race. Start one, or join with a friend's code." : "");
  addonText("rce-msg", d.message);
  ["rce-start", "rce-join"].forEach((id) => { $(id).disabled = !d.signed_in; });
}

GDQ_ADDONS.race = {
  bind() {
    const view = $("view-race");
    if (!view) return;
    const loop = () => addonLoop("race", async () => rceRender(await addonCall("race", "state")), 2000);
    const call = async (...args) => { rceRender(await addonCall("race", ...args)); loop(); };
    $("rce-start").addEventListener("click", () => call("race_start", $("rce-level").value, Number($("rce-hours").value)));
    $("rce-join").addEventListener("click", () => { call("race_join", $("rce-code").value); $("rce-code").value = ""; });
    $("rce-code").addEventListener("keydown", (e) => { if (e.key === "Enter") $("rce-join").click(); });
    view.addEventListener("click", (e) => {
      const leave = e.target.closest("[data-rce-leave]"), copy = e.target.closest("[data-rce-copy]");
      if (leave) call("race_leave", leave.dataset.rceLeave);
      if (copy) call("race_copy", copy.dataset.rceCopy);
    });
  },
  page(page) {
    if (page === "race") addonLoop("race", async () => rceRender(await addonCall("race", "state")), 2000);
  },
};
