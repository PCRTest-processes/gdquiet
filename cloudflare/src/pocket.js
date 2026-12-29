// GD Quiet from Discord, on the phone say:
//
//   /goal <level> [percent] [days]   a goal in your GD Quiet's Goals (one of your synced levels); a DM
//                                    from the bot once you reach it: POST /v1/goals/reached { id }
//   /remind <text>                   shown in GD Quiet once you're in Geometry Dash
//   /compare <user> [level]          your levels next to theirs: only for friends (src/friends.js), or
//                                    someone on the leaderboard
//
// /goal and /remind wait in the player's inbox (table app_inbox) until their GD Quiet picks them up.

import { NO_PINGS } from "./bot.js";
import { discordUser } from "./staff.js";
import { dmUser } from "./link.js";
import { rpc, statsOf, DIFF_NAMES, bestOf, attemptsOf } from "./community.js";
import { tellLine } from "./line.js";
import { areFriends, clean, nameOf, picked, say, whoIs } from "./friends.js";

export const MAX_WAITING = 10;   // goals and reminders GD Quiet hasn't picked up yet, each
const now = () => Math.floor(Date.now() / 1000);
const plain = (s, n = 80) => clean(s, n).replace(/[\\*_~`|>\[\]#@<]/g, "\\$&");
const reply = (body) => new Response(JSON.stringify(body), { headers: { "Content-Type": "application/json" } });
const out = (body, status = 200) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store" } });
const option = (it, name) => (((it.data && it.data.options) || []).find((o) => o.name === name) || {}).value;
const pct = (v) => (v >= 100 ? "beaten" : v > 0 ? `${Math.floor(v * 100) / 100}%` : "not played");
const fmt = (n) => Math.round(n).toLocaleString("en-US");
const NOT_SYNCED = "No GD Quiet levels are synced for your Discord account yet. In GD Quiet, sign in with Discord (Settings › Discord account) and your levels sync.";

/** A synced level by its name (the whole name first, then a part of it) or ID: [key, level]. */
export function findLevel(levels, asked) {
  const q = clean(asked, 80).toLowerCase();
  const all = Object.entries(levels || {}).filter(([, p]) => p && p.name);
  return (q && (all.find(([, p]) => String(p.name).toLowerCase() === q || String(p.level_id || "") === q)
    || all.find(([, p]) => String(p.name).toLowerCase().includes(q)))) || null;
}

async function wait(env, id, kind, body) {
  const n = await env.DB.prepare("SELECT COUNT(*) AS n FROM app_inbox WHERE discord_id = ? AND kind = ? AND done_at IS NULL").bind(id, kind).first();
  if (n && n.n >= MAX_WAITING) return false;
  await env.DB.prepare("INSERT INTO app_inbox (id, discord_id, kind, from_id, body, at) VALUES (?, ?, ?, '', ?, ?)")
    .bind(crypto.randomUUID(), id, kind, JSON.stringify(body), now()).run();
  await tellLine(env, id);
  return true;
}
const FULL = `${MAX_WAITING} are waiting for your GD Quiet already. Open it (signed in with Discord) and it picks them up.`;

export async function onGoalCommand(it, env) {
  const id = String(whoIs(it).id || "");
  const data = await rpc(env, "gdquiet_bot_levels", { p_discord_id: id });
  if (!data || !data.levels) return say(NOT_SYNCED);
  const found = findLevel(data.levels, option(it, "level"));
  if (!found) return say(`"${plain(option(it, "level"), 60)}" isn't one of your synced levels.`);
  const [key, level] = found;
  const target = Math.max(1, Math.min(100, Number(option(it, "percent")) || 100));
  if (bestOf(level) >= target) return say(`You've got ${pct(bestOf(level))} on **${plain(level.name)}** already.`.replace("got beaten on", "beaten"));
  const days = Math.max(0, Math.min(365, Number(option(it, "days")) || 0));
  if (!(await wait(env, id, "goal", { key, name: clean(level.name, 120), level_id: String(level.level_id || ""), target, days }))) return say(FULL);
  return say(`Goal set: **${target >= 100 ? `beat ${plain(level.name)}` : `${target}% on ${plain(level.name)}`}**${days ? ` within ${days} day${days === 1 ? "" : "s"}` : ""}. `
    + "It's in GD Quiet's Goals as soon as GD Quiet is open, and I DM you when you reach it.");
}

/** The app: a goal set with /goal was reached. The bot tells the player, once. */
export async function goalReached(request, env) {
  const user = await discordUser(env, (request.headers.get("Authorization") || "").replace(/^Bearer\s+/i, "").trim());
  if (!user) return out({ error: "not signed in" }, 401);
  const body = await request.json().catch(() => null);
  const id = String((body && body.id) || "");
  const done = await env.DB.prepare("UPDATE app_inbox SET told = 1 WHERE id = ? AND discord_id = ? AND kind = 'goal' AND told = 0").bind(id, user.discord_id).run();
  if (!done.meta.changes) return out({ ok: true, told: false });
  const goal = JSON.parse((await env.DB.prepare("SELECT body FROM app_inbox WHERE id = ?").bind(id).first()).body);
  const told = await dmUser(env, user.discord_id, { content: `You reached your goal: **${goal.target >= 100 ? `beat ${plain(goal.name)}` : `${goal.target}% on ${plain(goal.name)}`}**. GG!` });
  return out({ ok: true, told });
}

export async function onRemindCommand(it, env) {
  const text = clean(option(it, "text"), 200);
  if (!text) return say("Write what to remind you of.");
  if (!(await wait(env, String(whoIs(it).id || ""), "remind", { text }))) return say(FULL);
  return say("OK. GD Quiet shows you that the next time you're in Geometry Dash (it has to be signed in with Discord).");
}

export async function onCompareCommand(it, env) {
  const user = whoIs(it);
  const me = { id: String(user.id || ""), name: nameOf(user) };
  const { them, problem } = picked(it, (it.data && it.data.options) || [], me);
  if (problem) return say(problem);
  const [mine, theirs, friends] = await Promise.all([rpc(env, "gdquiet_bot_levels", { p_discord_id: me.id }), rpc(env, "gdquiet_bot_levels", { p_discord_id: them.id }), areFriends(env, me.id, them.id)]);
  if (!mine || !mine.levels) return say(NOT_SYNCED);
  if (!friends && !(theirs && theirs.leaderboard === true)) return say(`You can compare with friends, and with players on the leaderboard. Ask ${plain(them.name)} with \`/friend add\`.`);
  if (!theirs || !theirs.levels) return say(`${plain(them.name)} has no levels synced from GD Quiet.`);
  // (Someone who isn't on the leaderboard: only the one who asked sees it, not the whole channel.)
  const quiet = theirs.leaderboard === true && mine.leaderboard === true ? {} : { flags: 64 };
  const show = (embed) => reply({ type: 4, data: { ...quiet, embeds: [{ color: 0x5bc0d8, ...embed }], allowed_mentions: NO_PINGS } });
  // The same level of theirs: by its ID, or by its name when one of the two has no ID. (Looked up: there can be thousands.)
  const ids = new Map(), names = new Map(), noId = new Map(), low = (p) => String(p.name).toLowerCase();
  for (const q of Object.values(theirs.levels)) {
    if (!q || !q.name) continue;
    for (const [map, k] of [q.level_id ? [ids, String(q.level_id)] : [noId, low(q)], [names, low(q)]]) if (!map.has(k)) map.set(k, q);
  }
  const same = (p) => (p.level_id ? ids.get(String(p.level_id)) || noId.get(low(p)) : names.get(low(p)));
  const asked = option(it, "level");
  if (asked) {
    const found = findLevel(mine.levels, asked) || findLevel(theirs.levels, asked);
    if (!found) return say(`Neither of you has "${plain(asked, 60)}" in GD Quiet.`);
    const pair = findLevel(mine.levels, asked) ? [found[1], same(found[1])] : [null, found[1]];
    const one = (p) => (p ? `${pct(bestOf(p))}\n${fmt(attemptsOf(p))} attempts` : "not played");
    return show({ title: clean(found[1].name, 100), description: DIFF_NAMES[found[1].difficulty] || undefined,
      fields: [{ name: me.name, value: one(pair[0]), inline: true }, { name: them.name, value: one(pair[1]), inline: true }] });
  }
  const [a, b] = [statsOf(mine.levels), statsOf(theirs.levels)];
  const hardest = (s) => (s.hardest[0] ? `${plain(s.hardest[0].name, 40)} (${DIFF_NAMES[s.hardest[0].difficulty] || "?"})` : "none yet");
  const card = (s) => `${fmt(s.beaten)} levels beaten\n${fmt(s.demons)} demons beaten\n${fmt(s.attempts)} attempts\nHardest: ${hardest(s)}`;
  const both = Object.values(mine.levels).filter((p) => p && p.name && bestOf(p) > 0).map((p) => [p, same(p)]).filter(([, q]) => q && bestOf(q) > 0)
    .sort(([p, q], [r, s]) => Math.min(attemptsOf(r), attemptsOf(s)) - Math.min(attemptsOf(p), attemptsOf(q)));
  return show({ title: `${me.name} and ${them.name}`, fields: [
    { name: me.name, value: card(a), inline: true }, { name: them.name, value: card(b), inline: true },
    ...(both.length ? [{ name: `Levels you both played (${both.length})`, value: both.slice(0, 8).map(([p, q]) => `**${plain(p.name, 40)}:** ${pct(bestOf(p))} / ${pct(bestOf(q))}`).join("\n") }] : []),
  ], footer: { text: "From GD Quiet's synced levels" } });
}
