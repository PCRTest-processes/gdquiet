// GD Quiet's Performance mode add-on (prf_power.py): the power plan while Geometry Dash is open.

function prfRender(d) {
  if (!d) return;
  const sel = $("prf-plan");
  const sig = JSON.stringify(d.plans);
  if (sel.dataset.sig !== sig) {
    sel.dataset.sig = sig;
    sel.replaceChildren(...(d.plans || []).map((p) => { const o = document.createElement("option"); o.value = p.id; o.textContent = p.name; o.dataset.noI18n = ""; return o; }));
  }
  if (document.activeElement !== sel) sel.value = d.chosen;   // (nothing picked: that plan isn't on this PC)
  addonText("prf-now", d.active ? `Power plan right now: ${d.active}` : "");
  addonText("prf-msg", d.message || (d.left_alone ? "You changed the plan yourself: it's left alone until Geometry Dash closes."
    : (d.plans || []).some((p) => p.id === d.chosen) ? "" : "That power plan isn't on this PC. Pick another one."));
}

GDQ_ADDONS.performance = {
  bind() {
    if (!$("prf-plan")) return;
    $("prf-plan").addEventListener("change", async () => {
      await mutate((a) => a.set_setting("prf_plan", $("prf-plan").value));
      $("prf-plan").blur();
      flashSaved();
    });
  },
  page(page) {
    if (page === "performance") addonLoop("performance", async () => prfRender(await addonCall("performance", "state")), 3000);
  },
};
