// GD Quiet page script: the setup guide. Shown once, on a new install's first start (an
// update never shows it: settings saved before it existed count as done, see load_config),
// and again from Settings > Troubleshooting > Setup guide. It's a card in the corner, so the
// tab a step opens can be used underneath it. It only changes a setting when you go on from
// a step (and Close leaves everything as it is).

const GUIDE_STEPS = ["welcome", "game", "apps", "pct", "test", "done"];
const GUIDE_PAGES = { apps: "apps", pct: "overview", test: "overview" };
let guideStep = 0;
let guideOpen = false;
let guideClosing = false;
let guideMode = "overall";

function guideShow(step) {
  guideStep = Math.max(0, Math.min(GUIDE_STEPS.length - 1, step));
  const name = GUIDE_STEPS[guideStep];
  document.querySelectorAll("#guide .guide-step").forEach((el) => { el.hidden = el.dataset.step !== name; });
  $("guide-back").hidden = guideStep === 0;
  $("guide-next").textContent = name === "welcome" ? t("Start") : name === "done" ? t("Finish") : t("Next");
  const steps = GUIDE_STEPS.length - 2;   // (not counting the welcome and the end)
  $("guide-count").textContent = name === "welcome" || name === "done"
    ? t("Setup") : t("Step {0} of {1}").replace("{0}", String(guideStep)).replace("{1}", String(steps));
  const page = GUIDE_PAGES[name];
  if (page) showPage(page);
  if (name === "pct") guidePctStart();
  if (latestState) renderGuide(latestState);
  const card = $("guide");
  if (card && !card.contains(document.activeElement)) $("guide-next").focus({ preventScroll: true });
}

// The "When should it mute?" step: the % box starts at the % saved now (the choice of one %
// or each level's own stays as picked when coming back to this step).
function guidePctStart() {
  const cfg = (latestState && latestState.cfg) || {};
  const input = $("guide-pct-input");
  if (document.activeElement !== input) input.value = String(Math.round(Number(cfg.mute_at_percent ?? 50)));
}

async function guideApplyPct() {
  if (guideMode === "overall") {
    const value = Number($("guide-pct-input").value);
    await mutate((a) => a.set_setting("level_overall_mute", true));
    if ($("guide-pct-input").value !== "" && Number.isFinite(value)) {
      await mutate((a) => a.set_threshold(Math.max(0, Math.min(100, value))));
    }
  } else {
    await mutate((a) => a.set_setting("level_overall_mute", false));
  }
}

async function guideNext() {
  const name = GUIDE_STEPS[guideStep];
  if (name === "done") return guideClose();
  if (name === "pct") await guideApplyPct();
  guideShow(guideStep + 1);
}

async function guideClose() {
  guideClosing = true;
  guideOpen = false;
  $("guide").hidden = true;
  try {
    await mutate((a) => a.set_setting("first_guide_done", true));
  } finally {
    guideClosing = false;
  }
}

function renderGuide(state) {
  const cfg = state.cfg || {};
  // (After Make GD Quiet yours, if that's still waiting for an answer.)
  const wanted = cfg.first_guide_done === false && !guideClosing && !(state.features && state.features.picked === false);
  if (wanted && !guideOpen) {
    guideOpen = true;
    guideMode = "overall";   // (the simplest, suggested first)
    $("guide").hidden = false;
    guideShow(0);
    return;
  }
  if (!wanted && guideOpen && !guideClosing) {
    guideOpen = false;   // (finished on another window, or settings reset)
    $("guide").hidden = true;
  }
  if (!guideOpen) return;
  const name = GUIDE_STEPS[guideStep];
  if (name === "apps") {
    const n = (cfg.selected_apps || []).length;
    const text = n === 0 ? t("No apps picked yet.") : n === 1 ? t("1 app picked.") : t("{0} apps picked.").replace("{0}", String(n));
    if ($("guide-apps-count").textContent !== text) $("guide-apps-count").textContent = text;
    $("guide-apps-count").classList.toggle("ok", n > 0);
  } else if (name === "pct") {
    document.querySelectorAll("#guide [data-guide-mode]").forEach((b) => {
      b.classList.toggle("on", b.dataset.guideMode === guideMode);
      b.setAttribute("aria-pressed", String(b.dataset.guideMode === guideMode));
    });
    $("guide-pct-overall").hidden = guideMode !== "overall";
    $("guide-pct-each").hidden = guideMode !== "each";
  } else if (name === "test") {
    const test = state.test || {};
    let text = "";
    if (test.active) {
      const pct = typeof test.last_percent === "number" ? `${test.last_percent.toFixed(2)}%` : t("no % yet");
      text = t("Testing ({0}): {1}").replace("{0}", test.status_text || "").replace("{1}", pct);
    } else if (test.completed) {
      text = test.passed ? t("It reads your %. All good.") : t("It couldn't read your % during the test.");
    }
    if ($("guide-test-status").textContent !== text) $("guide-test-status").textContent = text;
    $("guide-test-status").classList.toggle("ok", Boolean(test.completed && test.passed));
    $("guide-test-status").classList.toggle("bad", Boolean(test.completed && !test.passed));
    $("guide-test-help").hidden = !(test.completed && !test.passed);
    const btn = test.active ? t("Stop the test") : test.completed ? t("Test again") : t("Start the test");
    if ($("guide-test-btn").textContent !== btn) $("guide-test-btn").textContent = btn;
  }
}

function guideBind() {
  $("guide-next").addEventListener("click", guideNext);
  $("guide-back").addEventListener("click", () => guideShow(guideStep - 1));
  $("guide-skip").addEventListener("click", guideClose);
  document.querySelectorAll("#guide [data-guide-mode]").forEach((b) => {
    b.addEventListener("click", () => {
      guideMode = b.dataset.guideMode;
      if (latestState) renderGuide(latestState);
    });
  });
  $("guide-pct-input").addEventListener("keydown", (e) => { if (e.key === "Enter") guideNext(); });
  $("guide-test-btn").addEventListener("click", () => mutate((a) => a.toggle_screen_test()));
  $("trouble-guide-btn").addEventListener("click", () => mutate((a) => a.set_setting("first_guide_done", false)));
  $("guide").addEventListener("keydown", (e) => { if (e.key === "Escape") guideClose(); });
}
