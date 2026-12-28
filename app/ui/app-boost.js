// GD Quiet page script: Settings > Boost perks: what everyone has, next to what boosting the GD Quiet
// Discord adds (the table itself is in index.html), which of them you have, and the next step to get them.

let boostSig = "";

function boostRender(state) {
  const signedIn = (state.account || {}).status === "signed_in", member = state.discord_member === true;
  const have = (state.discord_perks || []).length > 0;
  const sig = [signedIn, member, have, state.discord_booster, state.discord_gifted].join();
  if (sig === boostSig) return;
  boostSig = sig;
  $("boost-mine-free").hidden = have;
  $("boost-mine-boost").hidden = !have;
  $("boost-how").hidden = have;
  $("boost-thanks").hidden = !have;
  addonText("boost-thanks", !have ? "" : state.discord_booster ? "You're boosting the GD Quiet Discord. Thank you!"
    : state.discord_gifted ? "You have these without boosting: a gift from the GD Quiet team." : "You have these for helping out with GD Quiet.");
  $("boost-step-in").classList.toggle("done", signedIn);
  $("boost-step-join").classList.toggle("done", member);
  $("boost-go").hidden = have;
  addonText("boost-go", !signedIn ? "Sign in with Discord" : member ? "Boost in Discord" : "Join the Discord");
}

function boostModal(open) {
  $("boost-modal").hidden = !open;
  if (!open) return $("boost-open").focus();
  $("boost-body").scrollTop = 0;
  $("boost-body").focus();   // (so the keys scroll it)
}

function boostBind() {
  $("boost-open").addEventListener("click", () => boostModal(true));
  $("boost-x").addEventListener("click", () => boostModal(false));
  $("boost-modal").addEventListener("click", (e) => { if (e.target === e.currentTarget) boostModal(false); });
  $("boost-modal").addEventListener("keydown", (e) => { if (e.key === "Escape") boostModal(false); });
  $("boost-go").addEventListener("click", () => {
    const state = latestState || {};
    if ((state.account || {}).status !== "signed_in") return mutate((a) => a.discord_sign_in());
    if (api() && state.discord_invite) api().open_url(state.discord_invite);   // (in the server already: Discord opens it)
  });
}
