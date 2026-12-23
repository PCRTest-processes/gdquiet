// GD Quiet's Breaks add-on (brk_remind.py): a reminder to take a break.

function brkRender(d) {
  if (!d) return;
  addonText("brk-msg", `Since your last break: ${d.minutes} min played, ${d.attempts} attempts.` + (d.due ? " A reminder comes after this attempt." : ""));
}

GDQ_ADDONS.breaks = {
  bind() {
    if (!$("view-breaks")) return;
    $("brk-test").addEventListener("click", async () => brkRender(await addonCall("breaks", "breaks_test")));
    $("brk-reset").addEventListener("click", async () => brkRender(await addonCall("breaks", "breaks_reset")));
  },
  page(page) {
    if (page === "breaks") addonLoop("breaks", async () => brkRender(await addonCall("breaks", "state")), 3000);
  },
};
