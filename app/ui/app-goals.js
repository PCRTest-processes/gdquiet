// GD Quiet page script: the Goals tab (targets with progress from your runs).

let glData = null;
let glTimer = null;

const glNum = (v) => Number(v).toFixed(2).replace(/\.?0+$/, "");

async function goalsLoop() {
  clearTimeout(glTimer);
  if (!$("view-goals").classList.contains("on")) return;
  if (!pageHidden()) await goalsLoad();
  glTimer = setTimeout(goalsLoop, 4000);
}

async function goalsLoad() {
  if (!api() || !api().get_goals) return;
  try {
    renderGoals(await api().get_goals());
  } catch (_) {}
}

function glDaysLeft(n) {
  if (n === undefined || n === null) return "";
  if (n > 1) return `${n} days left`;
  if (n === 1) return "1 day left";
  if (n === 0) return "Due today";
  return n === -1 ? "1 day late" : `${-n} days late`;
}

function glValue(g) {
  if (g.kind === "best") return g.done ? `Best ${glNum(g.value)}%` : `${glNum(g.value)}% of ${glNum(g.target)}%`;
  if (g.kind === "runs") return `${g.value} of ${g.target} runs today`;
  return `${g.value} of ${g.target} in a row`;
}

// "Bloodbath: 80% from 0": the level's name and the goal in their own parts, so the goal
// is a whole sentence for translating and the name is never translated.
function glTitle(g) {
  const b = document.createElement("b");
  if (g.name) {
    const name = document.createElement("span");
    name.textContent = g.name;
    name.setAttribute("data-no-i18n", "");
    b.append(name, document.createTextNode(": "));
  }
  const what = document.createElement("span");
  const n = (v) => glNum(v);
  if (g.kind === "best") what.textContent = g.target >= 100 ? "Beat it" : `${n(g.target)}% from 0`;
  else if (g.kind === "runs") what.textContent = g.target === 1 ? "1 run a day" : `${g.target} runs a day`;
  else what.textContent = g.target === 1 ? `${n(g.from)}-${n(g.to)}% once` : `${n(g.from)}-${n(g.to)}% ${g.target} times in a row`;
  b.appendChild(what);
  return b;
}

function renderGoals(d) {
  if (!d) return;
  glData = d;
  // The level pickers.
  const sel = $("gl-level");
  const sig = JSON.stringify(d.levels);
  if (sel.dataset.sig !== sig) {
    sel.dataset.sig = sig;
    const keep = sel.value;
    sel.textContent = "";
    const all = document.createElement("option");
    all.value = "";
    all.textContent = "All levels";
    all.dataset.all = "1";
    sel.appendChild(all);
    d.levels.forEach((l) => {
      const o = document.createElement("option");
      o.value = l.key;
      o.textContent = l.name;
      sel.appendChild(o);
    });
    sel.value = keep || d.playing || (d.levels[0] ? d.levels[0].key : "");
    glKindChanged();
  }

  const list = $("gl-list");
  const listSig = JSON.stringify(d.goals);
  $("gl-empty").hidden = d.goals.length > 0;
  $("gl-tools").hidden = !d.goals.some((g) => g.kind !== "runs" && g.done);
  if (list.dataset.sig === listSig) return;
  list.dataset.sig = listSig;
  list.textContent = "";
  // Not done first (closest to done on top), then finished ones.
  const order = [...d.goals].sort((a, b) => (a.done - b.done) || (b.fraction - a.fraction));
  order.forEach((g) => {
    const row = document.createElement("div");
    row.className = "gl-row" + (g.done || (g.kind === "runs" && g.reached) ? " done" : "");
    const top = document.createElement("div");
    top.className = "gl-top";
    top.appendChild(glTitle(g));
    if (g.kind !== "runs" && g.done) {
      const badge = document.createElement("span");
      badge.className = "gl-badge";
      badge.textContent = g.done_at
        ? `✓ Reached ${new Date(g.done_at * 1000).toLocaleDateString(i18nLocale(), { month: "short", day: "numeric" })}` : "✓ Reached";
      top.appendChild(badge);
    } else if (g.kind === "runs" && g.reached) {
      const badge = document.createElement("span");
      badge.className = "gl-badge";
      badge.textContent = "✓ Done today";
      top.appendChild(badge);
    }
    const x = document.createElement("button");
    x.type = "button";
    x.className = "pr-x";
    x.textContent = "×";
    x.title = "Remove this goal";
    x.setAttribute("aria-label", "Remove this goal");
    x.addEventListener("click", async () => { if (api()) renderGoals(await api().remove_goal(g.id)); });
    top.appendChild(x);
    row.appendChild(top);
    const bar = document.createElement("div");
    bar.className = "gl-bar";
    bar.setAttribute("role", "progressbar");
    bar.setAttribute("aria-valuemin", "0");
    bar.setAttribute("aria-valuemax", "100");
    bar.setAttribute("aria-valuenow", String(Math.round(g.fraction * 100)));
    const fill = document.createElement("span");
    fill.style.width = `${Math.round((g.done ? 1 : g.fraction) * 100)}%`;
    bar.appendChild(fill);
    row.appendChild(bar);
    const sub = document.createElement("div");
    sub.className = "gl-sub";
    const val = document.createElement("span");
    val.textContent = glValue(g);
    sub.appendChild(val);
    if (g.kind === "runs") {
      const streak = document.createElement("span");
      streak.textContent = g.days_in_a_row === 1 ? "1 day in a row" : `${g.days_in_a_row} days in a row`;
      sub.appendChild(streak);
    }
    if (g.kind === "streak") {
      const since = document.createElement("span");
      since.textContent = `Counting since ${new Date(g.created * 1000).toLocaleDateString(i18nLocale(), { month: "short", day: "numeric" })}`;
      sub.appendChild(since);
    }
    const left = g.done && g.kind !== "runs" ? "" : glDaysLeft(g.days_left);
    if (left) {
      const due = document.createElement("span");
      due.textContent = left;
      if (g.days_left < 0) due.className = "late";
      sub.appendChild(due);
    }
    row.appendChild(sub);
    list.appendChild(row);
  });
}

// The form changes with the kind of goal.
function glKindChanged() {
  const kind = $("gl-kind").value;
  $("gl-part").hidden = kind !== "streak";
  $("gl-full-row").hidden = kind !== "streak";
  const all = $("gl-level").querySelector("option[data-all]");
  if (all) {
    all.hidden = kind !== "runs";
    all.disabled = kind !== "runs";
    if (kind !== "runs" && $("gl-level").value === "") {
      const first = [...$("gl-level").options].find((o) => !o.dataset.all);
      if (first) $("gl-level").value = first.value;
    }
  }
  const t = { best: ["The %", "%", "80"], runs: ["Runs a day", "runs", "100"], streak: ["Times in a row", "in a row", "10"] }[kind];
  $("gl-target-label").textContent = t[0];
  $("gl-target-unit").textContent = t[1];
  $("gl-target").placeholder = t[2];
}

// The kind of goal as three picture cards over the dropdown (which they keep in step, so its own
// text, translated, is what they say).
const GL_ICONS = {
  best: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="5"/><circle cx="12" cy="12" r="1.5" fill="currentColor"/></svg>',
  runs: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><rect x="3.5" y="5" width="17" height="15" rx="2"/><path d="M3.5 10h17M8 3v4M16 3v4M8 14h2M14 14h2M8 17h2"/></svg>',
  streak: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"><path d="M12 3c1 3.5 5 5.5 5 10a5 5 0 0 1-10 0c0-2.2 1.2-3.6 2.4-4.6.2 1.6 1 2.6 2.1 3 0-3 .5-5.6.5-8.4z"/></svg>',
};
function glKindCards() {
  const box = $("gl-kinds"), sel = $("gl-kind");
  if (!box || !sel) return;
  box.replaceChildren(...[...sel.options].map((o) => {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "gl-kind-card";
    b.dataset.kind = o.value;
    b.setAttribute("role", "radio");
    b.innerHTML = GL_ICONS[o.value] || "";
    const t = document.createElement("span");
    t.textContent = o.textContent;
    b.appendChild(t);
    b.addEventListener("click", () => {
      sel.value = o.value;
      sel.dispatchEvent(new Event("change", { bubbles: true }));
      glKindCardsOn();
    });
    return b;
  }));
  glKindCardsOn();
}
function glKindCardsOn() {
  const v = $("gl-kind").value;
  document.querySelectorAll("#gl-kinds .gl-kind-card").forEach((b) => {
    b.classList.toggle("on", b.dataset.kind === v);
    b.setAttribute("aria-checked", b.dataset.kind === v ? "true" : "false");
  });
}

function goalsBind() {
  glKindCards();
  $("gl-kind").addEventListener("change", glKindCardsOn);
  $("gl-kind").addEventListener("change", glKindChanged);
  $("gl-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!api()) return;
    const kind = $("gl-kind").value;
    const goal = { kind, level: $("gl-level").value, target: $("gl-target").value.trim(), deadline: $("gl-deadline").value };
    if (kind === "streak") {
      goal.from = $("gl-from").value.trim();
      goal.to = $("gl-to").value.trim();
      goal.with_full = $("gl-full").checked;
    }
    const res = await api().add_goal(goal);
    const msg = $("gl-msg");
    if (res && res.ok) {
      msg.className = "pr-msg ok";
      msg.textContent = "Goal added.";
      ["gl-target", "gl-from", "gl-to", "gl-deadline"].forEach((id) => { $(id).value = ""; });
      setTimeout(() => { if (msg.textContent === "Goal added.") msg.textContent = ""; }, 2500);
    } else {
      msg.className = "pr-msg";
      msg.textContent = (res && res.error) || "Couldn't add that goal.";
    }
    if (res) renderGoals(res);
  });
  $("gl-clear-done").addEventListener("click", async () => { if (api()) renderGoals(await api().clear_done_goals()); });
}
