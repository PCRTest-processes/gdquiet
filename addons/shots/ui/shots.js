// GD Quiet's Best screenshots add-on (sht_capture.py): a picture of each new best.

function shtRender(d) {
  if (!d) return;
  addonText("sht-folder", d.folder || "");
  $("sht-list").replaceChildren(...(d.saved || []).map((n) => addonRow(n, "", "", {})));
  addonText("sht-msg", d.message || ((d.saved || []).length ? "" : "No pictures yet this time GD Quiet is open."));
}

GDQ_ADDONS.shots = {
  bind() {
    if ($("sht-open")) $("sht-open").addEventListener("click", async () => shtRender(await addonCall("shots", "shots_open")));
  },
  page(page) {
    if (page === "shots") addonLoop("shots", async () => shtRender(await addonCall("shots", "state")), 3000);
  },
};
