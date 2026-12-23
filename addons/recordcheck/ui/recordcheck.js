// GD Quiet's Record check add-on (rc_check.py): a record's video, checked before you send it.

function rcRender(d) {
  if (!d) return;
  addonText("rc-msg", d.error || d.busy || "");
  const box = $("rc-results");
  const sig = JSON.stringify(d.results);
  if (box.dataset.sig === sig) return;
  box.dataset.sig = sig;
  box.replaceChildren();
  (d.results || []).forEach((r) => {
    const head = addonRow(r.name, r.ok ? "Looks fine" : "Something to fix", "", {});
    head.classList.add(r.ok ? "rc-ok" : "rc-bad");
    box.append(head);
    (r.checks || []).forEach((c) => {
      const row = document.createElement("div");
      row.className = "ad-row rc-check " + (c.ok === true ? "rc-ok" : c.ok === false ? "rc-bad" : "rc-look");
      const mark = document.createElement("b");
      mark.textContent = c.ok === true ? "✓" : c.ok === false ? "✕" : "•";
      mark.dataset.noI18n = "";
      const text = document.createElement("span");
      text.className = "sub-desc";
      text.textContent = c.text;
      row.append(mark, text);
      box.append(row);
    });
  });
  addonText("rc-empty", (d.results || []).length ? "" : "Nothing checked yet.");
}

GDQ_ADDONS.recordcheck = {
  bind() {
    if (!$("view-recordcheck")) return;
    $("rc-pick").addEventListener("click", async () => {
      addonText("rc-msg", "Pick a video...");
      rcRender(await addonCall("recordcheck", "pick_file"));
    });
  },
  page(page) {
    if (page === "recordcheck") addonLoop("recordcheck", async () => rcRender(await addonCall("recordcheck", "state")), 2000);
  },
};
