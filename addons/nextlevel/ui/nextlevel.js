// GD Quiet's What to play next add-on (nxt_pick.py): picks from your own levels.

function nxtRender(d) {
  if (!d) return;
  const none = { close: "No unbeaten level at 50% or more yet.", step: "Nothing harder than what you've beaten on your Levels tab.", ago: "You've played all your unbeaten levels lately." };
  Object.keys(none).forEach((id) => {
    const rows = (d.picks || {})[id] || [];
    const list = $(`nxt-${id}`), sig = JSON.stringify(rows);
    if (list.dataset.sig !== sig) {
      list.dataset.sig = sig;
      list.replaceChildren(...rows.map((lv) => {
        const row = addonRow(lv.name, [lv.difficulty, lv.why].filter(Boolean).join(" · "), "Not this one", { nxtHide: lv.key });
        if (lv.level_id) {
          const b = document.createElement("button");
          b.type = "button";
          b.className = "btn ghost sm";
          b.textContent = "Copy ID";
          b.dataset.nxtCopy = lv.key;
          row.insertBefore(b, row.lastElementChild);
        }
        return row;
      }));
    }
    addonText(`nxt-${id}-none`, rows.length ? "" : none[id]);
  });
  $("nxt-show").hidden = !d.hidden;
  addonText("nxt-msg", d.message || (d.hidden ? `${d.hidden} hidden for 30 days.` : ""));
}

GDQ_ADDONS.nextlevel = {
  bind() {
    const view = $("view-nextlevel");
    if (!view) return;
    const call = async (...args) => nxtRender(await addonCall("nextlevel", ...args));
    $("nxt-random").addEventListener("click", () => call("next_random"));
    $("nxt-show").addEventListener("click", () => call("next_show_all"));
    view.addEventListener("click", (e) => {
      const hide = e.target.closest("[data-nxt-hide]"), copy = e.target.closest("[data-nxt-copy]");
      if (hide) call("next_hide", hide.dataset.nxtHide);
      if (copy) call("next_copy", copy.dataset.nxtCopy);
    });
  },
  page(page) {
    if (page === "nextlevel") addonLoop("nextlevel", async () => nxtRender(await addonCall("nextlevel", "state")), 5000);
  },
};
