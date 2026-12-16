// GD Quiet page script: Discord deafen > "Discord app (exact)": the setup steps, and
// the keys filling themselves in as you copy them in Discord's Developer Portal.

let dappFillTimer = null;
const DAPP_ID_RE = /^\d{17,21}$/;
const DAPP_SECRET_RE = /^[A-Za-z0-9_-]{32}$/;

function dappKeysOk() {
  const id = $("dapp-id").value.trim();
  const secret = $("dapp-secret").value.trim();
  const saved = latestState && latestState.discord_app;
  // A secret already saved for this same ID doesn't need pasting again.
  const secretOk = DAPP_SECRET_RE.test(secret) || (!secret && saved && saved.has_secret && saved.client_id === id);
  return DAPP_ID_RE.test(id) && secretOk;
}

function dappBind() {
  document.querySelectorAll("[data-dapp-mode]").forEach((b) => {
    b.addEventListener("click", async () => {
      await mutate((a) => a.set_discord_deafen_mode(b.dataset.dappMode));
      flashSaved();
    });
  });
  $("dapp-portal").addEventListener("click", () => api() && api().open_url("https://discord.com/developers/applications"));
  $("dapp-copy-redirect").addEventListener("click", async () => {
    const btn = $("dapp-copy-redirect");
    const ok = await copyText($("dapp-redirect").textContent.trim());
    btn.textContent = ok ? "Copied" : "Couldn't copy";
    setTimeout(() => { btn.textContent = "Copy"; }, 1500);
  });
  ["dapp-id", "dapp-secret"].forEach((id) => $(id).addEventListener("input", () => {
    $("dapp-connect").disabled = !dappKeysOk();
  }));
  $("dapp-connect").addEventListener("click", async () => {
    const id = $("dapp-id").value.trim();
    const secret = $("dapp-secret").value.trim();
    const saved = latestState && latestState.discord_app;
    if (!secret && saved && saved.has_secret && saved.client_id === id) {
      await mutate((a) => a.connect_discord_app());   // (keys already saved)
    } else {
      await mutate((a) => a.save_discord_app(id, secret));
    }
    $("dapp-secret").value = "";
  });
  $("dapp-test").addEventListener("click", () => mutate((a) => a.test_discord_app()));
  window.addEventListener("focus", () => dappCheckClipboard());   // (back from the Developer Portal)
  $("dapp-forget").addEventListener("click", async () => {
    await mutate((a) => a.forget_discord_app());
    $("dapp-id").value = "";
    $("dapp-secret").value = "";
  });
}

// Keys fill themselves in from what you copy in Discord's Developer Portal (GD Quiet only
// ever passes along something shaped like a Client ID or Client Secret). Careful about it:
// what was on the clipboard before the steps showed is ignored, a Client ID that's already
// right is never replaced, the secret only fills once the ID is in, and it only looks
// while GD Quiet's window has focus (and right when you come back to it).
let dappSeen = null;   // what the clipboard held when the steps first showed

function dappStepsShowing() {
  return $("view-deafen").classList.contains("on") && !$("dapp-box").hidden && !$("dapp-steps").hidden;
}

async function dappCheckClipboard() {
  if (!dappStepsShowing()) {
    dappSeen = null;
    return;
  }
  if (pageHidden() || !document.hasFocus() || !api() || !api().discord_app_clipboard) return;
  let got = {};
  try {
    got = (await api().discord_app_clipboard()) || {};
  } catch (_) {
    return;
  }
  if (dappSeen === null) {
    dappSeen = got;   // (already there: not something you just copied)
    return;
  }
  const idInp = $("dapp-id");
  const secInp = $("dapp-secret");
  const idOk = DAPP_ID_RE.test(idInp.value.trim());
  if (got.client_id && got.client_id !== dappSeen.client_id && !idOk && document.activeElement !== idInp) {
    idInp.value = got.client_id;
    idInp.classList.add("filled");
  }
  if (got.secret && got.secret !== dappSeen.secret && DAPP_ID_RE.test(idInp.value.trim())
      && !secInp.value.trim() && document.activeElement !== secInp) {
    secInp.value = got.secret;
    secInp.classList.add("filled");
  }
  $("dapp-connect").disabled = !dappKeysOk();
}

async function dappFillLoop() {
  clearTimeout(dappFillTimer);
  await dappCheckClipboard();
  if (dappStepsShowing()) dappFillTimer = setTimeout(dappFillLoop, 1000);
  else dappFillTimer = null;
}

function renderDiscordApp(d) {
  const mode = d.mode === "app" ? "app" : "hotkey";
  document.querySelectorAll("[data-dapp-mode]").forEach((b) => b.classList.toggle("on", b.dataset.dappMode === mode));
  const box = $("dapp-box");
  const wasHidden = box.hidden;
  box.hidden = mode !== "app";
  const done = Boolean(d.signed_in);
  $("dapp-done").hidden = !done;
  $("dapp-steps").hidden = done;
  $("dapp-done-head").textContent = d.user ? `Connected as ${d.user}` : "Connected";
  $("dapp-redirect").textContent = d.redirect || "http://localhost";
  if (d.client_id && !$("dapp-id").value && document.activeElement !== $("dapp-id")) $("dapp-id").value = d.client_id;
  if (document.activeElement !== $("dapp-secret")) $("dapp-secret").placeholder = d.has_secret ? "Client Secret (saved)" : "Client Secret";
  const busy = d.status === "waiting" || d.status === "connecting" || d.status === "testing";
  $("dapp-connect").disabled = busy || !dappKeysOk();
  $("dapp-connect").textContent = d.status === "waiting" ? "Waiting for Discord…" : "Connect";
  $("dapp-test").disabled = busy;
  const msg = $("dapp-msg");
  msg.hidden = !d.message;
  msg.textContent = d.message || "";
  msg.className = "dapp-msg" + (d.status === "error" ? " bad" : d.status === "waiting" || d.status === "testing" ? " wait" : " ok");
  if (!box.hidden && (wasHidden || !dappFillTimer)) dappFillLoop();
}
