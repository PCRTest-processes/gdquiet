// GD Quiet's Level details add-on (lab_levelinfo.py): each level's creator, song, length and
// objects on the Levels tab. Asked for the levels shown, a few at a time (the app looks the
// rest up in the background and the page asks again).

const levelInfo = {};
let levelInfoAskedAt = 0;
let levelInfoRetry = null;

function levelInfoBits(l) {
  if (!latestState || !latestState.cfg || !latestState.cfg.lab_levelinfo_on || !l.level_id) return [];
  const d = levelInfo[l.level_id];
  if (!d) {
    levelInfoAsk();
    return [];
  }
  const bits = [];
  if (d.creator) bits.push(`<span class="lvl-extra">by ${escapeHtml(d.creator)}</span>`);
  if (d.song) bits.push(`<span class="lvl-extra" data-no-i18n>♪ ${escapeHtml(d.song)}</span>`);
  if (d.length) bits.push(`<span class="lvl-extra">${escapeHtml(d.length)}</span>`);
  if (d.objects) bits.push(`<span class="lvl-extra">${Number(d.objects).toLocaleString()} objects</span>`);
  return bits;
}

function levelInfoAsk() {
  const now = Date.now();
  if (now - levelInfoAskedAt < 3000) return;
  levelInfoAskedAt = now;
  const ids = ((latestState && latestState.levels) || []).map((l) => l.level_id).filter((id) => id && !levelInfo[id]);
  if (!ids.length) return;
  addonCall("levelinfo", "level_details", ids).then((res) => {
    const got = (res && res.details) || {};
    if (Object.keys(got).length) {
      Object.assign(levelInfo, got);
      if (latestState) renderLevels(latestState.levels || []);   // (its signature changed: levelInfoSig)
    }
    clearTimeout(levelInfoRetry);
    if (res && res.on && ids.some((id) => !levelInfo[id])) {
      levelInfoRetry = setTimeout(() => { if (navCurrent() === "levels") levelInfoAsk(); }, 3500);
    }
  }).catch(() => {});
}

GDQ_ADDONS.levelinfo = {
  levelBits: levelInfoBits,
  levelSig() {
    const on = Boolean(latestState && latestState.cfg && latestState.cfg.lab_levelinfo_on);
    return `${on}:${Object.keys(levelInfo).length}`;
  },
};
