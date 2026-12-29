// GD Quiet page script: the inbox, the envelope at the top of every tab (app_friends.py): friends' messages,
// friend requests to answer, and the reminders and goals that came from Discord. Opening it reads them: the number
// is gone then, and what was new stays marked until it's closed.

const INBOX = { open: false, all: false, sig: "", fresh: new Set(), last: null, busy: false };
const INBOX_FEW = 4;   // (the rest: See all)
const INBOX_ICONS = {
  message: '<rect x="3" y="5" width="18" height="14" rx="1.5"/><path d="M3.5 6.5 12 13l8.5-6.5"/>',
  request: '<circle cx="12" cy="8" r="4"/><path d="M4.5 20c.8-4 3.7-6 7.5-6s6.7 2 7.5 6"/>',
  remind: '<circle cx="12" cy="12" r="8.5"/><path d="M12 7v5l3.5 2"/>',
  goal: '<path d="M5 21V4h13l-3 4.5 3 4.5H5"/>',
};
const inboxKey = (m) => `${m.kind}|${m.at}|${m.text}`;

function inboxState(state) {
  const [count, sig] = state.inbox || [0, ""], n = $("inbox-n"), say = count > 9 ? "9+" : String(count);
  n.hidden = !count;
  if (n.textContent !== say) n.textContent = say;
  const label = count ? t("Inbox: {0} new").replace("{0}", String(count)) : t("Inbox");
  if ($("inbox-btn").getAttribute("aria-label") !== label) $("inbox-btn").setAttribute("aria-label", label);
  if (INBOX.open && sig !== INBOX.sig) {   // (something came in while it's open)
    INBOX.sig = sig;
    inboxLoad();
  }
}

// "2 min ago", "yesterday", in the language picked.
function inboxWhen(at) {
  const s = Math.max(0, Date.now() / 1000 - at), day = (d) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
  const say = new Intl.RelativeTimeFormat(i18nLocale(), { numeric: "auto", style: "short" });
  if (s < 60) return say.format(0, "second");
  if (s < 3600) return say.format(-Math.floor(s / 60), "minute");
  const days = Math.round((day(new Date()) - day(new Date(at * 1000))) / 86400000);
  if (!days) return say.format(-Math.floor(s / 3600), "hour");
  return days < 7 ? say.format(-days, "day") : new Date(at * 1000).toLocaleDateString(i18nLocale(), { month: "short", day: "numeric" });
}

async function inboxLoad() {
  if (!api() || !api().get_inbox) return;
  try {
    const view = await api().get_inbox(true);
    if (!INBOX.open || !view) return;
    view.items.filter((m) => m.new).forEach((m) => INBOX.fresh.add(inboxKey(m)));
    inboxRender(view);
  } catch (_) {}
}

function inboxRow(kind, title, text, at, fresh) {
  const row = document.createElement("div"), what = document.createElement("div"), b = document.createElement("b"), p = document.createElement("p");
  row.className = "inbox-row" + (fresh ? " new" : "");
  row.innerHTML = `<svg viewBox="0 0 24 24" aria-hidden="true">${INBOX_ICONS[kind] || INBOX_ICONS.message}</svg>`;
  what.className = "inbox-what";
  b.textContent = title;
  p.textContent = text;
  what.append(b, p);
  row.append(what);
  if (at) {
    const when = document.createElement("time");
    when.dataset.noI18n = "";
    when.textContent = inboxWhen(at);
    when.title = new Date(at * 1000).toLocaleString(i18nLocale());
    row.append(when);
  }
  return row;
}

function inboxRender(view) {
  INBOX.last = view;
  const rows = view.requests.map((f) => {
    const row = inboxRow("request", f.name || "?", "Wants to be friends", 0, true), acts = document.createElement("div");
    row.querySelector("b").dataset.noI18n = "";
    acts.className = "inbox-acts";
    [["accept", "Accept", "primary"], ["decline", "Decline", "ghost"]].forEach(([act, label, look]) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = `btn ${look} sm`;
      btn.textContent = label;
      btn.disabled = INBOX.busy;
      btn.addEventListener("click", () => inboxAnswer(act, f.id));
      acts.append(btn);
    });
    row.querySelector(".inbox-what").append(acts);
    return row;
  });
  const items = INBOX.all ? view.items : view.items.slice(0, Math.max(1, INBOX_FEW - rows.length));
  items.forEach((m) => {
    const row = inboxRow(m.kind, m.kind === "remind" ? "Reminder" : m.kind === "goal" ? "Goal added" : m.name || "?", m.text, m.at, INBOX.fresh.has(inboxKey(m)));
    if (m.kind === "message") row.querySelector("b").dataset.noI18n = "";
    row.querySelector("p").dataset.noI18n = "";
    rows.push(row);
  });
  $("inbox-list").replaceChildren(...rows);
  $("inbox-clear").hidden = !view.items.length;
  $("inbox-none").hidden = rows.length > 0;
  $("inbox-none").textContent = view.signed_in ? "Nothing yet. Friends in the GD Quiet Discord can write to you with /message, and your reminders come here too."
    : "Nothing yet. Sign in with Discord to get messages from friends here.";
  INBOX.rest = view.items.length > items.length;
  $("inbox-more").textContent = INBOX.rest ? "See all" : "Open Friends";
}

async function inboxAnswer(act, id) {
  if (INBOX.busy) return;
  INBOX.busy = true;
  inboxRender(INBOX.last);
  try { renderFriends(await api().friend_act(act, id)); } catch (_) {}
  INBOX.busy = false;
  await inboxLoad();
}

function inboxOpen(on) {
  if (on === INBOX.open) return;
  Object.assign(INBOX, { open: on, all: false, sig: latestState && latestState.inbox ? latestState.inbox[1] : "" });
  INBOX.fresh.clear();
  $("inbox-btn").setAttribute("aria-expanded", String(on));
  if (!on) { $("inbox").hidden = true; return; }
  inboxRender(INBOX.last || { signed_in: true, requests: [], items: [] });
  $("inbox").hidden = false;
  $("inbox").focus();
  $("inbox-n").hidden = true;
  inboxLoad();
}

function inboxBind() {
  $("inbox-btn").addEventListener("click", () => inboxOpen(!INBOX.open));
  $("inbox-clear").addEventListener("click", async () => {
    if (!api()) return;
    try { inboxRender(await api().clear_inbox()); } catch (_) {}
  });
  $("inbox-more").addEventListener("click", () => {
    if (INBOX.rest) {
      INBOX.all = true;
      inboxRender(INBOX.last);
      return;
    }
    inboxOpen(false);
    showPage("settings");
    $("friends-group").scrollIntoView({ block: "start" });
  });
  document.addEventListener("pointerdown", (e) => { if (INBOX.open && !e.target.closest("#inbox,#inbox-btn")) inboxOpen(false); });
  document.addEventListener("keydown", (e) => {
    if (e.key !== "Escape" || !INBOX.open) return;
    inboxOpen(false);
    $("inbox-btn").focus();
  });
}
