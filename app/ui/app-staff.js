// GD Quiet page script: the Staff tab (app_staff.py), by the role in the GD Quiet Discord: Staff see
// the Staff home and Bugs, the Developer role sees Developer too, the creator sees Creator tools.

let sbData = null;
let sbLoading = false;
let sbSig = "";

function renderStaff(state) {
  const s = state.staff || {};
  const any = Boolean(s.staff || s.developer || s.owner);
  $("nav-staff").closest(".nav-group").hidden = !any;
  $("nav-staff").hidden = !any;
  $("nav-staffbugs").hidden = !s.staff;
  $("nav-staffapps").hidden = !s.staff;
  $("nav-stafftests").hidden = !s.staff;
  $("nav-staffstatus").hidden = !s.status;
  $("nav-staffconsole").hidden = !s.developer;
  const page = navCurrent();
  if ((!any && page.startsWith("staff")) || (!s.status && page === "staffstatus") || (!s.developer && page === "staffconsole")) showPage("overview");
  if (!any) return;
  const role = s.owner ? "Creator" : { developer: "Developer", staff: "Staff" }[state.discord_rank] || (s.developer ? "Developer" : "Staff");
  if ($("staff-role").textContent !== role) $("staff-role").textContent = role;
  const open = s.open_bugs === null || s.open_bugs === undefined ? "—" : String(s.open_bugs);
  if ($("staff-open").textContent !== open) $("staff-open").textContent = open;
  $("staff-li-dev").hidden = !s.developer;
  $("staff-li-owner").hidden = !s.owner;
  $("staff-li-status").hidden = !s.status;
  $("staff-li-console").hidden = !s.developer;
}

function sbWhen(at) {
  return at ? new Date(at * 1000).toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" }) : "";
}

function sbRender(data) {
  if (!data) return;
  sbData = data;
  $("sb-status").textContent = data.message || (data.bugs && !data.bugs.length ? ($("sb-all").checked ? "No bug reports yet." : "No open bug reports. Nice!") : "");
  // (Not redrawn while you're writing an answer.)
  const box = $("sb-list");
  if (box.contains(document.activeElement) && ["TEXTAREA", "SELECT"].includes(document.activeElement.tagName)) return;
  const sig = JSON.stringify(data.bugs || []);
  if (sig === sbSig) return;
  sbSig = sig;
  const answers = data.answers || [];
  box.replaceChildren(...(data.bugs || []).map((b) => {
    const item = document.createElement("div");
    item.className = "sb-item" + (b.status ? " answered" : "");
    const head = document.createElement("div");
    head.className = "sb-head";
    const title = document.createElement("b");
    title.textContent = b.summary;
    title.dataset.noI18n = "";
    const meta = document.createElement("span");
    meta.className = "sb-meta";
    meta.textContent = [b.version && `GD Quiet ${b.version}`, b.often, sbWhen(b.at), b.signed_in ? "signed in (gets a DM)" : "", `#${b.short}`].filter(Boolean).join(" · ");
    head.append(title, meta);
    item.append(head);
    for (const [label, text] of [["What happened", b.details], ["Steps", b.steps]]) {
      if (!text) continue;
      const row = document.createElement("div");
      row.className = "sb-text";
      const k = document.createElement("span");
      k.className = "sb-k";
      k.textContent = label;
      const v = document.createElement("span");
      v.textContent = text;
      v.dataset.noI18n = "";
      row.append(k, v);
      item.append(row);
    }
    // The conversation: the staff's answers and the player's (the newest staff answer alone for old reports).
    const talk = (b.messages || []).length ? b.messages : (b.status ? [{ who: "staff", label: b.label, text: b.reply }] : []);
    for (const m of talk) {
      const row = document.createElement("div");
      row.className = m.who === "player" ? "sb-answer player" : `sb-answer ${b.status}`;
      row.textContent = m.who === "player" ? `The player: ${m.text}` : `${m.label}${m.text ? `: ${m.text}` : ""}`;
      row.dataset.noI18n = "";
      item.append(row);
    }
    // Answering (again, for one already answered).
    const form = document.createElement("div");
    form.className = "sb-form";
    const pick = document.createElement("select");
    pick.className = "inp";
    pick.setAttribute("aria-label", "Your answer");
    answers.forEach((a) => {
      const o = document.createElement("option");
      o.value = a.id;
      o.textContent = a.label;
      pick.append(o);
    });
    const text = document.createElement("textarea");
    text.className = "inp";
    text.rows = 2;
    text.maxLength = 800;
    text.setAttribute("aria-label", "Your answer (the player sees it)");
    const hint = () => {
      const a = answers.find((x) => x.id === pick.value);
      text.placeholder = a ? `${a.hint}${a.id === "fixed" ? " (optional)" : ""}` : "";
    };
    pick.addEventListener("change", hint);
    hint();
    const send = document.createElement("button");
    send.type = "button";
    send.className = "btn primary sm";
    send.textContent = b.status ? "Answer again" : "Answer";
    send.addEventListener("click", async () => {
      if (!api() || send.disabled) return;
      send.disabled = true;
      try {
        const res = await api().staff_bug_answer(b.id, pick.value, text.value.trim());
        $("sb-status").textContent = res.message;
        if (res.ok) {
          text.value = "";
          text.blur();
          sbSig = "";
          await sbLoad();
          $("sb-status").textContent = res.message;
        }
      } catch (_) {
        $("sb-status").textContent = "Couldn't send it. Try again in a minute.";
      } finally {
        send.disabled = false;
      }
    });
    form.append(pick, text, send);
    item.append(form);
    return item;
  }));
}

async function sbLoad() {
  if (sbLoading || !api() || !api().staff_bugs) return;
  sbLoading = true;
  $("sb-refresh").disabled = true;
  try {
    sbRender(await api().staff_bugs($("sb-all").checked));
  } catch (_) {
    $("sb-status").textContent = "Couldn't load the bug reports. Try again in a minute.";
  } finally {
    sbLoading = false;
    $("sb-refresh").disabled = false;
  }
}

// ---- Applications ----

let saSig = "";

function staffEl(tag, cls, text) {
  const el = document.createElement(tag);
  if (cls) el.className = cls;
  if (text !== undefined) el.textContent = text;
  return el;
}

async function saLoad() {
  if (!api() || !api().staff_applications) return;
  $("sa-refresh").disabled = true;
  try {
    saRender(await api().staff_applications($("sa-all").checked));
  } catch (_) {
    $("sa-status").textContent = "Couldn't load the applications. Try again in a minute.";
  } finally {
    $("sa-refresh").disabled = false;
  }
}

function saRender(data) {
  $("sa-status").textContent = data.message || (data.apps && !data.apps.length ? "No applications waiting." : "");
  const sig = JSON.stringify(data.apps || []);
  if (sig === saSig) return;
  saSig = sig;
  $("sa-list").replaceChildren(...(data.apps || []).map((a) => {
    const item = staffEl("div", "sb-item" + (a.status !== "pending" ? " answered" : ""));
    const head = staffEl("div", "sb-head");
    const who = staffEl("b", "", `${a.name}: ${a.title}`);
    who.dataset.noI18n = "";
    head.append(who, staffEl("span", "sb-meta", [sbWhen(a.at), a.status !== "pending" ? a.status : ""].filter(Boolean).join(" · ")));
    item.append(head);
    for (const q of a.answers || []) {
      const row = staffEl("div", "sb-text");
      const v = staffEl("span", "", q.text);
      v.dataset.noI18n = "";
      row.append(staffEl("span", "sb-k", q.label), v);
      item.append(row);
    }
    if (a.status === "pending") {
      const form = staffEl("div", "row-btns");
      if (!a.can_decide) {
        form.append(staffEl("span", "sub-desc", a.kind === "staff" ? "Only an Administrator decides Staff applications." : "You can't decide this one."));
      } else {
        for (const [label, approve, cls] of [["Approve", true, "btn primary sm"], ["Deny", false, "btn ghost sm"]]) {
          const btn = staffEl("button", cls, label);
          btn.type = "button";
          btn.addEventListener("click", async () => {
            if (btn.dataset.sure !== "1") {   // (asked twice: the first click only asks)
              btn.dataset.sure = "1";
              btn.textContent = `${label}? Click again`;
              setTimeout(() => { btn.dataset.sure = ""; btn.textContent = label; }, 4000);
              return;
            }
            btn.disabled = true;
            const res = await api().staff_decide(a.id, approve);
            $("sa-status").textContent = res.message;
            if (res.ok) { saSig = ""; await saLoad(); $("sa-status").textContent = res.message; }
            btn.disabled = false;
          });
          form.append(btn);
        }
      }
      item.append(form);
    }
    return item;
  }));
}

// ---- Beta testing ----

async function stLoad() {
  if (!api() || !api().staff_tests) return;
  const data = await api().staff_tests();
  $("st-status").textContent = data.message || "";
  $("st-list").replaceChildren(...(data.addons || []).map((a) => {
    const item = staffEl("div", "sb-item");
    const head = staffEl("div", "sb-head");
    const name = staffEl("b", "", `${a.name} ${a.version}`);
    name.dataset.noI18n = "";
    head.append(name, staffEl("span", "sb-meta", a.reason));
    item.append(head);
    const nums = staffEl("div", "st-nums");
    nums.append(staffEl("span", a.works >= a.tests_needed ? "ok" : "", `Works on testers' PCs: ${a.works} of ${a.tests_needed}`),
                staffEl("span", a.broken ? "bad" : "", `Doesn't work: ${a.broken}`),
                staffEl("span", a.confidence >= a.confidence_needed ? "ok" : "", `Staff confidence: ${a.confidence} of ${a.confidence_needed}`));
    item.append(nums);
    const steps = staffEl("div", "st-steps");
    (a.steps || []).forEach((step) => steps.append(staffEl("span", step.done ? "done" : "", `${step.done ? "✓ " : ""}${step.label || step.name || ""}`)));
    item.append(steps);
    return item;
  }));
}

// ---- Status page (Developer) ----

const SS_LOOK = { INVESTIGATING: "Investigating", IDENTIFIED: "Cause found", MONITORING: "Fix released, watching", RESOLVED: "Resolved" };

async function ssLoad() {
  if (!api() || !api().staff_status) return;
  $("ss-refresh").disabled = true;
  try {
    ssRender(await api().staff_status());
  } finally {
    $("ss-refresh").disabled = false;
  }
}

function ssRender(data) {
  $("ss-status").textContent = data.message || (data.ok && data.configured === false ? "The status page isn't connected to GD Quiet's helper." : "");
  const parts = data.components || [];
  if (!$("ss-parts").dataset.filled && parts.length) {
    $("ss-parts").dataset.filled = "1";
    $("ss-parts").replaceChildren(...parts.map((c) => {
      const label = staffEl("label", "dc-check");
      const box = staffEl("input");
      box.type = "checkbox";
      box.dataset.ssPart = c.id;
      const name = staffEl("span", "", c.name);
      name.dataset.noI18n = "";
      label.append(box, name);
      return label;
    }));
  }
  const open = (data.incidents || []).filter((i) => !i.resolved && i.status !== "RESOLVED");
  if (data.ok && !open.length && !data.message) $("ss-status").textContent = "Nothing open: everything's fine.";
  $("ss-list").replaceChildren(...open.map((i) => {
    const item = staffEl("div", "sb-item");
    const head = staffEl("div", "sb-head");
    const name = staffEl("b", "", i.name);
    name.dataset.noI18n = "";
    head.append(name, staffEl("span", "sb-meta", SS_LOOK[i.status] || i.status));
    item.append(head);
    const last = (i.updates || [])[0];
    if (last && last.message) {
      const msg = staffEl("div", "sb-answer", last.message);
      msg.dataset.noI18n = "";
      item.append(msg);
    }
    const form = staffEl("div", "sb-form");
    const pick = staffEl("select", "inp");
    pick.setAttribute("aria-label", "New status");
    ["IDENTIFIED", "MONITORING", "RESOLVED", "INVESTIGATING"].forEach((st) => { const o = staffEl("option", "", SS_LOOK[st]); o.value = st; pick.append(o); });
    const text = staffEl("textarea", "inp");
    text.rows = 2;
    // (An update keeps each part's status as it is; Resolved puts them back to working.)
    text.placeholder = "What changed (when it's fixed: the version to update to)";
    text.setAttribute("aria-label", "Update for players");
    const send = staffEl("button", "btn primary sm", "Post update");
    send.type = "button";
    send.addEventListener("click", async () => {
      send.disabled = true;
      const res = await api().staff_incident({ id: i.id, status: pick.value, message: text.value.trim(), components: i.components || [],
                                               impact: pick.value === "RESOLVED" ? "OPERATIONAL" : "DEGRADEDPERFORMANCE" });
      $("ss-status").textContent = res.message;
      if (res.ok) await ssLoad();
      send.disabled = false;
    });
    form.append(pick, text, send);
    item.append(form);
    return item;
  }));
}

async function ssPost() {
  const parts = [...document.querySelectorAll("[data-ss-part]:checked")].map((b) => b.dataset.ssPart);
  const res = await api().staff_incident({ name: $("ss-name").value.trim(), message: $("ss-message").value.trim(), status: "INVESTIGATING",
                                           impact: $("ss-impact").value, components: parts, notify: $("ss-notify").checked });
  $("ss-status").textContent = res.message;
  if (res.ok) {
    $("ss-name").value = "";
    $("ss-message").value = "";
    $("ss-notify").checked = false;
    document.querySelectorAll("[data-ss-part]").forEach((b) => { b.checked = false; });
    await ssLoad();
  }
}

// A Staff page opened: its data, fresh (the Staff home shows how many bug reports are open).
function staffPage(page) {
  if (page === "staffbugs" || page === "staff") sbLoad();
  if (page === "staffapps") saLoad();
  if (page === "stafftests") stLoad();
  if (page === "staffstatus") ssLoad();
}

function staffBind() {
  $("sb-refresh").addEventListener("click", () => { sbSig = ""; sbLoad(); });
  $("sb-all").addEventListener("change", () => { sbSig = ""; sbLoad(); });
  $("sa-refresh").addEventListener("click", () => { saSig = ""; saLoad(); });
  $("sa-all").addEventListener("change", () => { saSig = ""; saLoad(); });
  $("st-refresh").addEventListener("click", stLoad);
  $("ss-refresh").addEventListener("click", ssLoad);
  $("ss-post").addEventListener("click", ssPost);
}
