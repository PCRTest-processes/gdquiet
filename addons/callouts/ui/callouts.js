// GD Quiet's Spoken callouts add-on (lab_callouts.py).

GDQ_ADDONS.callouts = {
  bind() {
    if ($("lab-callouts-test")) $("lab-callouts-test").addEventListener("click", () => addonCall("callouts", "callouts_test"));
  },
};
