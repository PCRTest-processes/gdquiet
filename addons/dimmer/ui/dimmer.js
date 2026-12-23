// GD Quiet's Dim other screens add-on (dim_screens.py).

function dimRender(d) {
  if (!d) return;
  addonText("dim-msg", d.message || (d.monitors ? `${d.monitors} monitor${d.monitors === 1 ? "" : "s"} found.` : ""));
}

GDQ_ADDONS.dimmer = {
  bind() {
    if (!$("view-dimmer")) return;
    $("dim-when").addEventListener("change", async () => {
      await mutate((a) => a.set_setting("dim_when", $("dim-when").value));
      flashSaved();
    });
    $("dim-test").addEventListener("click", async () => dimRender(await addonCall("dimmer", "dim_test")));
  },
  render(state) {
    const sel = $("dim-when");
    const v = state && state.cfg && state.cfg.dim_when;
    if (sel && v && document.activeElement !== sel) sel.value = v;
  },
  page(page) {
    if (page === "dimmer") addonLoop("dimmer", async () => dimRender(await addonCall("dimmer", "state")), 3000);
  },
};
