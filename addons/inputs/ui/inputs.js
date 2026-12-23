// GD Quiet's Input display add-on (inp_display.py): your jumps, in an OBS overlay.

function inpRender(d) {
  if (!d) return;
  $("inp-link").hidden = !d.running;
  addonText("inp-url", d.url || "");
  addonText("inp-msg", d.error || (d.running ? `${d.presses} presses · ${d.cps} per second` : ""));
}

GDQ_ADDONS.inputs = {
  bind() {
    if (!$("view-inputs")) return;
    $("inp-copy").addEventListener("click", async () => {
      const url = $("inp-url").textContent;
      if (url) await mutate((a) => a.copy_text(url));
    });
    $("inp-reset").addEventListener("click", async () => inpRender(await addonCall("inputs", "inputs_reset")));
  },
  page(page) {
    if (page === "inputs") addonLoop("inputs", async () => inpRender(await addonCall("inputs", "state")), 700);
  },
};
