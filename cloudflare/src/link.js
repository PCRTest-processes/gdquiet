// The app and the GD Quiet Discord, linked through the player's own Discord sign-in in GD Quiet
// (the app's Supabase token: src/staff.js).
//
//   POST /v1/discord/link        { demon_role, hardest_demon, dm_addons, dm_races, addons, profile_color }
//        - the "GD Quiet User" role, for everyone signed in to GD Quiet who's in the server
//        - with demon_role on: the demon flair role of the hardest demon they've beaten, from
//          their own GD Quiet levels (flair, never a verified record), the other demon roles off
//        - what they want DMed: an add-on they have got a new version, a race they're in ended
//        answers { member, roles, demon_role }
//   POST /v1/discord/unlink      signed out of GD Quiet: those roles taken back, no more DMs
//   GET  /v1/help                your questions sent from GD Quiet, with the answers in their threads
//   POST /v1/help                { title, text, info }   a new thread in the #help forum
//   POST /v1/help/<thread>/reply { text }                your answer in that thread
//   POST /v1/help/<thread>/solved                        "This answered it": tagged Solved and closed
//   GET  /v1/suggest             the #suggestions forum's tags
//   POST /v1/suggest             { title, text, tag }    a new post in #suggestions
//   /profile [user]              a player's GD Quiet card (anyone's own; others only if they're on
//                                the leaderboard, "Show me on the leaderboard" in GD Quiet)
// and DMs for the others: dmUser (races.js: results), dmAddonUpdate (bot.js: a new add-on version).
//
// Nothing pings anyone. Tables: discord_links, help_threads, bot_posts (schema.sql).

import { discord, NO_PINGS } from "./bot.js";
import { discordUser, staffStatus, guildRoles, forgetMember } from "./staff.js";
import { rpc, statsOf, DIFF_NAMES } from "./community.js";
import { saveDmPrefs } from "./notify.js";

export const USER_ROLE = "GD Quiet User";
// The demon flair roles, by the difficulty GD Quiet keeps for a level.
export const DEMON_ROLES = {
  easy_demon: "Easy Demon", medium_demon: "Medium Demon", hard_demon: "Hard Demon",
  insane_demon: "Insane Demon", extreme_demon: "Extreme Demon",
};
export const LIMITS = { help: 3, suggest: 5, reply: 30 };   // a day each
const ADDON_ID = /^[a-z][a-z0-9_]{0,39}$/;
const THREAD_ID = /^\d{5,25}$/;
const EPHEMERAL = 64;
const FORUM = 15;
const REQUIRE_TAG = 16;
const DAY = 86400;

const now = () => Math.floor(Date.now() / 1000);
const clean = (s, n) => String(s ?? "").replace(/[\u0000-\u0008\u000b-\u001f\u007f\u200b-\u200f\u202a-\u202e\u2066-\u2069]+/g, " ").trim().slice(0, n);
// (Free text from the app keeps its line breaks; mentions can't ping anyway: NO_PINGS.)
const text = (s, n) => String(s ?? "").replace(/\r\n?/g, "\n").replace(/[\u0000-\u0008\u000b-\u001f\u007f\u200b-\u200f\u202a-\u202e\u2066-\u2069]+/g, " ")
  .replace(/\n{3,}/g, "\n\n").trim().slice(0, n);
const out = (body, status = 200) => new Response(JSON.stringify(body), {
  status, headers: { "Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store" } });
const reply = (body) => new Response(JSON.stringify(body), { headers: { "Content-Type": "application/json" } });
const say = (content) => reply({ type: 4, data: { content, flags: EPHEMERAL, allowed_mentions: NO_PINGS } });
const bearer = (request) => (request.headers.get("Authorization") || "").replace(/^Bearer\s+/i, "").trim();

async function signedIn(request, env) {
  return discordUser(env, bearer(request));
}

async function jsonBody(request) {
  try {
    const body = await request.json();
    return body && typeof body === "object" ? body : null;
  } catch (_) {
    return null;
  }
}

// ---------------------------------------------------------------- roles: GD Quiet User, demon flair

const roleByName = (roles, name) => roles.find((r) => String(r.name).toLowerCase() === name.toLowerCase());

async function setRoles(env, discordId, held, add, remove) {
  const base = `/guilds/${env.DISCORD_GUILD_ID}/members/${discordId}/roles/`;
  let changed = false;
  for (const id of add) {
    if (held.has(id)) continue;
    await discord(env, "PUT", base + id);
    changed = true;
  }
  for (const id of remove) {
    if (!held.has(id)) continue;
    await discord(env, "DELETE", base + id);
    changed = true;
  }
  if (changed) forgetMember(discordId);
}

export async function link(request, env) {
  const user = await signedIn(request, env);
  if (!user) return out({ error: "not signed in" }, 401);
  const body = await jsonBody(request);
  if (!body) return out({ error: "bad json" }, 400);
  const addons = [...new Set((Array.isArray(body.addons) ? body.addons : []).map(String).filter((a) => ADDON_ID.test(a)))].slice(0, 60);
  const old = await env.DB.prepare("SELECT demon_role FROM discord_links WHERE discord_id = ?").bind(user.discord_id).first();
  let given = (old && old.demon_role) || "";
  let member = false;
  if (env.DISCORD_BOT_TOKEN && env.DISCORD_GUILD_ID) {
    let m = null;
    try {
      m = await discord(env, "GET", `/guilds/${env.DISCORD_GUILD_ID}/members/${user.discord_id}`);
    } catch (err) {
      if (err.status !== 404) throw err;   // (404: not in the server: nothing to give)
    }
    if (m) {
      member = true;
      const roles = await guildRoles(env);
      const held = new Set(m.roles || []);
      const add = [], remove = [];
      const userRole = roleByName(roles, USER_ROLE);
      if (userRole) add.push(userRole.id);
      if (body.demon_role === true) {
        const want = DEMON_ROLES[String(body.hardest_demon || "")] || "";
        for (const name of Object.values(DEMON_ROLES)) {
          const r = roleByName(roles, name);
          if (r) (name === want ? add : remove).push(r.id);
        }
        given = want && roleByName(roles, want) ? want : "";
      } else if (given) {
        // Turned off: the role GD Quiet gave goes again (one picked by hand before stays picked).
        const r = roleByName(roles, given);
        if (r) remove.push(r.id);
        given = "";
      }
      await setRoles(env, user.discord_id, held, add, remove);
    }
  }
  await env.DB.prepare(`INSERT INTO discord_links (discord_id, demon_role, dm_addons, dm_races, addons, updated_at) VALUES (?, ?, ?, ?, ?, ?)
     ON CONFLICT(discord_id) DO UPDATE SET demon_role = excluded.demon_role, dm_addons = excluded.dm_addons,
       dm_races = excluded.dm_races, addons = excluded.addons, updated_at = excluded.updated_at`)
    .bind(user.discord_id, given, body.dm_addons === true ? 1 : 0, body.dm_races === true ? 1 : 0, JSON.stringify(addons), now()).run();
  await saveDmPrefs(env, user.discord_id, body);   // (help answers, the challenge's end, new versions, news: notify.js)
  const who = await staffStatus(env, user.discord_id);
  // The /profile card's colour: a supporter's pick (profile_color perk); "" back to the usual one.
  const color = String(body.profile_color || "").toLowerCase();
  if ((who.perks || []).includes("profile_color") && /^#[0-9a-f]{6}$/.test(color)) {
    await env.DB.prepare("INSERT INTO profile_prefs (discord_id, color) VALUES (?, ?) ON CONFLICT(discord_id) DO UPDATE SET color = excluded.color")
      .bind(user.discord_id, color).run();
  } else if (!color) {
    await env.DB.prepare("DELETE FROM profile_prefs WHERE discord_id = ?").bind(user.discord_id).run();
  }
  return out({ ok: true, member: member || who.member, roles: who.roles || [], demon_role: given });
}

export async function unlink(request, env) {
  const user = await signedIn(request, env);
  if (!user) return out({ error: "not signed in" }, 401);
  const row = await env.DB.prepare("SELECT demon_role FROM discord_links WHERE discord_id = ?").bind(user.discord_id).first();
  if (env.DISCORD_BOT_TOKEN && env.DISCORD_GUILD_ID) {
    try {
      const m = await discord(env, "GET", `/guilds/${env.DISCORD_GUILD_ID}/members/${user.discord_id}`);
      const roles = await guildRoles(env);
      const remove = [USER_ROLE, row && row.demon_role].filter(Boolean).map((n) => roleByName(roles, n)).filter(Boolean).map((r) => r.id);
      await setRoles(env, user.discord_id, new Set((m && m.roles) || []), [], remove);
    } catch (err) {
      if (err.status !== 404) throw err;
    }
  }
  await env.DB.batch([
    env.DB.prepare("DELETE FROM discord_links WHERE discord_id = ?").bind(user.discord_id),
    env.DB.prepare("DELETE FROM dm_more WHERE discord_id = ?").bind(user.discord_id),
    env.DB.prepare("DELETE FROM inbox_seen WHERE discord_id = ?").bind(user.discord_id),   // (nothing shows messages there now)
  ]);
  return out({ ok: true });
}

// ---------------------------------------------------------------- DMs

/** A DM to one player (closed DMs: nothing happens). */
export async function dmUser(env, discordId, message) {
  try {
    const dm = await discord(env, "POST", "/users/@me/channels", { recipient_id: discordId });
    await discord(env, "POST", `/channels/${dm.id}/messages`, { ...message, allowed_mentions: NO_PINGS });
    return true;
  } catch (_) {
    return false;
  }
}

export const DM_MAX = 200;   // a release DMs at most this many players

/** A new version of an add-on: DMed to the players who have it and asked for that. */
export async function dmAddonUpdate(env, addonId, embed) {
  const { results } = await env.DB.prepare(
    `SELECT l.discord_id FROM discord_links l, json_each(l.addons) j WHERE l.dm_addons = 1 AND j.value = ? LIMIT ${DM_MAX}`).bind(addonId).all();
  let sent = 0;
  for (const r of results || []) {
    if (await dmUser(env, r.discord_id, { content: "An add-on you have in GD Quiet has a new version. GD Quiet updates it on its own.", embeds: [embed] })) sent += 1;
  }
  return sent;
}

// ---------------------------------------------------------------- the forums: #help and #suggestions

let forumCache = { at: 0, list: [] };

async function forum(env, word) {
  if (Date.now() - forumCache.at > 10 * 60_000 || !forumCache.list.length) {
    const channels = (await discord(env, "GET", `/guilds/${env.DISCORD_GUILD_ID}/channels`)) || [];
    forumCache = { at: Date.now(), list: channels.filter((c) => c && c.type === FORUM) };
  }
  return forumCache.list.find((c) => String(c.name || "").toLowerCase().includes(word)) || null;
}

// Tags that say what the staff decided: never put on by a player, even where Discord lets anyone use them.
const STAFF_TAGS = /^(planned|done|added|fixed|solved|declined|won'?t do|not planned|in progress|duplicate)$/i;

function tagsOf(f) {
  return ((f && f.available_tags) || []).filter((t) => t && t.id && !t.moderated && !STAFF_TAGS.test(String(t.name || "").trim()))
    .map((t) => ({ id: String(t.id), name: clean(t.name, 40) }));
}

/** The tag to put on a new post: the one asked for, else a fitting one if the forum needs a tag. */
function pickTag(f, asked, words) {
  const tags = tagsOf(f);
  const named = tags.find((t) => t.id === String(asked || ""));
  if (named) return [named.id];
  if (!((f && f.flags) & REQUIRE_TAG)) return [];
  const fit = tags.find((t) => words.some((w) => t.name.toLowerCase().includes(w))) || tags[0];
  return fit ? [fit.id] : [];
}

async function postedToday(env, discordId, kind) {
  const row = await env.DB.prepare("SELECT COUNT(*) AS n FROM bot_posts WHERE discord_id = ? AND kind = ? AND at > ?")
    .bind(discordId, kind, now() - DAY).first();
  return row ? row.n : 0;
}

async function notePost(env, discordId, kind) {
  await env.DB.batch([
    env.DB.prepare("DELETE FROM bot_posts WHERE at < ?").bind(now() - 2 * DAY),
    env.DB.prepare("INSERT INTO bot_posts (discord_id, kind, at) VALUES (?, ?, ?)").bind(discordId, kind, now()),
  ]);
}

function threadUrl(env, id) {
  return `https://discord.com/channels/${env.DISCORD_GUILD_ID}/${id}`;
}

function infoFields(info) {
  const i = info && typeof info === "object" ? info : {};
  return [
    ["GD Quiet", clean(i.app, 20)], ["Windows", clean(i.windows, 60)], ["Add-ons", clean(i.addons, 300)],
  ].filter(([, v]) => v).map(([name, value]) => ({ name, value, inline: name !== "Add-ons" }));
}

async function newThread(env, f, title, message, tags) {
  return discord(env, "POST", `/channels/${f.id}/threads`, {
    name: title, message: { ...message, allowed_mentions: NO_PINGS }, ...(tags.length ? { applied_tags: tags } : {}),
  });
}

export async function askHelp(request, env) {
  const user = await signedIn(request, env);
  if (!user) return out({ error: "Sign in with Discord first (Settings › Discord account)." }, 401);
  const body = await jsonBody(request);
  if (!body) return out({ error: "bad json" }, 400);
  const title = clean(body.title, 90), question = text(body.text, 1800);
  if (title.length < 4 || question.length < 10) return out({ error: "Say what's wrong in a few words, and a bit more below." }, 400);
  if ((await postedToday(env, user.discord_id, "help")) >= LIMITS.help) return out({ error: `That's ${LIMITS.help} questions today. Answers come in your threads; ask again tomorrow.` }, 429);
  const f = env.DISCORD_BOT_TOKEN && env.DISCORD_GUILD_ID ? await forum(env, "help") : null;
  if (!f) return out({ error: "Help from the app isn't set up yet." }, 503);
  const thread = await newThread(env, f, title, {
    content: `Asked from GD Quiet by <@${user.discord_id}>`,
    embeds: [{ description: question, color: 0x5bc0d8, fields: body.info ? infoFields(body.info) : [], footer: { text: "Answers here show up in GD Quiet" } }],
  }, pickTag(f, "", ["question", "help", "other"]));
  await env.DB.batch([
    env.DB.prepare("INSERT INTO help_threads (thread_id, discord_id, title, created_at) VALUES (?, ?, ?, ?)").bind(String(thread.id), user.discord_id, title, now()),
    // (Its newest message is the question itself: answers after it get a DM, if asked for.)
    env.DB.prepare("INSERT OR IGNORE INTO help_seen (thread_id, last_message) VALUES (?, ?)").bind(String(thread.id), String(thread.id)),
  ]);
  await notePost(env, user.discord_id, "help");
  helpCache.delete(user.discord_id);
  return out({ ok: true, id: String(thread.id), url: threadUrl(env, thread.id) });
}

const helpCache = new Map();   // discord id -> { at, threads }
export const HELP_KEEP_S = 30 * DAY;

/** One thread's answers, oldest first (the question itself left out; your own marked "you"). */
export function answersOf(messages, threadId, botId) {
  return (messages || []).filter((m) => m && String(m.id) !== String(threadId)).reverse().map((m) => {
    const fromApp = m.author && String(m.author.id) === String(botId);
    const embed = (m.embeds || [])[0] || {};
    return {
      you: fromApp,
      name: fromApp ? "" : clean((m.author && (m.author.global_name || m.author.username)) || "", 60),
      text: clean(fromApp ? embed.description || m.content : m.content || embed.description || (m.attachments && m.attachments.length ? "(sent a picture)" : ""), 1500),
      at: Math.floor(Date.parse(m.timestamp || "") / 1000) || 0,
    };
  }).filter((a) => a.text);
}

export async function helpList(request, env) {
  const user = await signedIn(request, env);
  if (!user) return out({ error: "not signed in" }, 401);
  const hit = helpCache.get(user.discord_id);
  if (hit && Date.now() - hit.at < 60_000) return out({ threads: hit.threads });
  const { results } = await env.DB.prepare(`SELECT h.thread_id, h.title, h.created_at, s.at AS solved_at FROM help_threads h
      LEFT JOIN help_solved s ON s.thread_id = h.thread_id WHERE h.discord_id = ? AND h.created_at > ? ORDER BY h.created_at DESC LIMIT 5`)
    .bind(user.discord_id, now() - HELP_KEEP_S).all();
  const threads = await Promise.all((results || []).map(async (t) => {
    let answers = [], gone = false;
    try {
      answers = answersOf(await discord(env, "GET", `/channels/${t.thread_id}/messages?limit=50`), t.thread_id, env.DISCORD_APPLICATION_ID);
    } catch (err) {
      gone = err.status === 404 || err.status === 403;   // (deleted by the staff)
    }
    return { id: t.thread_id, title: t.title, created_at: t.created_at, url: threadUrl(env, t.thread_id), answers, gone, solved: Boolean(t.solved_at) };
  }));
  helpCache.set(user.discord_id, { at: Date.now(), threads });
  if (helpCache.size > 500) helpCache.delete(helpCache.keys().next().value);
  return out({ threads });
}

export async function helpReply(threadId, request, env) {
  const user = await signedIn(request, env);
  if (!user) return out({ error: "not signed in" }, 401);
  if (!THREAD_ID.test(threadId)) return out({ error: "bad thread" }, 400);
  const body = await jsonBody(request);
  const answer = text(body && body.text, 1500);
  if (!answer) return out({ error: "Write something first." }, 400);
  const row = await env.DB.prepare("SELECT 1 AS yes FROM help_threads WHERE thread_id = ? AND discord_id = ?").bind(threadId, user.discord_id).first();
  if (!row) return out({ error: "That isn't one of your questions." }, 404);
  if ((await postedToday(env, user.discord_id, "reply")) >= LIMITS.reply) return out({ error: "That's a lot of answers today. Carry on in Discord, or tomorrow." }, 429);
  await discord(env, "POST", `/channels/${threadId}/messages`, {
    embeds: [{ author: { name: `${clean(user.name, 60) || "The player"} (from GD Quiet)` }, description: answer, color: 0x5bc0d8 }],
    allowed_mentions: NO_PINGS,
  });
  await notePost(env, user.discord_id, "reply");
  helpCache.delete(user.discord_id);
  return out({ ok: true });
}

const SOLVED_TAG = /^(solved|answered|resolved|fixed)$/i;

/** "This answered it": the thread gets the forum's Solved tag (a staff-only one is fine: the bot
 *  puts it on) and is closed; anyone can still reopen it by writing in it. */
export async function helpSolved(threadId, request, env) {
  const user = await signedIn(request, env);
  if (!user) return out({ error: "not signed in" }, 401);
  if (!THREAD_ID.test(threadId)) return out({ error: "bad thread" }, 400);
  const row = await env.DB.prepare("SELECT 1 AS yes FROM help_threads WHERE thread_id = ? AND discord_id = ?").bind(threadId, user.discord_id).first();
  if (!row) return out({ error: "That isn't one of your questions." }, 404);
  const f = await forum(env, "help");
  const tag = ((f && f.available_tags) || []).find((t) => t && SOLVED_TAG.test(String(t.name || "").trim()));
  const thread = await discord(env, "GET", `/channels/${threadId}`).catch(() => null);
  if (!thread) return out({ error: "That question was closed in the GD Quiet Discord." }, 404);
  await discord(env, "POST", `/channels/${threadId}/messages`, {
    embeds: [{ description: `${clean(user.name, 60) || "The player"} says this answered it (from GD Quiet). Thanks!`, color: 0x3ba55c }],
    allowed_mentions: NO_PINGS,
  });
  const tags = [...new Set([...(thread.applied_tags || []).map(String), ...(tag ? [String(tag.id)] : [])])].slice(0, 5);
  await discord(env, "PATCH", `/channels/${threadId}`, { applied_tags: tags, archived: true });
  await env.DB.prepare("INSERT OR IGNORE INTO help_solved (thread_id, at) VALUES (?, ?)").bind(threadId, now()).run();
  helpCache.delete(user.discord_id);
  return out({ ok: true });
}

export async function suggestTags(env) {
  const f = env.DISCORD_BOT_TOKEN && env.DISCORD_GUILD_ID ? await forum(env, "suggest").catch(() => null) : null;
  return out({ tags: tagsOf(f) });
}

export async function suggest(request, env) {
  const user = await signedIn(request, env);
  if (!user) return out({ error: "Sign in with Discord first (Settings › Discord account)." }, 401);
  const body = await jsonBody(request);
  if (!body) return out({ error: "bad json" }, 400);
  const title = clean(body.title, 90), idea = text(body.text, 1800);
  if (title.length < 4 || idea.length < 10) return out({ error: "Give it a short name, and say a bit more about it below." }, 400);
  if ((await postedToday(env, user.discord_id, "suggest")) >= LIMITS.suggest) return out({ error: `That's ${LIMITS.suggest} suggestions today. More tomorrow!` }, 429);
  const f = env.DISCORD_BOT_TOKEN && env.DISCORD_GUILD_ID ? await forum(env, "suggest") : null;
  if (!f) return out({ error: "Suggestions from the app aren't set up yet." }, 503);
  const thread = await newThread(env, f, title, {
    content: `Suggested from GD Quiet by <@${user.discord_id}>`,
    embeds: [{ description: idea, color: 0x5bc0d8 }],
  }, pickTag(f, body.tag, ["feature", "idea", "other"]));
  await notePost(env, user.discord_id, "suggest");
  return out({ ok: true, url: threadUrl(env, thread.id) });
}

// ---------------------------------------------------------------- /profile

const fmt = (n) => Math.round(n).toLocaleString("en-US");
const RANKS = ["Developer", "Staff", "Beta Tester"];
export const BOOSTER_MARK = "Booster";

export async function onProfileCommand(it, env) {
  const self = (it.member && it.member.user) || it.user || {};
  const picked = String(((it.data.options || []).find((o) => o.name === "user") || {}).value || "");
  const id = /^\d{5,25}$/.test(picked) ? picked : String(self.id || "");
  const resolved = (it.data && it.data.resolved) || {};
  const target = id === String(self.id) ? self : ((resolved.users || {})[id] || {});
  const name = clean(target.global_name || target.username || "That player", 80);
  let data;
  try {
    data = await rpc(env, "gdquiet_bot_levels", { p_discord_id: id });
  } catch (err) {
    console.error("profile:", String(err && err.message || err));
    return say("Couldn't read the levels just now. Try again in a minute.");
  }
  const mine = id === String(self.id);
  if (!data || !data.levels) return say(mine ? "No GD Quiet levels are synced for your Discord account yet. In GD Quiet, sign in with Discord (Settings › Discord account) and your levels sync."
    : `${name} doesn't have a GD Quiet card (no levels synced).`);
  if (!mine && data.leaderboard !== true) return say(`${name}'s card is private: it shows for players who turned on "Show me on the leaderboard" in GD Quiet.`);
  const s = statsOf(data.levels);
  // Their top role among Developer, Staff and Beta Tester (from the member Discord sent along).
  let rank = "";
  try {
    const m = (resolved.members || {})[id] || (mine ? it.member : null) || {};
    const held = new Set(m.roles || []);
    const names = new Set((await guildRoles(env)).filter((r) => held.has(r.id)).map((r) => r.name));
    rank = [RANKS.find((r) => names.has(r)), m.premium_since ? BOOSTER_MARK : ""].filter(Boolean).join(" · ");
  } catch (_) { /* (no rank shown) */ }
  const demon = s.hardest.find((p) => String(p.difficulty || "").endsWith("_demon"));
  const hardest = s.hardest[0];
  // A supporter's own card colour (picked in GD Quiet), while they still have the perk.
  let color = 0x5bc0d8;
  const pref = await env.DB.prepare("SELECT color FROM profile_prefs WHERE discord_id = ?").bind(id).first().catch(() => null);
  if (pref && /^#[0-9a-f]{6}$/.test(pref.color) && ((await staffStatus(env, id).catch(() => ({}))).perks || []).includes("profile_color")) {
    color = parseInt(pref.color.slice(1), 16);
  }
  return reply({ type: 4, data: { embeds: [{
    author: { name: `${name}${rank ? ` · ${rank}` : ""}` },
    title: "GD Quiet card", color,
    thumbnail: target.avatar ? { url: `https://cdn.discordapp.com/avatars/${id}/${target.avatar}.png?size=128` } : undefined,
    fields: [
      { name: "Hardest demon", value: demon ? `**${clean(demon.name, 60)}** (${DIFF_NAMES[demon.difficulty]})` : "None yet", inline: false },
      ...(!demon && hardest ? [{ name: "Hardest level", value: `**${clean(hardest.name, 60)}** (${DIFF_NAMES[hardest.difficulty] || "?"})`, inline: false }] : []),
      { name: "Levels beaten", value: fmt(s.beaten), inline: true },
      { name: "Demons beaten", value: fmt(s.demons), inline: true },
      { name: "Attempts", value: fmt(s.attempts), inline: true },
    ],
    footer: { text: "From GD Quiet's synced levels: what the player's own GD Quiet counted" },
  }], allowed_mentions: NO_PINGS } });
}

/** (For the tests.) */
export function forgetLinkCaches() {
  forumCache = { at: 0, list: [] };
  helpCache.clear();
}
