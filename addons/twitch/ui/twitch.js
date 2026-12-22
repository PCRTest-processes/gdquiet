// GD Quiet's Twitch chat add-on (lab_twitch.py): answers in your own Twitch chat.

function twitchRender(tw) {
  if (!tw) return;
  const msg = tw.status === "needs_app" ? "Twitch chat isn't set up in this version yet."
    : tw.status === "connected" ? `In ${tw.login}'s chat.`
    : tw.login ? `Signed in as ${tw.login}.${tw.message ? " " + tw.message : ""}` : tw.message || "Not signed in.";
  addonText("lab-twitch-msg", msg);
  $("lab-twitch-code").hidden = !tw.code;
  addonText("lab-twitch-code-text", tw.code ? tw.code.user_code : "");
  $("lab-twitch-in").hidden = Boolean(tw.login) || tw.status === "needs_app";
  $("lab-twitch-out").hidden = !tw.login;
}

function twitchBind() {
  if (!$("view-twitch")) return;
  $("lab-twitch-in").addEventListener("click", async () => twitchRender(await addonCall("twitch", "twitch_sign_in")));
  $("lab-twitch-out").addEventListener("click", async () => twitchRender(await addonCall("twitch", "twitch_sign_out")));
}

GDQ_ADDONS.twitch = {
  bind: twitchBind,
  page(page) {
    if (page === "twitch") addonLoop("twitch", async () => twitchRender(await addonCall("twitch", "state")), 1500);
  },
};
