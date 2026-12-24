// GD Quiet's Stream text add-on (stx_files.py): your numbers as text files for OBS.

function stxRender(d) {
  if (!d) return;
  addonText("stx-folder", d.folder);
  $("stx-list").replaceChildren(...(d.files || []).map((f) => {
    const row = addonRow(f.name, f.text || "-");
    row.querySelector(".sub-desc").dataset.noI18n = "";
    return row;
  }));
  addonText("stx-msg", d.message);
}

GDQ_ADDONS.streamtext = {
  bind() {
    if (!$("view-streamtext")) return;
    $("stx-open").addEventListener("click", async () => stxRender(await addonCall("streamtext", "stream_open")));
    $("stx-line").addEventListener("change", async () => {
      await mutate((a) => a.set_setting("stx_line", $("stx-line").value));
      flashSaved();
    });
  },
  render(state) {
    const el = $("stx-line");
    if (el && state.cfg && document.activeElement !== el && el.value !== (state.cfg.stx_line || "")) el.value = state.cfg.stx_line || "";
  },
  page(page) {
    if (page === "streamtext") addonLoop("streamtext", async () => stxRender(await addonCall("streamtext", "state")), 1000);
  },
};
