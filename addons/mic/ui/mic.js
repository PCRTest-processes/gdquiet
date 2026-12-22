// GD Quiet's Microphone add-on (lab_mic.py): your microphone muted with your apps.

function micBind() {
  if (!$("view-mic")) return;
  $("lab-mic-test").addEventListener("click", async () => addonText("lab-mic-msg", (await addonCall("mic", "mic_test")).message));
}

GDQ_ADDONS.mic = {
  bind: micBind,
  page(page) {
    if (page === "mic") addonLoop("mic", async () => addonText("lab-mic-msg", (await addonCall("mic", "state")).message), 3000);
  },
};
