// GD Quiet's Best-runs reel add-on (lab_reel.py): your clips joined into one video.

function reelRender(reel) {
  if (!reel) return;
  const rl = $("lab-reel-list");
  const sig = JSON.stringify(reel.levels);
  if (rl.dataset.sig !== sig) {
    rl.dataset.sig = sig;
    rl.replaceChildren(...(reel.levels || []).map((x) => addonRow(x.level, x.clips === 1 ? "1 clip" : `${x.clips} clips`, "Make a reel", { reel: x.level })));
  }
  $("lab-reel-week").disabled = !reel.week || Boolean(reel.busy);
  addonText("lab-reel-msg", reel.busy || reel.message || ((reel.levels || []).length ? "" : "No clips yet: turn on auto-clips on the OBS tab."));
}

function reelBind() {
  const view = $("view-reel");
  if (!view) return;
  view.addEventListener("click", async (e) => {
    const btn = e.target.closest("[data-reel]");
    if (btn) reelRender(await addonCall("reel", "reel_make", btn.dataset.reel));
  });
  $("lab-reel-week").addEventListener("click", async () => reelRender(await addonCall("reel", "reel_make", "__week__")));
}

GDQ_ADDONS.reel = {
  bind: reelBind,
  page(page) {
    if (page === "reel") addonLoop("reel", async () => reelRender(await addonCall("reel", "state")), 1500);
  },
};
