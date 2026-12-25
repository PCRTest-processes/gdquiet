// GD Quiet page script: Polling GD Quiet for its state and the live %.

// Live %: a tiny call every 50 ms so the number keeps up with the game.
// While GD Quiet is minimized or in the tray nobody sees the page, so both
// refreshes slow right down (they used to run 25 times a second regardless).
let liveAt = 0;
let liveLast = { pct: null, platformer: "" };   // (the newest live reading, for the Overview's dial)
// The capture preview is only shown on the Screen capture page; elsewhere skip encoding it.
const wantPreview = () => $("view-capture").classList.contains("on");
// (In a platformer level, with the Platformer tab on: the time in the level, like 1:23.)
function renderLivePct(pct, platformer) {
  const txt = pct !== null && pct !== undefined ? `${Number(pct).toFixed(2)} %` : platformer ? String(platformer) : "-- %";
  if ($("watcher-pct").textContent !== txt) $("watcher-pct").textContent = txt;
  if ($("cap-detected-pct").textContent !== txt) $("cap-detected-pct").textContent = txt;
  liveLast = { pct: pct === undefined ? null : pct, platformer: platformer || "" };
  ovDialPct(liveLast.pct, liveLast.platformer);
}
async function liveLoop() {
  try {
    if (api() && api().get_live) {
      const live = await api().get_live();
      liveAt = Date.now();
      windowHidden = Boolean(live.hidden);
      if (!pageHidden()) renderLivePct(live.percent, live.platformer);
    }
  } catch (_) {}
  setTimeout(liveLoop, pageHidden() ? 1000 : 50);
}

async function pollLoop() {
  try {
    if (api() && activeMutations === 0 && !pageHidden()) {
      const epochAtStart = mutationEpoch;
      // (The levels the page has: left out of the answer while they're the same.)
      const st = await api().get_state(wantPreview(), true, (latestState && latestState.levels_sig) || "");
      if (activeMutations === 0 && epochAtStart === mutationEpoch) {
        applyState(st);
      }
    }
  } catch (_) {}
  pollTimer = setTimeout(pollLoop, pageHidden() ? 1000 : 220);
}
