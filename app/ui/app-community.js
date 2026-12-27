// GD Quiet page script: the GD Quiet Discord linked further (app_discord_link.py): your roles on the
// account card, the weekly challenge on the Overview, and Ask for help / Suggest something on the
// Report a bug page (your questions with their answers, and answering back).

let helpSig = "";
let chalSig = "";
let helpBusy = false;
let suggestBusy = false;
let suggestTagsLoaded = false;

function renderCommunity(state) {
  // Your roles in the GD Quiet Discord (Settings > Discord account).
  const roles = state.discord_member === true ? (state.discord_roles || []) : [];
  $("acct-dc-roles").hidden = !roles.length;
  const rolesText = roles.join(" · ");
  if ($("acct-dc-role-list").textContent !== rolesText) $("acct-dc-role-list").textContent = rolesText;
  // Boosting: the thank-you. The perks given without boosting: what they are.
  $("acct-boost").hidden = !(state.discord_booster || state.discord_gifted);
  const boostText = state.discord_booster ? "" : "You have the booster perks, a gift from the GD Quiet team: copies of your Geometry Dash save online (the Save backup add-on), and the Booster theme (Settings › Look).";
  const boostEl = $("acct-boost");
  if (!boostEl.dataset.thanks) boostEl.dataset.thanks = boostEl.textContent;
  const want = boostText || boostEl.dataset.thanks;
  if (boostEl.textContent !== want) boostEl.textContent = want;
  renderChecklist(state);
  // A supporter's /profile card colour (the profile_color perk).
  const cardOk = (state.discord_perks || []).includes("profile_color");
  $("set-profile-color-row").hidden = !cardOk;
  const card = /^#[0-9a-f]{6}$/i.test(String((state.cfg || {}).profile_color || "")) ? state.cfg.profile_color : "#5bc0d8";
  if (document.activeElement !== $("set-profile-color")) $("set-profile-color").value = card;
  renderChallenge(state.challenge || null);
  const help = state.help || {};
  const signedIn = Boolean(help.signed_in);
  $("help-signin").hidden = signedIn;
  $("help-form").hidden = !signedIn;
  $("suggest-signin").hidden = signedIn;
  $("suggest-form").hidden = !signedIn;
  renderHelpList(signedIn ? help.threads || [] : []);
}

// ---- the Discord checklist (Settings) ----

let checkSig = "";

function renderChecklist(state) {
  const cfg = state.cfg || {};
  const acct = state.account || {};
  const signedIn = acct.status === "signed_in";
  const member = state.discord_member === true;
  const roles = state.discord_roles || [];
  const items = [
    { done: signedIn, text: "Signed in with Discord", act: signedIn ? null : ["Sign in", () => $("acct-signin-btn").click()] },
    { done: member, text: "In the GD Quiet Discord", act: member || !signedIn ? null : ["Join", () => api() && api().open_url(state.discord_invite)] },
    { done: roles.includes("GD Quiet User"), text: "The GD Quiet User role", note: member && !roles.includes("GD Quiet User") ? "Given within a minute or two" : "" },
    { done: Boolean(cfg.discord_demon_role), text: "My demon role from my levels", key: "discord_demon_role" },
    { done: Boolean(cfg.challenge_join), text: "Weekly challenge", key: "challenge_join" },
    { done: Boolean(cfg.discord_dm_addons || cfg.discord_dm_races || cfg.discord_dm_help || cfg.discord_dm_challenge || cfg.discord_dm_updates || cfg.discord_dm_news),
      text: "DMs from the bot", key: "discord_dm_updates" },
    { done: Boolean(cfg.share_completions), text: "Share completions", key: "share_completions" },
  ];
  const sig = JSON.stringify(items.map((i) => [i.done, i.text, i.note, Boolean(i.act), signedIn, member]));
  if (sig === checkSig) return;
  checkSig = sig;
  $("dc-checklist").replaceChildren(...items.map((i) => {
    const row = document.createElement("div");
    row.className = "dc-check-row" + (i.done ? " done" : "");
    const mark = document.createElement("span");
    mark.className = "dc-mark";
    mark.textContent = i.done ? "✓" : "";
    const text = document.createElement("span");
    text.className = "dc-check-text";
    text.textContent = i.text;
    row.append(mark, text);
    if (i.note) {
      const note = document.createElement("span");
      note.className = "sub-desc";
      note.textContent = i.note;
      row.append(note);
    }
    let act = i.act;
    if (!i.done && i.key && signedIn) act = ["Turn on", async () => { await mutate((a) => a.set_setting(i.key, true)); flashSaved(); }];
    if (!i.done && act) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "btn ghost sm";
      btn.textContent = act[0];
      btn.addEventListener("click", act[1]);
      row.append(btn);
    }
    return row;
  }));
}

// ---- the weekly challenge (Overview) ----

function chalUntil(at) {
  const s = Math.max(0, Math.round(at - Date.now() / 1000));
  const d = Math.floor(s / 86400), h = Math.floor((s % 86400) / 3600), m = Math.floor((s % 3600) / 60);
  if (d) return `${d}d ${h}h`;
  if (h) return `${h}h ${m}m`;
  return `${Math.max(1, m)}m`;
}

function chalPct(n) {
  return n >= 100 ? "beaten" : `${Math.floor(Number(n) * 100) / 100}%`;
}

function renderChallenge(c) {
  $("chal-group").hidden = !c;
  if (!c) return;
  const ends = c.over ? "Over" : `Ends in ${chalUntil(c.ends_at)}`;
  if ($("chal-ends").textContent !== ends) $("chal-ends").textContent = ends;
  const sig = JSON.stringify([c.level, c.level_id, c.over, c.standings, c.mine, c.have_level, c.joined, c.signed_in]);
  if (sig === chalSig) return;
  chalSig = sig;
  $("chal-level").textContent = c.level;
  $("chal-id").textContent = c.level_id ? `ID ${c.level_id}` : "";
  let you;
  if (c.mine && (c.mine.best > 0 || c.mine.attempts > 0)) {
    you = `You, since it started: ${chalPct(c.mine.best)} · ${c.mine.attempts.toLocaleString()} attempts`;
  } else if (!c.have_level) {
    you = "Play it once so it's on your Levels tab: your runs on it count from when the challenge started.";
  } else {
    you = "No runs on it since it started yet.";
  }
  $("chal-you").textContent = you;
  $("chal-list").replaceChildren(...(c.standings || []).slice(0, 5).map((s) => {
    const li = document.createElement("li");
    li.className = s.you ? "you" : "";
    const name = document.createElement("b");
    name.textContent = s.name;
    name.dataset.noI18n = "";
    const nums = document.createElement("span");
    nums.textContent = `${chalPct(s.best)} · ${Number(s.attempts || 0).toLocaleString()} attempts`;
    li.append(name, nums);
    return li;
  }));
  let note;
  if (c.over) note = "The final standings. A new challenge comes soon.";
  else if (!c.signed_in) note = "To go on the standings: sign in with Discord, then turn on Weekly challenge (Settings › Discord & levels).";
  else if (!c.joined) note = "To go on the standings, turn on Weekly challenge (Settings › Discord & levels).";
  else note = "You're on the standings: your runs on it count until it ends. /challenge in the GD Quiet Discord shows them too.";
  $("chal-note").textContent = note;
}

// ---- Ask for help ----

function helpStatus(text) {
  $("help-status").textContent = text || "";
}

function renderHelpList(threads) {
  const box = $("help-list");
  // (Not rebuilt while you're typing an answer in it.)
  if (box.contains(document.activeElement) && document.activeElement.tagName === "INPUT") return;
  const sig = JSON.stringify(threads);
  if (sig === helpSig) return;
  helpSig = sig;
  box.replaceChildren(...threads.map((t) => {
    const item = document.createElement("div");
    item.className = "help-item";
    const head = document.createElement("div");
    head.className = "help-item-head";
    const title = document.createElement("b");
    title.textContent = t.title;
    head.append(title);
    if (t.url && !t.gone) {
      const open = document.createElement("button");
      open.type = "button";
      open.className = "link-btn";
      open.textContent = "Open in Discord";
      open.addEventListener("click", () => api() && api().open_url(t.url));
      head.append(open);
    }
    item.append(head);
    const answers = t.answers || [];
    if (t.gone) {
      const gone = document.createElement("div");
      gone.className = "sub-desc";
      gone.textContent = "This question was closed in the GD Quiet Discord.";
      item.append(gone);
      return item;
    }
    if (t.solved) {
      const solved = document.createElement("div");
      solved.className = "help-solved";
      solved.textContent = "Answered: you marked this solved.";
      item.append(solved);
    }
    if (!answers.length) {
      const none = document.createElement("div");
      none.className = "sub-desc";
      none.textContent = "No answers yet. They show up here (and as a notification).";
      item.append(none);
    }
    for (const a of answers) {
      const row = document.createElement("div");
      row.className = "help-ans" + (a.you ? " you" : "");
      const who = document.createElement("span");
      who.className = "help-who";
      who.textContent = a.you ? "You" : a.name || "Someone";
      const text = document.createElement("span");
      text.className = "help-text";
      text.textContent = a.text;
      row.append(who, text);
      item.append(row);
    }
    const form = document.createElement("div");
    form.className = "dc-row";
    const input = document.createElement("input");
    input.className = "inp";
    input.maxLength = 1500;
    input.placeholder = "Answer back";
    input.setAttribute("aria-label", "Answer back");
    const send = document.createElement("button");
    send.type = "button";
    send.className = "btn ghost sm";
    send.textContent = "Send";
    const go = async () => {
      const text = input.value.trim();
      if (!text || !api() || send.disabled) return;
      send.disabled = true;
      try {
        const res = await api().help_answer(t.id, text);
        helpStatus(res.message);
        if (res.ok) {
          input.value = "";
          input.blur();
          helpSig = "";
          renderHelpList((res.help && res.help.threads) || []);
        }
      } catch (_) {
        helpStatus("Couldn't send it. Try again in a minute.");
      } finally {
        send.disabled = false;
      }
    };
    send.addEventListener("click", go);
    input.addEventListener("keydown", (e) => { if (e.key === "Enter") go(); });
    form.append(input, send);
    // "This answered it": tagged Solved and closed in the GD Quiet Discord.
    if (!t.solved && answers.some((a) => !a.you)) {
      const solved = document.createElement("button");
      solved.type = "button";
      solved.className = "btn ghost sm";
      solved.textContent = "This answered it";
      solved.addEventListener("click", async () => {
        if (!api() || solved.disabled) return;
        solved.disabled = true;
        try {
          const res = await api().help_solved(t.id);
          helpStatus(res.message);
          if (res.ok) { helpSig = ""; renderHelpList((res.help && res.help.threads) || []); }
        } catch (_) {
          helpStatus("Couldn't send it. Try again in a minute.");
        } finally {
          solved.disabled = false;
        }
      });
      form.append(solved);
    }
    item.append(form);
    return item;
  }));
}

async function helpSend() {
  if (helpBusy || !api() || !api().help_ask) return;
  const title = $("help-title").value.trim(), text = $("help-text").value.trim();
  if (title.length < 4 || text.length < 10) {
    helpStatus("Say what's wrong in a few words, and a bit more below.");
    return;
  }
  helpBusy = true;
  $("help-send").disabled = true;
  helpStatus("Sending...");
  try {
    const res = await api().help_ask(title, text, $("help-info").checked);
    helpStatus(res.message);
    if (res.ok) {
      $("help-title").value = "";
      $("help-text").value = "";
    }
    if (res.help) renderHelpList(res.help.threads || []);
  } catch (_) {
    helpStatus("Couldn't send it. Try again in a minute.");
  } finally {
    helpBusy = false;
    $("help-send").disabled = false;
  }
}

// ---- Suggest something ----

async function suggestLoadTags() {
  if (suggestTagsLoaded || !api() || !api().suggest_tags) return;
  try {
    const tags = (await api().suggest_tags()) || [];
    if (!tags.length) return;
    suggestTagsLoaded = true;
    const pick = document.createElement("option");
    pick.value = "";
    pick.textContent = "Any kind";
    $("suggest-tag").replaceChildren(pick, ...tags.map((t) => {
      const o = document.createElement("option");
      o.value = t.id;
      o.textContent = t.name;
      o.dataset.noI18n = "";
      return o;
    }));
    $("suggest-tag-wrap").hidden = false;
  } catch (_) { /* (no tags: posted without one) */ }
}

async function suggestSend() {
  if (suggestBusy || !api() || !api().suggest_send) return;
  const title = $("suggest-title").value.trim(), text = $("suggest-text").value.trim();
  const status = $("suggest-status");
  if (title.length < 4 || text.length < 10) {
    status.textContent = "Give it a short name, and say a bit more about it below.";
    return;
  }
  suggestBusy = true;
  $("suggest-send").disabled = true;
  status.textContent = "Sending...";
  try {
    const res = await api().suggest_send(title, text, $("suggest-tag").value || "");
    status.textContent = res.message;
    if (res.ok) {
      $("suggest-title").value = "";
      $("suggest-text").value = "";
    }
  } catch (_) {
    status.textContent = "Couldn't send it. Try again in a minute.";
  } finally {
    suggestBusy = false;
    $("suggest-send").disabled = false;
  }
}

// ---- Your bug reports (Report a bug page): the staff's answers, and answering back ----

let bugMineSig = "";

function renderBugMine(reports) {
  const box = $("bug-mine");
  if (box.contains(document.activeElement) && document.activeElement.tagName === "INPUT") return;
  const sig = JSON.stringify(reports);
  if (sig === bugMineSig) return;
  bugMineSig = sig;
  box.replaceChildren(...reports.map((r) => {
    const item = document.createElement("div");
    item.className = "help-item";
    const head = document.createElement("div");
    head.className = "help-item-head";
    const title = document.createElement("b");
    title.textContent = r.summary;
    title.dataset.noI18n = "";
    const when = document.createElement("span");
    when.className = "sub-desc";
    when.textContent = r.answered ? r.label : "Waiting for an answer";
    head.append(title, when);
    item.append(head);
    // (A report answered before conversations were kept has only the staff's latest answer.)
    const talk = (r.messages || []).length ? r.messages : (r.answered ? [{ who: "staff", label: r.label, text: r.reply }] : []);
    for (const m of talk) {
      const row = document.createElement("div");
      row.className = "help-ans" + (m.who === "player" ? " you" : "");
      const who = document.createElement("span");
      who.className = "help-who";
      who.textContent = m.who === "player" ? "You" : `Staff · ${m.label}`;
      const text = document.createElement("span");
      text.className = "help-text";
      text.textContent = m.text || "";
      text.dataset.noI18n = "";
      row.append(who, text);
      if (m.text || m.who !== "player") item.append(row);
    }
    if (r.answered) {
      const form = document.createElement("div");
      form.className = "dc-row";
      const input = document.createElement("input");
      input.className = "inp";
      input.maxLength = 1500;
      input.placeholder = "Answer the staff";
      input.setAttribute("aria-label", "Answer the staff");
      const send = document.createElement("button");
      send.type = "button";
      send.className = "btn ghost sm";
      send.textContent = "Send";
      const go = async () => {
        const text = input.value.trim();
        if (!text || !api() || send.disabled) return;
        send.disabled = true;
        try {
          const res = await api().bug_answer_back(r.ref, text);
          $("report-status").textContent = res.message;
          if (res.ok) { input.value = ""; input.blur(); bugMineSig = ""; renderBugMine(res.reports || []); }
        } catch (_) {
          $("report-status").textContent = "Couldn't send it. Try again in a minute.";
        } finally {
          send.disabled = false;
        }
      };
      send.addEventListener("click", go);
      input.addEventListener("keydown", (e) => { if (e.key === "Enter") go(); });
      form.append(input, send);
      item.append(form);
    }
    return item;
  }));
}

// The Report a bug page opened: fresh answers (to your questions and bug reports), and the suggestion tags.
async function communityPage() {
  suggestLoadTags();
  if (api() && api().bug_reports) api().bug_reports().then((d) => renderBugMine((d && d.reports) || [])).catch(() => {});
  if (!api() || !api().help_refresh) return;
  try {
    const help = await api().help_refresh();
    if (help && help.signed_in) renderHelpList(help.threads || []);
  } catch (_) { /* (shown at the next refresh) */ }
}

// ---- History (Backup page): a supporter's levels and settings to go back to ----

async function historyLoad() {
  if (!api() || !api().history_list) return;
  let data;
  try { data = await api().history_list(); } catch (_) { return; }
  $("hist-status").textContent = data.message || (data.allowed ? "" : "Boost the GD Quiet Discord to keep a history of your levels and settings.");
  $("hist-cols").hidden = !data.allowed && !(data.levels || []).length && !(data.settings || []).length;
  for (const kind of ["levels", "settings"]) {
    $(`hist-${kind}`).replaceChildren(...((data[kind] || []).length ? data[kind].map((it) => {
      const when = new Date(it.at * 1000).toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
      const row = addonRow(when, it.app_version ? `GD Quiet ${it.app_version}` : "", "Go back", { histKind: kind, histId: it.id });
      return row;
    }) : [hrEl("p", "Nothing kept yet. The first one comes within a day.", "sub-desc ad-none")]));
  }
}

function communityBind() {
  $("set-profile-color").addEventListener("change", async () => { await mutate((a) => a.set_setting("profile_color", $("set-profile-color").value)); flashSaved(); });
  $("set-profile-color-reset").addEventListener("click", async () => { await mutate((a) => a.set_setting("profile_color", "")); flashSaved(); });
  $("hist-cols").addEventListener("click", async (e) => {
    const btn = e.target.closest("[data-hist-id]");
    if (!btn || !api()) return;
    if (btn.dataset.sure !== "1") {   // (asked twice: the first click only asks)
      btn.dataset.sure = "1";
      btn.textContent = "Sure? Click again";
      setTimeout(() => { btn.dataset.sure = ""; btn.textContent = "Go back"; }, 4000);
      return;
    }
    btn.disabled = true;
    const res = await api().history_restore(btn.dataset.histKind, btn.dataset.histId);
    $("hist-status").textContent = res.message;
    btn.disabled = false;
  });
  $("help-send").addEventListener("click", helpSend);
  $("suggest-send").addEventListener("click", suggestSend);
}
