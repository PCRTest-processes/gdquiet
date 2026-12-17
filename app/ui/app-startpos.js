// GD Quiet page script: the Start positions tab (beta). Each start position in the level
// (read from game memory once per level) and how you do from each one, from your runs.

let spLevel = "";
let spPicked = false;   // you picked a level: it stays; else it follows the level you're playing
let spData = null;
let spTimer = null;
let spHideDone = false;
try {
  spHideDone = localStorage.getItem("gdq-sp-hide-done") === "1";
} catch (_) {}
let spClearArmed = null;   // "Uncheck all" asks for a second click

const spPct = (v) => `${Number(v).toFixed(2)}%`;
// Never "100" unless every try got there (199 of 200 read as 100%).
const spRate = (r) => (r === null || r === undefined ? "-" : `${r >= 1 ? 100 : Math.min(99, Math.round(r * 100))}`);
const spTier = (r) => (r === null || r === undefined ? "none" : r >= 0.6 ? "good" : r >= 0.3 ? "mid" : "bad");

async function startposLoop() {
  clearTimeout(spTimer);
  if (!$("view-startpos").classList.contains("on")) return;
  if (!pageHidden()) await startposLoad();
  // Every 2 seconds while you play the level shown, else every 5.
  spTimer = setTimeout(startposLoop, spData && spData.live ? 2000 : 5000);
}

async function startposLoad() {
  if (!api() || !api().get_start_positions) return;
  try {
    const asked = spLevel;
    // Until you pick one, GD Quiet chooses: the level you're playing, else the last read.
    const res = await api().get_start_positions(spPicked ? spLevel : "");
    if (asked !== spLevel) return;
    renderStartpos(res);
  } catch (_) {}
}

// What's missing before start positions can be read, as steps with a way there.
const SP_NEEDS = {
  detection: ["Turn on level detection (Per-level profiles from Eclipse label).", "Settings", "settings"],
  memory: ["Unlock game memory reading (read its warning first).", "Game memory", "memory"],
  memory_level: ["Turn on reading the level ID or name from game memory.", "Game memory", "memory"],
  switch: ["Turn on Read start positions above.", "", ""],
};

const SP_STATUS = {
  waiting: "Open a level in Geometry Dash to read its start positions.",
  reading: "Reading this level's start positions...",
  not_found: "Couldn't find this level's objects in Geometry Dash's memory. Try Search again on the Game memory tab, or copy a memory report there for a bug report.",
};

function renderStartposNeeds(d) {
  const box = $("sp-needs");
  const sig = JSON.stringify(d.needs);
  if (box.dataset.sig !== sig) {
    box.dataset.sig = sig;
    box.textContent = "";
    d.needs.forEach((id) => {
      const [text, label, page] = SP_NEEDS[id] || [];
      if (!text) return;
      const li = document.createElement("li");
      li.appendChild(hrEl("span", text));
      if (page) {
        const b = hrEl("button", label, "link-btn");
        b.type = "button";
        b.addEventListener("click", () => showPage(page));
        li.append(" ", b);
      }
      box.appendChild(li);
    });
  }
  box.hidden = !d.needs.length;
  let status = "";
  if (!d.needs.length) {
    if (d.status === "ok") status = d.playing_read ? "Read from the level you're playing." : "Ready: start positions are read when you open a level.";
    else status = SP_STATUS[d.status] || SP_STATUS.waiting;
  }
  const el = $("sp-status");
  el.textContent = status;
  el.classList.toggle("warn", d.status === "not_found" && !d.needs.length);
}

function renderStartpos(d) {
  if (!d) return;
  spData = d;
  spLevel = d.level || "";
  renderStartposNeeds(d);

  const sel = $("sp-level");
  const sig = JSON.stringify(d.levels.map((l) => [l.key, l.name, l.count]));
  if (sel.dataset.sig !== sig) {
    sel.dataset.sig = sig;
    sel.textContent = "";
    d.levels.forEach((l) => {
      const o = document.createElement("option");
      o.value = l.key;
      o.textContent = l.count === 1 ? `${l.name} · 1 start position` : `${l.name} · ${l.count} start positions`;
      sel.appendChild(o);
    });
  }
  sel.value = spLevel;
  sel.disabled = !d.levels.length;
  sel.closest(".pr-head").hidden = !d.levels.length;
  $("sp-live").hidden = !(d.live && d.playing_key === spLevel);
  $("sp-tools").hidden = !spLevel;

  const rows = d.positions || [];
  $("sp-empty").hidden = Boolean(spLevel);
  $("sp-none").hidden = !spLevel || rows.length > 0;
  if (!rows.length) {
    $("sp-tiles").textContent = "";
    $("sp-tiles").dataset.sig = "";
    $("sp-strip").hidden = true;
    $("sp-done-bar").hidden = true;
    $("sp-list").textContent = "";
    $("sp-list").dataset.sig = "";
    return;
  }

  const tiles = $("sp-tiles");
  const weak = d.weakest === null || d.weakest === undefined ? null : rows[d.weakest];
  const tileSig = JSON.stringify([rows.length, d.played, d.done, d.session, weak && [weak.number, weak.rate]]);
  if (tiles.dataset.sig !== tileSig) {
    tiles.dataset.sig = tileSig;
    hrTiles("sp-tiles", [
      ["Start positions", rows.length, "", d.played === 1 ? "played from 1" : `played from ${d.played}`],
      ["Done", d.done, "", d.done >= rows.length ? "All done!" : `of ${rows.length}`],
      ["Weakest", weak ? `#${weak.number}` : null, "", weak ? `${spRate(weak.rate)}% get to the next` : "Needs 3 tries from one"],
      ["This session", d.session, "", d.session === 1 ? "try from a start position" : "tries from start positions"],
    ]);
  }

  renderStartposStrip(d, rows);
  renderStartposDone(d, rows);

  // Rebuilt only when the numbers change (never for the live run: that's a class below).
  const list = $("sp-list");
  const practice = navAvailable("practice");
  const listSig = JSON.stringify([spLevel, rows, d.weakest, d.practicing, practice, spHideDone]);
  if (list.dataset.sig !== listSig) {
    list.dataset.sig = listSig;
    list.replaceChildren(...rows.filter((r) => !(spHideDone && r.done)).map((r) => spRow(r, d, practice)));
    if (spHideDone && rows.every((r) => r.done)) list.appendChild(hrEl("div", "Every start position is done. Untick Hide done to see them.", "lvl-empty"));
  }
  const liveIndex = d.live && d.playing_key === spLevel ? d.live.index : null;
  list.querySelectorAll(".sp-row").forEach((row) => {
    row.classList.toggle("live", liveIndex !== null && Number(row.dataset.index) === liveIndex);
  });
}

// The level as a bar: a mark at each start position (coloured by how often you get to the
// next one), your best from 0, and how far the run you're on has got.
function renderStartposStrip(d, rows) {
  const strip = $("sp-strip");
  strip.hidden = false;
  const live = d.live && d.playing_key === spLevel ? d.live : null;
  const sig = JSON.stringify([spLevel, rows.map((r) => [r.percent, r.rate, r.done]), d.best_from_0, d.weakest]);
  if (strip.dataset.sig !== sig) {
    strip.dataset.sig = sig;
    strip.textContent = "";
    const track = hrEl("div", undefined, "sp-track");
    if (typeof d.best_from_0 === "number" && d.best_from_0 > 0) {
      const best = hrEl("span", undefined, "sp-best");
      best.style.width = `${Math.min(100, d.best_from_0)}%`;
      best.title = `Best from 0: ${spPct(d.best_from_0)}`;
      track.appendChild(best);
    }
    const run = hrEl("span", undefined, "sp-run");
    run.id = "sp-run";
    track.appendChild(run);
    rows.forEach((r) => {
      const mark = hrEl("button", undefined, `sp-mark ${r.done ? "done" : spTier(r.rate)}${r.index === d.weakest ? " weak" : ""}`);
      mark.type = "button";
      mark.style.left = `${r.percent}%`;
      mark.dataset.index = String(r.index);
      let tip = r.tries ? `#${r.number} · ${spPct(r.percent)} · ${spRate(r.rate)}% get to the next` : `#${r.number} · ${spPct(r.percent)}`;
      if (r.done) tip = `#${r.number} · ${spPct(r.percent)} · Done`;
      mark.title = tip;
      mark.setAttribute("aria-label", tip);
      mark.addEventListener("click", () => {
        let row = $("sp-list").querySelector(`.sp-row[data-index="${r.index}"]`);
        if (!row && spHideDone) {   // (a done one that's hidden: show them again)
          spSetHideDone(false);
          row = $("sp-list").querySelector(`.sp-row[data-index="${r.index}"]`);
        }
        if (!row) return;
        row.scrollIntoView({ block: "nearest", behavior: "smooth" });
        row.classList.remove("flash");
        void row.offsetWidth;
        row.classList.add("flash");
      });
      track.appendChild(mark);
    });
    const ends = hrEl("div", undefined, "sp-ends");
    ends.append(hrEl("span", "0%"), hrEl("span", "100%"));
    strip.append(track, ends);
  }
  const run = $("sp-run");
  if (run) {
    const from = live ? (live.from_start ? 0 : live.index !== null ? rows[live.index].percent : null) : null;
    run.hidden = from === null;
    if (from !== null) {
      run.style.left = `${from}%`;
      run.style.width = `${Math.max(0, Math.min(100, live.peak) - from)}%`;
    }
  }
}

function spRow(r, d, practice) {
  const row = hrEl("div", undefined, "sp-row" + (r.index === d.weakest ? " weak" : "") + (r.done ? " done" : ""));
  row.setAttribute("role", "listitem");
  row.dataset.index = String(r.index);

  const head = hrEl("div", undefined, "sp-row-head");
  const check = hrEl("button", undefined, "sp-check");
  check.type = "button";
  check.setAttribute("role", "checkbox");
  check.setAttribute("aria-checked", String(Boolean(r.done)));
  check.title = r.done ? "Done. Click to uncheck it." : "Check it off as done";
  check.setAttribute("aria-label", `Start position ${r.number} done`);
  check.addEventListener("click", () => spSetDone(r.index, !r.done));
  head.append(check, hrEl("span", `#${r.number}`, "sp-num"), hrEl("b", spPct(r.percent), "sp-at"));
  const mode = hrEl("span", undefined, "sp-mode");
  mode.append(hrEl("span", r.gamemode), hrEl("span", r.speed));
  if (r.mini) mode.appendChild(hrEl("span", "Mini"));
  if (r.dual) mode.appendChild(hrEl("span", "Dual"));
  head.appendChild(mode);
  if (r.done) head.appendChild(hrEl("span", "Done", "sp-done-flag"));
  if (r.index === d.weakest) head.appendChild(hrEl("span", "Weakest", "sp-flag"));
  head.appendChild(hrEl("span", "Playing from here", "sp-here"));
  const spacer = hrEl("span", undefined, "sp-grow");
  head.appendChild(spacer);
  if (practice && !r.done && r.next - r.percent >= 0.5) {
    const have = (d.practicing || []).some(([a, b]) => Math.abs(a - r.percent) < 0.01 && Math.abs(b - r.next) < 0.01);
    const btn = hrEl("button", have ? "Practicing" : "Practice it", "btn ghost sm");
    btn.type = "button";
    btn.disabled = have;
    btn.title = `Follow ${spPct(r.percent)} to ${spPct(r.next)} on the Practice tab`;
    btn.addEventListener("click", async () => {
      if (!api()) return;
      btn.disabled = true;
      const res = await api().add_practice_section(spLevel, r.percent, r.next, false);
      if (res && res.ok) {
        btn.textContent = "Practicing";
        flashSaved();
      } else {
        btn.disabled = false;
      }
      startposLoad();
    });
    head.appendChild(btn);
  }
  row.appendChild(head);

  const stats = hrEl("div", undefined, "sp-stats");
  if (!r.tries) {
    stats.appendChild(hrEl("span", "No runs from here yet.", "sp-none"));
  } else {
    const stat = (k, v) => {
      const s = hrEl("span", undefined, "sp-stat");
      s.append(hrEl("span", k, "k"), hrEl("b", v));
      return s;
    };
    stats.append(stat("Tries", String(r.tries)), stat("Best", spPct(r.best)));
    if (r.to_end) stats.appendChild(stat("To the end", `×${r.to_end}`));
    if (r.session_tries) stats.appendChild(stat("This session", `${r.session_reached}/${r.session_tries}`));
    const next = hrEl("div", undefined, "sp-next");
    const label = hrEl("span", r.next >= 100 ? "Gets to the end" : `Gets to ${spPct(r.next)}`, "k");
    const bar = hrEl("div", undefined, `sp-bar ${spTier(r.rate)}`);
    const fill = hrEl("span");
    fill.style.width = `${Math.round((r.rate || 0) * 100)}%`;
    bar.appendChild(fill);
    next.append(label, bar, hrEl("b", `${spRate(r.rate)}%`), hrEl("span", `${r.reached} of ${r.tries}`, "sub-desc"));
    stats.appendChild(next);
  }
  row.appendChild(stats);

  if (r.recent && r.recent.length) {
    const last = hrEl("div", undefined, "pr-last sp-last");
    last.appendChild(hrEl("span", "Latest tries"));
    r.recent.forEach((ok) => {
      const i = document.createElement("i");
      if (ok) i.className = "ok";
      i.title = ok ? "Got to the next one" : "Died before the next one";
      last.appendChild(i);
    });
    row.appendChild(last);
  }
  return row;
}

// The done bar: how many are checked off, and checking off the ones you've beaten.
function renderStartposDone(d, rows) {
  const bar = $("sp-done-bar");
  bar.hidden = false;
  $("sp-done-fill").style.width = `${rows.length ? Math.round((d.done / rows.length) * 100) : 0}%`;
  $("sp-done-text").textContent = d.done >= rows.length ? "All done!" : `${d.done} of ${rows.length} done`;
  const beaten = $("sp-done-beaten");
  beaten.hidden = !d.beaten_not_done;
  beaten.textContent = d.beaten_not_done === 1 ? "Check off the 1 you've beaten" : `Check off the ${d.beaten_not_done} you've beaten`;
  beaten.title = "Every start position you've got to the end from";
  const clear = $("sp-done-clear");
  clear.hidden = !d.done;
  if (!spClearArmed) clear.textContent = "Uncheck all";
  $("sp-hide-done").checked = spHideDone;
}

async function spSetDone(index, done) {
  if (!api() || !spLevel) return;
  const res = await api().set_startpos_done(spLevel, index, done);
  if (res) {
    flashSaved();
    renderStartpos(res);
  }
}

async function spAllDone(which) {
  if (!api() || !spLevel) return;
  const res = await api().set_startpos_all_done(spLevel, which);
  if (res) {
    flashSaved();
    renderStartpos(res);
  }
}

function spSetHideDone(on) {
  spHideDone = on;
  try {
    localStorage.setItem("gdq-sp-hide-done", on ? "1" : "0");
  } catch (_) {}
  if (spData) renderStartpos(spData);
}

function startposBind() {
  $("sp-done-beaten").addEventListener("click", () => spAllDone("beaten"));
  $("sp-hide-done").addEventListener("change", () => spSetHideDone($("sp-hide-done").checked));
  $("sp-done-clear").addEventListener("click", () => {
    const btn = $("sp-done-clear");
    if (!spClearArmed) {
      btn.textContent = "Click again to uncheck all";
      spClearArmed = setTimeout(() => { spClearArmed = null; btn.textContent = "Uncheck all"; }, 3000);
      return;
    }
    clearTimeout(spClearArmed);
    spClearArmed = null;
    spAllDone("none");
  });
  $("sp-level").addEventListener("change", () => {
    spLevel = $("sp-level").value;
    spPicked = true;
    startposLoad();
  });
  $("sp-forget").addEventListener("click", async () => {
    if (!api() || !spLevel) return;
    const res = await api().forget_start_positions(spLevel);
    spPicked = false;
    spLevel = "";
    renderStartpos(res);
  });
}
