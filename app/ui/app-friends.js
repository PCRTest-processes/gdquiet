// GD Quiet page script: Settings > Friends (app_friends.py): requests to answer, who your friends in the
// GD Quiet Discord are, and the last messages they sent. Asking and writing happen in Discord.

let friendTimer = 0;
let friendSig = "";
let friendBusy = false;
let friendSure = "";   // (what a second click is needed for: "block:123")

async function friendsLoop() {
  clearTimeout(friendTimer);
  if (!$("view-settings").classList.contains("on")) return;
  if (!pageHidden() && !friendBusy && api() && api().get_friends) {
    try { renderFriends(await api().get_friends()); } catch (_) {}
  }
  friendTimer = setTimeout(friendsLoop, 45000);
}

async function friendDo(act, id) {
  const sure = `${act}:${id}`;
  if ((act === "remove" || act === "block") && friendSure !== sure) {
    friendSure = sure;
    friendSig = "";
    renderFriends(friendDo.last);
    setTimeout(() => { if (friendSure === sure) { friendSure = ""; renderFriends(friendDo.last); } }, 4000);
    return;
  }
  if (friendBusy) return;
  friendBusy = true;
  friendSure = "";
  try { renderFriends(await api().friend_act(act, id)); } catch (_) {}
  friendBusy = false;
}

function friendRow(person, acts, note) {
  const row = document.createElement("div");
  row.className = "friend-row";
  const name = document.createElement("b");
  name.textContent = person.name || "?";
  name.dataset.noI18n = "";
  row.append(name);
  if (note) {
    const small = document.createElement("span");
    small.className = "sub-desc";
    small.textContent = note;
    row.append(small);
  }
  const box = document.createElement("span");
  box.className = "friend-acts";
  for (const [act, label, look] of acts) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = `btn ${look || "ghost"} sm`;
    btn.textContent = friendSure === `${act}:${person.id}` ? "Click again" : label;
    btn.addEventListener("click", () => friendDo(act, person.id));
    box.append(btn);
  }
  row.append(box);
  return row;
}

function renderFriends(view) {
  if (!view) return;
  friendDo.last = view;
  const sig = JSON.stringify([view, friendSure]);
  if (sig === friendSig) return;
  friendSig = sig;
  $("friends-signin").hidden = view.signed_in;
  $("friends-how").hidden = !view.signed_in;
  $("friends-error").hidden = !view.error;
  $("friends-error").textContent = view.error || "";
  const lists = [
    ...view.requests.map((f) => friendRow(f, [["accept", "Accept", "primary"], ["decline", "Decline"], ["block", "Block"]], "wants to be friends")),
    ...view.friends.map((f) => friendRow(f, [["remove", "Remove"], ["block", "Block"]])),
    ...view.sent.map((f) => friendRow(f, [["remove", "Take back"]], "hasn't answered yet")),
    ...view.blocked.map((f) => friendRow(f, [["unblock", "Unblock"]], "blocked")),
  ];
  $("friends-list").replaceChildren(...lists);
  $("friends-messages-box").hidden = !view.messages.length;
  $("friends-messages").replaceChildren(...view.messages.slice(0, 10).map((m) => {
    const item = document.createElement("div");
    item.className = "help-ans";
    item.dataset.noI18n = "";
    const who = document.createElement("span");
    who.className = "help-who";
    who.textContent = `${m.name} · ${new Date(m.at * 1000).toLocaleString([], { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" })}`;
    const text = document.createElement("span");
    text.className = "help-text";
    text.textContent = m.text;
    item.append(who, text);
    return item;
  }));
}

function friendsBind() {
  $("friends-clear").addEventListener("click", async () => {
    if (api()) renderFriends(await api().clear_friend_messages());
  });
}
