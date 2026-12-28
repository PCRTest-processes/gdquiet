// GD Quiet's Daily levels add-on (dly_levels.py): today's daily and weekly levels.

function dlyLeft(s) {
  const h = Math.floor(s / 3600), d = Math.floor(h / 24);
  return d >= 1 ? `${d}d ${h % 24}h` : `${h}h ${Math.floor((s % 3600) / 60)}m`;
}

let dlyAdded = ["", 0];   // (what was just added, and until when that's said: the page asks again every few seconds)

function dlyRender(d) {
  if (!d) return;
  if (d.added) dlyAdded = [`Added ${d.added} to your Levels.`, Date.now() + 6000];
  const list = $("dly-list");
  const rows = [["daily", "Daily"], ["weekly", "Weekly"]].filter(([k]) => d.levels && d.levels[k]).map(([k, label]) => {
    const lv = d.levels[k];
    const sub = [label, lv.creator ? `by ${lv.creator}` : "", lv.difficulty, lv.stars ? `${lv.stars}★` : "", lv.left ? `next in ${dlyLeft(lv.left)}` : ""].filter(Boolean).join(" · ");
    return addonRow(lv.name, sub, "Add", { dlyAdd: k });
  });
  const sig = JSON.stringify(d.levels);
  if (list.dataset.sig !== sig) { list.dataset.sig = sig; list.replaceChildren(...rows); }
  addonText("dly-msg", Date.now() < dlyAdded[1] ? dlyAdded[0] : d.message || (d.loading ? "Looking..." : ""));
}

GDQ_ADDONS.daily = {
  bind() {
    const view = $("view-daily");
    if (!view) return;
    $("dly-refresh").addEventListener("click", async () => dlyRender(await addonCall("daily", "daily_refresh")));
    view.addEventListener("click", async (e) => {
      const b = e.target.closest("[data-dly-add]");
      if (b) dlyRender(await addonCall("daily", "daily_add", b.dataset.dlyAdd));
    });
  },
  page(page) {
    if (page === "daily") addonLoop("daily", async () => dlyRender(await addonCall("daily", "state")), 5000);
  },
};
