// GD Quiet page script: Make GD Quiet yours (app_features.py): which tabs to show, light
// or dark, and beta features or not. It stays on screen until it's answered: no close
// button, and Esc or a click outside does nothing.

const featPick = { layout: "", theme: "", beta: "" };
let featOpen = false;

function featChoices() {
  const sections = [...document.querySelectorAll("#feat-sections input:checked")].map((i) => i.value);
  return { layout: featPick.layout, sections, theme: featPick.theme, beta: featPick.beta === "yes" };
}

function featRender() {
  document.querySelectorAll("[data-feat-layout]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.featLayout === featPick.layout)));
  document.querySelectorAll("[data-feat-theme]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.featTheme === featPick.theme)));
  document.querySelectorAll("[data-feat-beta]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.featBeta === featPick.beta)));
  $("feat-sections").hidden = featPick.layout !== "custom";
  const left = [featPick.layout, featPick.theme, featPick.beta].filter((v) => !v).length;
  $("feat-done").disabled = left > 0;
  $("feat-left").textContent = left ? "Answer all three to continue." : "You can change all of this later in Settings.";
}

function renderFeatures(state) {
  const f = state.features || {};
  const want = f.picked === false;
  $("feat-account").hidden = !(want && f.can_sign_in);
  if (want && !featOpen) {
    featOpen = true;
    $("feat-modal").hidden = false;
    const page = document.querySelector(".app");
    if (page) page.inert = true;   // (the page behind can't be reached meanwhile)
    featRender();
    const first = document.querySelector("[data-feat-layout]");
    if (first) first.focus();
  } else if (!want && featOpen) {
    featOpen = false;   // (answered: here, or on another PC once signed in)
    $("feat-modal").hidden = true;
    const page = document.querySelector(".app");
    if (page) page.inert = false;
  }
}

function featuresBind() {
  document.querySelectorAll("[data-feat-layout]").forEach((b) => b.addEventListener("click", () => { featPick.layout = b.dataset.featLayout; featRender(); }));
  document.querySelectorAll("[data-feat-theme]").forEach((b) => b.addEventListener("click", () => { featPick.theme = b.dataset.featTheme; featRender(); }));
  document.querySelectorAll("[data-feat-beta]").forEach((b) => b.addEventListener("click", () => { featPick.beta = b.dataset.featBeta; featRender(); }));
  $("feat-sign-in").addEventListener("click", () => mutate((a) => a.discord_sign_in()));
  $("feat-done").addEventListener("click", async () => {
    if ($("feat-done").disabled) return;
    await mutate((a) => a.save_feature_choices(featChoices()));
  });
}
