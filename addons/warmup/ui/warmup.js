// GD Quiet's Warm-up add-on (wrm_routine.py): parts to get through before real attempts.

let wrmPicked = "";   // the level picked here ("": the one being played)

function wrmOptions(sel, levels, value) {
  const sig = JSON.stringify(levels);
  if (sel.dataset.sig !== sig) {
    sel.dataset.sig = sig;
    sel.replaceChildren(...levels.map((lv) => { const o = document.createElement("option"); o.value = lv.key; o.textContent = lv.name; o.dataset.noI18n = ""; return o; }));
  }
  if (document.activeElement !== sel) sel.value = value;
}

function wrmRender(d) {
  if (!d) return;
  wrmOptions($("wrm-level"), d.levels || [], d.level);
  const steps = d.steps || [];
  const sig = JSON.stringify([d.level, steps]);   // (drawn again only when it changed: a click on Remove isn't lost)
  if ($("wrm-list").dataset.sig !== sig) {
    $("wrm-list").dataset.sig = sig;
    $("wrm-list").replaceChildren(...steps.map((s, i) => addonRow(`${s.done ? "✓ " : ""}${s.from}-${s.to}%`, `${s.passed} / ${s.times}`, "Remove", { wrmRemove: i })));
  }
  const all = steps.length > 0 && steps.every((s) => s.done);
  addonText("wrm-msg", d.message || (all ? "Warm-up done: you're ready for real attempts!" : steps.length ? "" : "No warm-up for this level yet. Add a part below."));
}

GDQ_ADDONS.warmup = {
  bind() {
    const view = $("view-warmup");
    if (!view) return;
    const level = () => $("wrm-level").value;
    const call = async (...args) => wrmRender(await addonCall("warmup", ...args));
    $("wrm-level").addEventListener("change", () => { wrmPicked = level(); $("wrm-level").blur(); call("state", wrmPicked); });
    $("wrm-add").addEventListener("click", async () => {
      const [a, b, n] = ["wrm-from", "wrm-to", "wrm-times"].map((id) => $(id).value.trim().replace(",", "."));
      const d = await addonCall("warmup", "warmup_add", level(), a, b, n || "3");
      if (d && !d.message) ["wrm-from", "wrm-to", "wrm-times"].forEach((id) => { $(id).value = ""; });
      wrmRender(d);
    });
    $("wrm-suggest").addEventListener("click", () => call("warmup_suggest", level()));
    $("wrm-reset").addEventListener("click", () => call("warmup_reset", level()));
    view.addEventListener("click", (e) => {
      const b = e.target.closest("[data-wrm-remove]");
      if (b) call("warmup_remove", level(), Number(b.dataset.wrmRemove));
    });
  },
  page(page) {
    if (page !== "warmup") { wrmPicked = ""; return; }
    addonLoop("warmup", async () => wrmRender(await addonCall("warmup", "state", wrmPicked)), 2000);
  },
};
