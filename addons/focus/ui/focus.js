// GD Quiet's Focus sound add-on (lab_focus.py): a soft sound while your music is muted.

function focusSettings(state) {
  const cfg = (state && state.cfg) || {};
  const sound = $("lab-focus-sound");
  if (sound && document.activeElement !== sound && cfg.lab_focus_sound) sound.value = cfg.lab_focus_sound;
}

function focusBind() {
  if (!$("view-focus")) return;
  $("lab-focus-sound").addEventListener("change", async () => {
    await mutate((a) => a.set_setting("lab_focus_sound", $("lab-focus-sound").value));
    flashSaved();
  });
  $("lab-focus-test").addEventListener("click", () => addonCall("focus", "focus_test"));
}

GDQ_ADDONS.focus = { bind: focusBind, render: focusSettings };
