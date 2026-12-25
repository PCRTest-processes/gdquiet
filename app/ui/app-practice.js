// GD Quiet page script: the Practice tab (parts of a level, how often you get through them).

let prLevel = "";
let prPicked = false;   // you picked a level: it stays; else it follows the level you're playing
let prData = null;
let prTimer = null;

const prPct = (v) => `${Number(v).toFixed(2).replace(/\.?0+$/, "")}%`;
// Never "100" unless every try got through (199 of 200 read as 100%).
const prRate = (r) => (r === null || r === undefined ? "-" : `${r >= 1 ? 100 : Math.min(99, Math.round(r * 100))}`);

async function practiceLoop() {
  clearTimeout(prTimer);
  if (!$("view-practice").classList.contains("on")) return;
  if (!pageHidden()) await practiceLoad();
  // Every 2 seconds while you play the level shown, else every 5.
  prTimer = setTimeout(practiceLoop, prData && prData.playing ? 2000 : 5000);
}

async function practiceLoad() {
  if (!api() || !api().get_practice) return;
  try {
    const asked = prLevel;
    // Until you pick one, GD Quiet chooses: the level you're playing, else your last.
    const res = await api().get_practice(prPicked ? prLevel : "");
    if (asked !== prLevel) return;
    renderPractice(res);
  } catch (_) {}
}

function renderPractice(d) {
  if (!d) return;
  prData = d;
  prLevel = d.level || "";
  const sel = $("pr-level");
  const sig = JSON.stringify(d.levels.map((l) => [l.key, l.name, l.sections]));
  if (sel.dataset.sig !== sig) {
    sel.dataset.sig = sig;
    sel.textContent = "";
    d.levels.forEach((l) => {
      const o = document.createElement("option");
      o.value = l.key;
      o.textContent = !l.sections ? l.name : l.sections === 1 ? `${l.name} · 1 part` : `${l.name} · ${l.sections} parts`;
      sel.appendChild(o);
    });
  }
  sel.value = prLevel;
  sel.disabled = !d.levels.length;
  $("pr-live").hidden = !d.playing;
  $("pr-add").querySelector("button[type=submit]").disabled = !prLevel;
  $("pr-empty").hidden = d.sections.length > 0;

  // Rebuilt only when the numbers change, never for the live run (that's a class below):
  // rebuilding every 2 seconds while you played made the cards flash and the page jump.
  // And drawn in one go: the tiles and charts used to fill in a moment after the cards.
  const list = $("pr-list");
  const listSig = JSON.stringify([d.sections, list.clientWidth]);
  if (list.dataset.sig !== listSig) {
    list.dataset.sig = listSig;
    const made = d.sections.map((s) => prCard(s));
    list.replaceChildren(...made.map((m) => m.card));
    made.forEach((m) => m.fill());
  }
  list.querySelectorAll(".pr-card").forEach((card) => {
    const s = d.sections.find((x) => x.id === card.dataset.id);
    const live = Boolean(s && d.live && d.live.start !== null && d.live.start <= s.from + 1 && d.live.peak >= s.from);
    card.classList.toggle("live", live);
  });

  const hard = $("pr-hard");
  const hardSig = JSON.stringify([d.hardest, d.sections.map((s) => [s.from, s.to])]);
  if (hard.dataset.sig !== hardSig) {
    hard.dataset.sig = hardSig;
    hard.textContent = "";
    if (!d.hardest.length) {
      const e = document.createElement("div");
      e.className = "hr-empty";
      e.textContent = prLevel ? "Play this level a few more times to see where you get stuck." : "No runs yet.";
      // (What it'll look like: a strip of the level, darker where runs stop.)
      const strip = document.createElement("div");
      strip.className = "pr-heat-ghost";
      strip.setAttribute("aria-hidden", "true");
      for (let i = 0; i < 20; i++) strip.appendChild(document.createElement("i"));
      hard.append(strip, e);
    }
    d.hardest.forEach((p) => {
      const row = document.createElement("div");
      row.className = "pr-hard-row";
      const name = document.createElement("b");
      name.textContent = `${p.from}-${p.to}%`;
      const bar = document.createElement("div");
      bar.className = "pr-hard-bar";
      const fill = document.createElement("span");
      fill.style.width = `${Math.round(p.rate * 100)}%`;
      bar.appendChild(fill);
      bar.title = `Got through ${p.passed} of ${p.tries} (${prRate(p.rate)}%)`;
      const have = d.sections.some((s) => s.from === p.from && s.to === p.to);
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "btn ghost sm";
      btn.textContent = have ? "Practicing" : "Practice it";
      btn.disabled = have;
      btn.addEventListener("click", () => prAdd(p.from, p.to, false));
      const rate = document.createElement("span");
      rate.className = "sub-desc";
      rate.textContent = `${prRate(p.rate)}% of ${p.tries}`;
      const left = document.createElement("div");
      left.append(bar, rate);
      row.append(name, left, btn);
      hard.appendChild(row);
    });
  }
}

// A part's card, and fill() to draw its tiles and chart once it's on the page.
function prCard(s) {
  const card = document.createElement("div");
  card.className = "pr-card";
  card.dataset.id = s.id;
  const head = document.createElement("div");
  head.className = "pr-card-head";
  const title = document.createElement("b");
  title.textContent = `${prPct(s.from)} to ${prPct(s.to)}`;
  const sub = document.createElement("span");
  sub.className = "sub";
  sub.textContent = s.with_full || s.from <= 3 ? "All runs" : "From start positions and practice";
  const x = document.createElement("button");
  x.type = "button";
  x.className = "pr-x";
  x.textContent = "×";
  x.title = "Stop following this part";
  x.setAttribute("aria-label", "Stop following this part");
  x.addEventListener("click", async () => {
    if (!api()) return;
    const res = await api().remove_practice_section(s.id);
    if (res && res.ok) renderPractice(res);
    else practiceLoad();   // (already gone: stay on this level)
  });
  head.append(title, sub, x);
  card.appendChild(head);

  const tiles = document.createElement("div");
  tiles.className = "hr-tiles pr-tiles";
  tiles.id = `pr-tiles-${s.id}`;
  card.appendChild(tiles);
  const fills = [() => {
    // (hrTiles fills a box by id: the card has to be on the page first.)
    if (!document.getElementById(tiles.id)) return;
    const lately = Math.min(20, s.tries);
    hrTiles(tiles.id, [
      ["Got through", s.tries ? prRate(s.rate) : null, "%", s.tries ? `${s.passed} of ${s.tries} tries` : "No tries yet"],
      ["In a row", s.streak, "", `best ${s.best_streak}`],
      ["This session", s.session.tries ? `${s.session.passed}/${s.session.tries}` : null, "", s.session.tries ? `${prRate(s.session.passed / s.session.tries)}%` : "No tries yet"],
      ["Lately", s.recent_rate === null ? null : prRate(s.recent_rate), "%", lately === 1 ? "last try" : `last ${lately} tries`],
    ]);
  }];

  if (s.last.length) {
    const last = document.createElement("div");
    last.className = "pr-last";
    const label = document.createElement("span");
    label.textContent = "Latest tries";
    last.appendChild(label);
    s.last.forEach((ok) => {
      const i = document.createElement("i");
      if (ok) i.className = "ok";
      i.title = ok ? "Got through" : "Died in it";
      last.appendChild(i);
    });
    card.appendChild(last);
  }

  if (s.days.length) {
    const box = document.createElement("div");
    box.className = "hr-cbox pr-chart";
    card.appendChild(box);
    fills.push(() => {
      if (!box.isConnected) return;
      const days = s.days.slice(-30);
      chBars(box, {
        label: "Tries each day", empty: "No tries with a date yet.", height: 120,
        yFmt: (v) => `${v}`,
        // (One day: its date under its bar; it had none.)
        xTicks: days.length > 1
          ? [[0.5, hrDayLabel(days[0].day), "start"], [days.length - 0.5, hrDayLabel(days[days.length - 1].day), "end"]]
          : [[0.5, hrDayLabel(days[0].day), "middle"]],
        series: [{ color: CH_GOOD }, { color: CH_LEVEL }],
        rows: days.map((x) => ({ values: [x.passed, x.tries - x.passed],
          tip: [hrDayLabel(x.day), [CH_GOOD, `Got through: ${x.passed}`], [CH_LEVEL, `Died in it: ${x.tries - x.passed}`],
            `${prRate(x.passed / x.tries)}% of ${x.tries}`] })),
      });
    });
  }
  return { card, fill: () => fills.forEach((f) => f()) };
}

async function prAdd(from, to, withFull) {
  if (!api() || !prLevel) return;
  prPicked = true;   // (adding a part to a level keeps you on it)
  const res = await api().add_practice_section(prLevel, from, to, withFull);
  const msg = $("pr-msg");
  if (res && res.ok) {
    msg.textContent = "";
    $("pr-from").value = "";
    $("pr-to").value = "";
    renderPractice(res);
  } else {
    msg.className = "pr-msg";
    msg.textContent = (res && res.error) || "Couldn't add that part.";
  }
}

function practiceBind() {
  $("pr-level").addEventListener("change", () => {
    prLevel = $("pr-level").value;
    prPicked = true;
    $("pr-msg").textContent = "";
    practiceLoad();
  });
  $("pr-add").addEventListener("submit", (e) => {
    e.preventDefault();
    prAdd($("pr-from").value.trim(), $("pr-to").value.trim(), $("pr-full").checked);
  });
}
