// GD Quiet's Controller rumble add-on (rmb_xinput.py).

function rmbRender(d) {
  if (!d) return;
  addonText("rmb-msg", !d.available ? "Windows' controller support (XInput) isn't on this PC."
    : d.controllers ? `${d.controllers} controller${d.controllers === 1 ? "" : "s"} connected.` : "No controller connected.");
}

GDQ_ADDONS.rumble = {
  bind() {
    if ($("rmb-test")) $("rmb-test").addEventListener("click", async () => rmbRender(await addonCall("rumble", "rumble_test")));
  },
  page(page) {
    if (page === "rumble") addonLoop("rumble", async () => rmbRender(await addonCall("rumble", "state")), 3000);
  },
};
