// GD Quiet page script: Polling GD Quiet for its state and the live %.

// Live %: a tiny call every 50 ms so the number keeps up with the game.
// While GD Quiet is minimized or in the tray nobody sees the page, so both
// refreshes slow right down (they used to run 25 times a second regardless).
let liveAt = 0;
// The capture preview is only shown on the Screen capture page; elsewhere skip encoding it.
const wantPreview = () => $("view-capture").classList.contains("on");
function renderLivePct(pct) {
  const txt = pct !== null && pct !== undefined ? `${Number(pct).toFixed(2)} %` : "-- %";
  if ($("watcher-pct").textContent !== txt) $("watcher-pct").textContent = txt;
  if ($("cap-detected-pct").textContent !== txt) $("cap-detected-pct").textContent = txt;
  // Overview > Now
  const has = pct !== null && pct !== undefined && isFinite(Number(pct));
  const big = has ? Number(pct).toFixed(1) : "--";
  if ($("now-pct").textContent !== big) {
    $("now-pct").textContent = big;
    const at = has ? Math.max(0, Math.min(100, Number(pct))) + "%" : "0%";
    $("now-fill").style.width = at;
    $("now-mark").style.left = at;
    $("now-mark").hidden = !has;
  }
}
async function liveLoop() {
  try {
    if (api() && api().get_live) {
      const live = await api().get_live();
      liveAt = Date.now();
      windowHidden = Boolean(live.hidden);
      if (!pageHidden()) renderLivePct(live.percent);
    }
  } catch (_) {}
  setTimeout(liveLoop, pageHidden() ? 1000 : 50);
}

async function pollLoop() {
  try {
    if (api() && activeMutations === 0 && !pageHidden()) {
      const epochAtStart = mutationEpoch;
      const st = await api().get_state(wantPreview(), true);
      if (activeMutations === 0 && epochAtStart === mutationEpoch) {
        applyState(st);
      }
    }
  } catch (_) {}
  pollTimer = setTimeout(pollLoop, pageHidden() ? 1000 : 220);
}
