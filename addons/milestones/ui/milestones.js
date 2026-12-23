// GD Quiet's Milestones add-on (mst_badges.py): badges for what you've done.

function mstRender(d) {
  if (!d) return;
  addonText("mst-count", `${d.done} of ${d.total} earned.`);
  const grid = $("mst-grid");
  const sig = JSON.stringify(d.badges);
  if (grid.dataset.sig === sig) return;
  grid.dataset.sig = sig;
  grid.replaceChildren(...(d.badges || []).map((b) => {
    const card = document.createElement("div");
    card.className = "mst-card" + (b.done ? " done" : "");
    const name = document.createElement("b");
    name.textContent = b.name;
    const what = document.createElement("span");
    what.className = "sub-desc";
    what.textContent = b.what;
    const bar = document.createElement("div");
    bar.className = "mst-bar";
    const fill = document.createElement("i");
    fill.style.width = `${b.percent}%`;
    bar.append(fill);
    const prog = document.createElement("span");
    prog.className = "sub-desc";
    prog.dataset.noI18n = "";
    prog.textContent = b.done ? "Earned" + (b.about ? ` · ${b.about}` : "") : b.progress + (b.about ? ` · ${b.about}` : "");
    card.append(name, what, bar, prog);
    return card;
  }));
}

GDQ_ADDONS.milestones = {
  page(page) {
    if (page === "milestones") addonLoop("milestones", async () => mstRender(await addonCall("milestones", "state")), 5000);
  },
};
