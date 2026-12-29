// Friends in the GD Quiet Discord, messages between them, and what a player's own GD Quiet picks up
// from Discord (its inbox: friends' messages, /goal and /remind of src/pocket.js).
//
//   /friend add|remove|list|block|unblock     a request goes out as a DM with Accept, Decline and Block,
//                                             and shows up in GD Quiet as well
//   /message <friend> <text>                  the bot asks how: a DM, or in their GD Quiet. Only
//                                             between friends, no links, LIMITS.message a day
//   GET  /v1/friends                          { friends, requests, sent, blocked } for the app
//   POST /v1/friends/<accept|decline|remove|block|unblock>   { id }
//   GET  /v1/inbox?playing=1&popups=1         what's waiting: { items, requests, friends }
//   GET  /v1/inbox/live                       a WebSocket that says when to ask it (src/line.js)
//   POST /v1/inbox/done                       { ids }  they arrived
//   POST /v1/inbox/key, DELETE /v1/inbox/key  a key that can only read messages and reminders, for GD
//                                             Quiet Watcher (it never gets the Discord sign-in)
//
// Being friends lets the other one message you and /compare levels with you: the request says so.
// Nothing pings anyone. Messages are deleted a week after they arrived (kept that long for Report),
// a month after they were sent if they never did. Tables: friends, friend_blocks, app_inbox,
// inbox_seen, inbox_keys (schema.sql).

import { discord, NO_PINGS } from "./bot.js";
import { discordUser } from "./staff.js";
import { dmUser } from "./link.js";
import { openLine, tellLine } from "./line.js";

export const LIMITS = { friend: 10, message: 40, report: 10 };   // a day each
export const MAX_FRIENDS = 100;
export const MAX_TEXT = 200;
export const ASK_AGAIN_S = 30 * 86400;   // after a no
export const TAKEN_BACK_S = 7 * 86400;   // after taking your own request back (each one is a DM to them)
export const MAX_KEYS = 10;              // PCs with the Watcher's messages on, a player
const SEEN_EVERY_S = 3600;
const LATELY_S = 14 * 86400;             // their GD Quiet asked for its inbox since then
const DAY = 86400;
const EPHEMERAL = 64;
const ID = /^\d{5,25}$/;
const KEY = /^gdqm_[0-9a-f]{48}$/;
const LINK = /https?:|www\.|discord\.gg|\b[a-z0-9-]+\.(com|net|org|gg|io|xyz|ru|co|me|link|app|dev|site|online|shop|info|tv|ly)\b/i;

const now = () => Math.floor(Date.now() / 1000);
export const clean = (s, n) => String(s ?? "").replace(/[\u0000-\u001f\u007f\u200b-\u200f\u202a-\u202e\u2066-\u2069]+/g, " ").replace(/\s+/g, " ").trim().slice(0, n);
// (A name inside the bot's own sentence: its formatting characters are only characters.)
const plain = (s) => clean(s, 60).replace(/[\\*_~`|>\[\]()#@<]/g, "\\$&");
const out = (body, status = 200) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store" } });
const reply = (body) => new Response(JSON.stringify(body), { headers: { "Content-Type": "application/json" } });
export const say = (content, more = {}) => reply({ type: 4, data: { content, flags: EPHEMERAL, allowed_mentions: NO_PINGS, ...more } });
const change = (content, embeds) => reply({ type: 7, data: { content, components: [], allowed_mentions: NO_PINGS, ...(embeds ? { embeds } : {}) } });
const button = (label, custom_id, style = 2, disabled = false) => ({ type: 2, style, label, custom_id, disabled });
const row = (...components) => [{ type: 1, components }];
const bearer = (request) => (request.headers.get("Authorization") || "").replace(/^Bearer\s+/i, "").trim();
export const whoIs = (it) => (it.member && it.member.user) || it.user || {};
export const nameOf = (user) => clean(user.global_name || user.username || user.name || "", 60) || "Someone";
const pair = (x, y) => (x < y ? [x, y] : [y, x]);

async function postedToday(env, id, kind) {
  const r = await env.DB.prepare("SELECT COUNT(*) AS n FROM bot_posts WHERE discord_id = ? AND kind = ? AND at > ?").bind(id, kind, now() - DAY).first();
  return r ? r.n : 0;
}
const notePost = (env, id, kind) => env.DB.prepare("INSERT INTO bot_posts (discord_id, kind, at) VALUES (?, ?, ?)").bind(id, kind, now()).run();

// ---------------------------------------------------------------- who's friends with whom

const between = (env, x, y) => env.DB.prepare("SELECT * FROM friends WHERE a = ? AND b = ?").bind(...pair(x, y)).first();

export async function areFriends(env, x, y) {
  const r = await between(env, x, y);
  return Boolean(r && r.status === "friends");
}

async function blockedBy(env, who, blocked) {
  return Boolean(await env.DB.prepare("SELECT 1 AS yes FROM friend_blocks WHERE who = ? AND blocked = ?").bind(who, blocked).first());
}

async function countFriends(env, id) {
  const r = await env.DB.prepare("SELECT COUNT(*) AS n FROM friends WHERE (a = ?1 OR b = ?1) AND status = 'friends'").bind(id).first();
  return r ? r.n : 0;
}

/** Ask someone. What to tell the one who asked, and whether the other one gets a DM. */
async function ask(env, me, them) {
  const name = plain(them.name);
  if (await blockedBy(env, me.id, them.id)) return { text: `You blocked ${name}. \`/friend unblock\` first.` };
  if (await blockedBy(env, them.id, me.id)) return { text: "That request couldn't be sent." };
  const old = await between(env, me.id, them.id);
  if (old && old.status === "friends") return { text: `You and ${name} are friends already.` };
  if (old && old.status === "asked" && old.asked_by === them.id) {
    const done = await accept(env, me, them.id);
    return { text: done.ok ? `${name} had asked you already, so you're friends now.` : done.error, accepted: done.ok };
  }
  if (old && old.status === "asked") return { text: `${name} has a request from you already.` };
  if (old && old.status === "no" && old.asked_by === me.id && old.at > now() - ASK_AGAIN_S) return { text: "That request couldn't be sent." };
  if (old && old.status === "back" && old.asked_by === me.id && old.at > now() - TAKEN_BACK_S) return { text: `You asked ${name} already and took it back. You can ask again a week after the first time.` };
  if ((await postedToday(env, me.id, "friend")) >= LIMITS.friend) return { text: `That's ${LIMITS.friend} requests today. More tomorrow!` };
  if ((await countFriends(env, me.id)) >= MAX_FRIENDS) return { text: `You have ${MAX_FRIENDS} friends, which is the most there can be.` };
  const [a, b] = pair(me.id, them.id);
  const names = a === me.id ? [me.name, them.name] : [them.name, me.name];
  await env.DB.prepare(`INSERT INTO friends (a, b, name_a, name_b, status, asked_by, at) VALUES (?, ?, ?, ?, 'asked', ?, ?)
     ON CONFLICT(a, b) DO UPDATE SET name_a = excluded.name_a, name_b = excluded.name_b, status = 'asked', asked_by = excluded.asked_by, at = excluded.at`)
    .bind(a, b, ...names, me.id, now()).run();
  await notePost(env, me.id, "friend");
  await tellLine(env, them.id);
  return { text: `Sent. ${name} gets a DM from me, and sees it in GD Quiet. You'll get a DM if they accept.`, asked: true };
}

const FRIENDS_CAN = "Friends can send you messages (as a DM, or in your GD Quiet) and compare levels with you.";

const dmRequest = (env, me, them) => dmUser(env, them.id, {
  content: `**${plain(me.name)}** wants to be friends with you on GD Quiet.\n-# ${FRIENDS_CAN} You can remove or block them at any time.`,
  components: row(button("Accept", `friend:yes:${me.id}`, 3), button("Decline", `friend:no:${me.id}`), button("Block", `friend:block:${me.id}`, 4)),
});

async function accept(env, me, askerId) {
  const old = await between(env, me.id, askerId);
  if (!old || old.status !== "asked" || old.asked_by !== askerId) return { ok: false, error: "That request isn't there any more." };
  if ((await countFriends(env, me.id)) >= MAX_FRIENDS || (await countFriends(env, askerId)) >= MAX_FRIENDS) return { ok: false, error: `One of you has ${MAX_FRIENDS} friends, which is the most there can be.` };
  const done = await env.DB.prepare("UPDATE friends SET status = 'friends', at = ? WHERE a = ? AND b = ? AND status = 'asked'").bind(now(), old.a, old.b).run();
  if (!done.meta.changes) return { ok: false, error: "That request isn't there any more." };
  await tellLine(env, askerId);   // (a friend to hear from: its Friends list is new)
  return { ok: true, name: old.a === askerId ? old.name_a : old.name_b };
}

const dmAccepted = (env, me, askerId) => dmUser(env, askerId, { content: `**${plain(me.name)}** accepted: you're friends on GD Quiet now. Send something with \`/message\` in the GD Quiet Discord.` });

async function decline(env, me, askerId) {
  const [a, b] = pair(me.id, askerId);
  const done = await env.DB.prepare("UPDATE friends SET status = 'no', at = ? WHERE a = ? AND b = ? AND status = 'asked' AND asked_by = ?").bind(now(), a, b, askerId).run();
  return done.meta.changes ? { ok: true } : { ok: false, error: "That request isn't there any more." };
}

/** Your own request, taken back: it's remembered when it was sent, so asking again and again isn't a way to send DMs. */
const takeBack = (env, me, otherId) => env.DB.prepare("UPDATE friends SET status = 'back' WHERE a = ? AND b = ? AND status = 'asked' AND asked_by = ?").bind(...pair(me.id, otherId), me.id);

async function remove(env, me, otherId) {   // (friends, or a request of your own taken back)
  const [a, b] = pair(me.id, otherId);
  const [back, gone] = await env.DB.batch([takeBack(env, me, otherId), env.DB.prepare("DELETE FROM friends WHERE a = ? AND b = ? AND status = 'friends'").bind(a, b)]);
  return back.meta.changes || gone.meta.changes ? { ok: true } : { ok: false, error: "You aren't friends with them." };
}

async function block(env, me, otherId, name) {
  const old = await between(env, me.id, otherId);
  const known = name || (old && (old.a === otherId ? old.name_a : old.name_b)) || "Someone";
  await env.DB.batch([
    env.DB.prepare("INSERT OR IGNORE INTO friend_blocks (who, blocked, name, at) VALUES (?, ?, ?, ?)").bind(me.id, otherId, known, now()),
    takeBack(env, me, otherId),
    // (A request of your own that was declined or taken back stays known: blocking doesn't start it over.)
    env.DB.prepare("DELETE FROM friends WHERE a = ? AND b = ? AND NOT (status IN ('no', 'back') AND asked_by = ?)").bind(...pair(me.id, otherId), me.id),
    env.DB.prepare("DELETE FROM app_inbox WHERE discord_id = ? AND from_id = ? AND done_at IS NULL").bind(me.id, otherId),
  ]);
  return { ok: true, name: known };
}

async function unblock(env, me, otherId) {
  const done = await env.DB.prepare("DELETE FROM friend_blocks WHERE who = ? AND blocked = ?").bind(me.id, otherId).run();
  return done.meta.changes ? { ok: true } : { ok: false, error: "You haven't blocked them." };
}

async function everyone(env, id) {
  const { results } = await env.DB.prepare("SELECT * FROM friends WHERE (a = ?1 OR b = ?1) AND status IN ('friends', 'asked') ORDER BY at DESC LIMIT 300").bind(id).all();
  const list = { friends: [], requests: [], sent: [], blocked: [] };
  for (const r of results || []) {
    const other = { id: r.a === id ? r.b : r.a, name: r.a === id ? r.name_b : r.name_a, at: r.at };
    list[r.status === "friends" ? "friends" : r.asked_by === id ? "sent" : "requests"].push(other);
  }
  list.friends.sort((x, y) => x.name.localeCompare(y.name));
  list.blocked = ((await env.DB.prepare("SELECT blocked AS id, name, at FROM friend_blocks WHERE who = ? ORDER BY at DESC LIMIT 100").bind(id).all()).results) || [];
  return list;
}

// ---------------------------------------------------------------- the commands

/** The player picked in a command, if they can be a friend: { them } or { problem }. */
export function picked(it, options, me) {
  const id = String((options.find((o) => o.name === "user") || {}).value || "");
  const resolved = (it.data && it.data.resolved) || {};
  const user = (resolved.users || {})[id];
  if (!ID.test(id) || !user) return { problem: "Pick someone." };
  if (id === me.id) return { problem: "That's you." };
  if (user.bot) return { problem: "That's a bot." };
  return { them: { id, name: nameOf(user) }, user, inServer: Boolean((resolved.members || {})[id]) };
}

export async function onFriendCommand(it, env, ctx) {
  const me = { id: String(whoIs(it).id || ""), name: nameOf(whoIs(it)) };
  const sub = ((it.data && it.data.options) || [])[0] || {};
  if (sub.name === "list") {
    const all = await everyone(env, me.id);
    const line = (title, list) => (list.length ? `**${title}:** ${list.slice(0, 40).map((f) => plain(f.name)).join(", ")}${list.length > 40 ? ` and ${list.length - 40} more` : ""}` : "");
    return say([line("Friends", all.friends), line("Want to be friends with you", all.requests), line("Waiting for an answer from", all.sent), line("Blocked", all.blocked)]
      .filter(Boolean).join("\n") || "No friends yet. Ask someone with `/friend add`.");
  }
  const { them, problem, inServer } = picked(it, sub.options || [], me);
  if (problem) return say(problem);
  const name = plain(them.name);
  if (sub.name === "add") {
    if (!inServer) return say(`${name} isn't in this server.`);
    const r = await ask(env, me, them);
    if (r.asked) ctx.waitUntil(dmRequest(env, me, them));
    if (r.accepted) ctx.waitUntil(dmAccepted(env, me, them.id));
    return say(r.text);
  }
  if (sub.name === "remove") {
    const r = await remove(env, me, them.id);
    return say(r.ok ? `${name} isn't in your friends any more. They aren't told.` : `You aren't friends with ${name}.`);
  }
  if (sub.name === "block") {
    await block(env, me, them.id, them.name);
    return say(`${name} is blocked: no more requests or messages from them. They aren't told.`);
  }
  if (sub.name === "unblock") {
    const r = await unblock(env, me, them.id);
    return say(r.ok ? `${name} can ask you to be friends again.` : `You haven't blocked ${name}.`);
  }
  return say("That isn't something I know.");
}

/** What's wrong with a message ("" nothing). */
function messageProblem(text) {
  if (!text) return "Write something first.";
  if (LINK.test(text)) return "Links can't be sent this way. Send that one yourself in Discord.";
  return "";
}

/** /message, and a reply's form: how should they get it? */
async function howToSend(env, me, them, text) {
  if (!(await areFriends(env, me.id, them.id))) return say(`You can only message friends. Ask ${plain(them.name)} with \`/friend add\`.`);
  const problem = messageProblem(text);
  if (problem) return say(problem);
  const seen = await env.DB.prepare("SELECT at, popups FROM inbox_seen WHERE discord_id = ?").bind(them.id).first();
  const theirs = Boolean(seen && seen.popups && seen.at > now() - LATELY_S);
  const why = theirs ? "In GD Quiet it pops up on their screen, never while they're far into a level."
    : seen && seen.at > now() - LATELY_S ? "They turned messages in GD Quiet off, so it has to be a DM." : "They haven't had GD Quiet open lately, so it has to be a DM.";
  return say(`How should **${plain(them.name)}** get this? ${why}`, {
    embeds: [{ description: text, color: 0x5bc0d8 }],
    components: row(button("Discord DM", `msg:dm:${them.id}`, 1), button("In GD Quiet", `msg:app:${them.id}`, 1, !theirs), button("Don't send it", "msg:no:0")),
  });
}

export async function onMessageCommand(it, env) {
  const me = { id: String(whoIs(it).id || ""), name: nameOf(whoIs(it)) };
  const options = (it.data && it.data.options) || [];
  const { them, problem } = picked(it, options, me);
  if (problem) return say(problem);
  return howToSend(env, me, them, clean((options.find((o) => o.name === "text") || {}).value, MAX_TEXT));
}

const messageButtons = (from, ref) => row(button("Reply", `msg:reply:${from}`, 1), button("Block", `friend:block:${from}`), button("Report", `msg:report:${ref}`));

async function send(env, me, themId, text, how) {
  if (!(await areFriends(env, me.id, themId))) return "You aren't friends any more, so it wasn't sent.";
  const problem = messageProblem(text);
  if (problem) return problem;
  if ((await postedToday(env, me.id, "message")) >= LIMITS.message) return `That's ${LIMITS.message} messages today. More tomorrow!`;
  const ref = crypto.randomUUID();
  await env.DB.prepare("INSERT INTO app_inbox (id, discord_id, kind, from_id, body, at, done_at) VALUES (?, ?, 'message', ?, ?, ?, ?)")
    .bind(ref, themId, me.id, JSON.stringify({ name: me.name, text }), now(), how === "dm" ? now() : null).run();
  if (how === "dm" && !(await dmUser(env, themId, {
    content: `**${plain(me.name)}**, your friend on GD Quiet, says:`, embeds: [{ description: text, color: 0x5bc0d8 }], components: messageButtons(me.id, ref),
  }))) {
    await env.DB.prepare("DELETE FROM app_inbox WHERE id = ?").bind(ref).run();
    return "Their DMs are closed, so it wasn't sent.";
  }
  await notePost(env, me.id, "message");
  if (how !== "dm") await tellLine(env, themId);
  return how === "dm" ? "Sent as a DM." : "Sent. It shows up in their GD Quiet once they're not far into a level.";
}

/** The buttons under a request, a message and "how should they get this?". */
export async function onFriendButton(it, env, ctx) {
  const me = { id: String(whoIs(it).id || ""), name: nameOf(whoIs(it)) };
  const [group, what, id] = String(it.data.custom_id).split(":");
  if (group === "friend") {
    if (!ID.test(id || "")) return say("That isn't something I know.");
    if (what === "yes") {
      const r = await accept(env, me, id);
      if (r.ok) ctx.waitUntil(dmAccepted(env, me, id));
      return change(r.ok ? `You and **${plain(r.name)}** are friends now. Send something with \`/message\` in the GD Quiet Discord.` : r.error);
    }
    if (what === "no") {
      const r = await decline(env, me, id);
      return change(r.ok ? "Declined. They aren't told." : r.error);
    }
    if (what === "block") {
      const r = await block(env, me, id, "");
      return say(`${plain(r.name)} is blocked: no more requests or messages from them. They aren't told. \`/friend unblock\` undoes it.`);
    }
  }
  if (what === "no") return change("Not sent.", []);
  if (what === "reply" && ID.test(id || "")) {
    return reply({ type: 9, data: { custom_id: `msgform:${id}`, title: "Reply", components: [{ type: 1, components: [
      { type: 4, custom_id: "text", label: "Your message", style: 2, min_length: 1, max_length: MAX_TEXT, required: true }] }] } });
  }
  if (what === "report") return report(env, me, id);
  if ((what === "dm" || what === "app") && ID.test(id || "")) {
    const text = clean((((it.message && it.message.embeds) || [])[0] || {}).description, MAX_TEXT);
    return change(await send(env, me, id, text, what));
  }
  return say("That isn't something I know.");
}

/** A reply was written. */
export async function onMessageForm(it, env) {
  const me = { id: String(whoIs(it).id || ""), name: nameOf(whoIs(it)) };
  const id = String(it.data.custom_id).split(":")[1] || "";
  const r = ID.test(id) ? await between(env, me.id, id) : null;
  if (!r) return say("You aren't friends any more.");
  const field = ((((it.data.components || [])[0] || {}).components || [])[0] || {}).value;
  return howToSend(env, me, { id, name: r.a === id ? r.name_a : r.name_b }, clean(field, MAX_TEXT));
}

/** Someone reported a message they got: it goes to the staff, word for word. */
async function report(env, me, ref) {
  const m = await env.DB.prepare("SELECT * FROM app_inbox WHERE id = ? AND discord_id = ? AND kind = 'message'").bind(String(ref || ""), me.id).first();
  if (!m) return say("That message is too old to report here. Tell the staff in the GD Quiet Discord.");
  if (m.told) return say("The staff have it already. Thanks!");
  if (!env.BUG_INBOX_CHANNEL_ID || (await postedToday(env, me.id, "report")) >= LIMITS.report) return say("That can't be reported here right now. Tell the staff in the GD Quiet Discord.");
  const body = JSON.parse(m.body);
  await discord(env, "POST", `/channels/${env.BUG_INBOX_CHANNEL_ID}/messages`, {
    embeds: [{ title: "A message was reported", color: 0xed4245, description: body.text,
      fields: [{ name: "From", value: `<@${m.from_id}>`, inline: true }, { name: "Reported by", value: `<@${me.id}>`, inline: true }], footer: { text: "Sent with /message" } }],
    allowed_mentions: NO_PINGS });
  await env.DB.prepare("UPDATE app_inbox SET told = 1 WHERE id = ?").bind(m.id).run();
  await notePost(env, me.id, "report");
  return say("The staff can see that message now. Thanks! Block stops any more from them.");
}

// ---------------------------------------------------------------- the app

async function signedIn(request, env) {
  const user = await discordUser(env, bearer(request));
  return user ? { id: String(user.discord_id), name: nameOf(user) } : null;
}

export async function friendsApi(what, request, env, ctx) {
  const me = await signedIn(request, env);
  if (!me) return out({ error: "not signed in" }, 401);
  if (request.method === "GET") return out(await everyone(env, me.id));
  const body = await request.json().catch(() => null);
  const id = String((body && body.id) || "");
  if (!ID.test(id) || id === me.id) return out({ error: "bad id" }, 400);
  const act = { accept, decline, remove, block, unblock }[what];
  if (!act) return out({ error: "not found" }, 404);
  const r = await act(env, me, id);
  if (!r.ok) return out({ error: r.error, ...(await everyone(env, me.id)) }, 409);
  if (what === "accept") ctx.waitUntil(dmAccepted(env, me, id));
  return out({ ok: true, ...(await everyone(env, me.id)) });
}

async function sha256(text) {
  return [...new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text)))].map((b) => b.toString(16).padStart(2, "0")).join("");
}

/** Whose inbox: GD Quiet's own sign-in, or the Watcher's key (messages and reminders only). */
async function inboxOf(request, env) {
  const token = bearer(request);
  if (KEY.test(token)) {
    const r = await env.DB.prepare("SELECT discord_id FROM inbox_keys WHERE key_hash = ?").bind(await sha256(token)).first();
    return r ? { id: r.discord_id, watcher: true } : null;
  }
  return signedIn(request, env);
}

export async function inbox(request, env) {
  const me = await inboxOf(request, env);
  if (!me) return out({ error: "not signed in" }, 401);
  const asked = new URL(request.url).searchParams;
  const popups = me.watcher || asked.get("popups") === "1" ? 1 : 0;
  const seen = await env.DB.prepare("SELECT at, popups FROM inbox_seen WHERE discord_id = ?").bind(me.id).first();
  if (!seen || seen.popups !== popups || seen.at < now() - SEEN_EVERY_S) {
    await env.DB.prepare("INSERT INTO inbox_seen (discord_id, at, popups) VALUES (?, ?, ?) ON CONFLICT(discord_id) DO UPDATE SET at = excluded.at, popups = excluded.popups")
      .bind(me.id, now(), popups).run();
  }
  const { results } = await env.DB.prepare(`SELECT id, kind, from_id, body, at, popped FROM app_inbox WHERE discord_id = ?1 AND done_at IS NULL
      AND (kind != 'remind' OR ?2 = 1) AND (?3 = 0 OR (kind != 'goal' AND popped = 0)) ORDER BY at LIMIT 20`).bind(me.id, asked.get("playing") === "1" ? 1 : 0, me.watcher ? 1 : 0).all();
  const items = (results || []).map((r) => ({ id: r.id, kind: r.kind, at: r.at, ...(r.popped ? { shown: true } : {}), ...(r.from_id ? { from: r.from_id } : {}), ...JSON.parse(r.body) }));
  if (me.watcher) return out({ items });
  const waiting = await env.DB.prepare("SELECT COUNT(*) AS n FROM friends WHERE (a = ?1 OR b = ?1) AND status = 'asked' AND asked_by != ?1").bind(me.id).first();
  return out({ items, requests: waiting ? waiting.n : 0, friends: await countFriends(env, me.id) });
}

export async function inboxLive(request, env) {
  const me = await inboxOf(request, env);
  return me ? openLine(request, env, me) : out({ error: "not signed in" }, 401);
}

export async function inboxDone(request, env) {
  const me = await inboxOf(request, env);
  if (!me) return out({ error: "not signed in" }, 401);
  const body = await request.json().catch(() => null);
  const ids = (Array.isArray(body && body.ids) ? body.ids : []).map(String).filter((id) => /^[0-9a-f-]{36}$/.test(id)).slice(0, 50);
  if (ids.length) {
    await env.DB.batch(ids.map((id) => (me.watcher
      // (What the Watcher showed is still to come in GD Quiet's Last messages: nobody may have been there to see it.)
      ? env.DB.prepare("UPDATE app_inbox SET popped = 1, done_at = CASE kind WHEN 'remind' THEN ?1 END WHERE id = ?2 AND discord_id = ?3 AND done_at IS NULL AND kind != 'goal'")
      : env.DB.prepare("UPDATE app_inbox SET done_at = ?1 WHERE id = ?2 AND discord_id = ?3 AND done_at IS NULL")).bind(now(), id, me.id)));
  }
  return out({ ok: true });
}

/** The Watcher's key, one a PC: asked for with the sign-in, taken back with the key itself. */
export async function inboxKey(request, env) {
  if (request.method === "DELETE") {
    await env.DB.prepare("DELETE FROM inbox_keys WHERE key_hash = ?").bind(await sha256(bearer(request))).run();
    return out({ ok: true });
  }
  const me = await signedIn(request, env);
  if (!me) return out({ error: "not signed in" }, 401);
  const key = `gdqm_${[...crypto.getRandomValues(new Uint8Array(24))].map((b) => b.toString(16).padStart(2, "0")).join("")}`;
  await env.DB.prepare("INSERT INTO inbox_keys (key_hash, discord_id, at) VALUES (?, ?, ?)").bind(await sha256(key), me.id, now()).run();
  await env.DB.prepare("DELETE FROM inbox_keys WHERE discord_id = ?1 AND key_hash NOT IN (SELECT key_hash FROM inbox_keys WHERE discord_id = ?1 ORDER BY at DESC, rowid DESC LIMIT ?2)").bind(me.id, MAX_KEYS).run();
  return out({ key });
}

/** Every few minutes (notify.js): what arrived a week ago goes, what never did after a month.
 *  (A goal that arrived stays until it was reached, a year at most: pocket.js goalReached.) */
export async function tidyInbox(env) {
  await env.DB.prepare("DELETE FROM friends WHERE status IN ('no', 'back') AND at < ?").bind(now() - ASK_AGAIN_S).run();
  const done = await env.DB.prepare(`DELETE FROM app_inbox WHERE (done_at IS NULL AND at < ?1) OR (done_at < ?2 AND (kind != 'goal' OR told = 1 OR done_at < ?3))`)
    .bind(now() - 30 * DAY, now() - 7 * DAY, now() - 365 * DAY).run();
  return done.meta.changes;
}
