// GD Quiet's Voice commands add-on (lab_voice.py).

GDQ_ADDONS.voice = {
  page(page) {
    if (page !== "voice") return;
    addonLoop("voice", async () => {
      const v = (await addonCall("voice", "state")) || {};
      addonText("lab-voice-msg", [v.message, v.heard ? `Heard: "${v.heard}"` : ""].filter(Boolean).join(" "));
    }, 1500);
  },
};
