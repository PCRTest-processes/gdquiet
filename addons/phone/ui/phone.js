// GD Quiet's Phone alerts add-on (ph_alerts.py): new bests on your phone, through ntfy.

function phRender(d) {
  if (!d) return;
  addonText("ph-topic", d.topic || "");
  addonText("ph-msg", d.last || "");
}

GDQ_ADDONS.phone = {
  bind() {
    if (!$("view-phone")) return;
    $("ph-test").addEventListener("click", async () => phRender(await addonCall("phone", "phone_test")));
    $("ph-new").addEventListener("click", async () => phRender(await addonCall("phone", "phone_new_topic")));
    $("ph-copy").addEventListener("click", async () => {
      const t = $("ph-topic").textContent;
      if (t) await mutate((a) => a.copy_text(t));
    });
  },
  page(page) {
    if (page === "phone") addonLoop("phone", async () => phRender(await addonCall("phone", "state")), 4000);
  },
};
