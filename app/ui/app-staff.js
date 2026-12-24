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
  if (!any && ["staff", "staffbugs"].includes(navCurrent())) showPage("overview");
  if (!any) return;
  const role = s.owner ? "Creator" : { developer: "Developer", staff: "Staff" }[state.discord_rank] || (s.developer ? "Developer" : "Staff");
  if ($("staff-role").textContent !== role) $("staff-role").textContent = role;
  const open = s.open_bugs === null || s.open_bugs === undefined ? "—" : String(s.open_bugs);
  if ($("staff-open").textContent !== open) $("staff-open").textContent = open;
  $("staff-li-dev").hidden = !s.developer;
  $("staff-li-owner").hidden = !s.owner;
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
    if (b.status) {
      const done = document.createElement("div");
      done.className = `sb-answer ${b.status}`;
      done.textContent = `${b.label}${b.reply ? `: ${b.reply}` : ""}`;
      done.dataset.noI18n = "";
      item.append(done);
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

// A Staff page opened: the bug reports, fresh (the Staff home shows how many are open).
function staffPage(page) {
  if (page === "staffbugs" || page === "staff") sbLoad();
}

function staffBind() {
  $("sb-refresh").addEventListener("click", () => { sbSig = ""; sbLoad(); });
  $("sb-all").addEventListener("change", () => { sbSig = ""; sbLoad(); });
}
