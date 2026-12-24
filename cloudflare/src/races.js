// Friend races (the Friend race add-on, addons/race): a few friends on one level, each seeing the
// others' best % and attempts. Signed in with Discord (the app's Supabase token, src/staff.js); being
// in the GD Quiet server isn't needed. A race is only seen by people who joined it with its code.
//
//   POST /v1/races              { level, level_id, hours }   start one (you're in it)
//   POST /v1/races/join         { code }
//   POST /v1/races/leave        { code }                     (the last one out ends it)
//   POST /v1/races/sync         { progress: [{ code, best, attempts }] }   your numbers since you joined
// Each answers { now, races }: every race you're in, until KEEP_S after it ended.
//
// From Discord too: /race posts a race with a Join button (joining there is the same as with the
// code in GD Quiet, for the same Discord account), and that message shows the standings as they
// change. When a race ends, its message says the final standings, and the players who asked for it
// (GD Quiet: "DM me race results") get them by DM. Both happen on the next request after the end
// (any race request, or the daily hook).
//
// The numbers are what each player's own GD Quiet counted: for fun between friends, not proof.
// Tables: races, race_members, race_posts (schema.sql). Old ones are removed when a new race starts.

import { discord, NO_PINGS } from "./bot.js";
import { discordUser, staffStatus } from "./staff.js";
import { dmUser } from "./link.js";

export const MAX_ACTIVE = 5;        // races a player can be in at once
export const MAX_MEMBERS = 10;
// Supporters (the big_races perk, src/staff.js): twice as many races, and twice as many players in a race they start.
export const BIG_ACTIVE = 10;
export const BIG_MEMBERS = 20;

async function big(env, discordId) {
  try {
    return ((await staffStatus(env, discordId)).perks || []).includes("big_races");
  } catch (_) {
    return false;
  }
}
const HOURS = [1, 3, 24, 72, 168];
const KEEP_S = 3 * 86400;
const LETTERS = "ABCDEFGHJKMNPQRSTUVWXYZ23456789";   // (no 0/O, 1/I/L)
const CODE = /^[A-HJKMNP-Z2-9]{8}$/;

const now = () => Math.floor(Date.now() / 1000);
const clean = (s, n) => String(s ?? "").replace(/[\u0000-\u001f\u007f\u200b-\u200f\u202a-\u202e\u2066-\u2069]+/g, " ").trim().slice(0, n);
const out = (body, status = 200) => new Response(JSON.stringify(body), {
  status, headers: { "Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store" } });

function newCode() {
  let code = "";
  while (code.length < 8) {
    for (const b of crypto.getRandomValues(new Uint8Array(16))) {
      if (b < 248 && code.length < 8) code += LETTERS[b % 31];   // (248 = 8 x 31: every letter as likely)
    }
  }
  return code;
}

async function refOf(code, id) {   // (who's who between two answers, without giving out Discord ids)
  const bytes = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(`${code}:${id}`));
  return [...new Uint8Array(bytes)].slice(0, 6).map((b) => b.toString(16).padStart(2, "0")).join("");
}

async function racesOf(env, id) {
  const { results } = await env.DB.prepare(
    `SELECT r.code, r.level, r.level_id, r.ends_at, m.discord_id, m.name, m.joined_at, m.best, m.attempts, m.finished_at
       FROM race_members mine JOIN races r ON r.code = mine.code JOIN race_members m ON m.code = r.code
      WHERE mine.discord_id = ? AND r.ends_at > ? ORDER BY r.created_at DESC, m.joined_at`).bind(id, now() - KEEP_S).all();
  const races = new Map();
  for (const row of results || []) {
    let race = races.get(row.code);
    if (!race) {
      race = { code: row.code, level: row.level, level_id: row.level_id, ends_at: row.ends_at, members: [] };
      races.set(row.code, race);
    }
    race.members.push({ ref: await refOf(row.code, row.discord_id), name: row.name, you: row.discord_id === id, joined_at: row.joined_at,
                        best: row.best, attempts: row.attempts, finished_at: row.finished_at });
  }
  return [...races.values()];
}

async function activeCount(env, id) {
  const row = await env.DB.prepare("SELECT COUNT(*) AS n FROM race_members m JOIN races r ON r.code = m.code WHERE m.discord_id = ? AND r.ends_at > ?")
    .bind(id, now()).first();
  return row ? row.n : 0;
}

/** A new race with this player in it: { code } or { error }. */
export async function createRace(env, discordId, name, level, levelId, hours) {
  level = clean(level, 80);
  levelId = /^\d{1,12}$/.test(String(levelId || "")) ? String(levelId) : "";
  if (!level) return { error: "Pick a level to race on." };
  if (!HOURS.includes(hours)) return { error: "Pick how long the race lasts." };
  const most = (await big(env, discordId)) ? BIG_ACTIVE : MAX_ACTIVE;
  if ((await activeCount(env, discordId)) >= most) return { error: `You can be in ${most} races at once. Leave one first.` };
  const t = now(), code = newCode(), old = t - KEEP_S;
  await env.DB.batch([
    env.DB.prepare("DELETE FROM race_members WHERE code IN (SELECT code FROM races WHERE ends_at < ?)").bind(old),
    env.DB.prepare("DELETE FROM race_posts WHERE code IN (SELECT code FROM races WHERE ends_at < ?)").bind(old),
    env.DB.prepare("DELETE FROM races WHERE ends_at < ?").bind(old),
    env.DB.prepare("INSERT INTO races (code, level, level_id, created_at, ends_at) VALUES (?, ?, ?, ?, ?)")
      .bind(code, level, levelId, t, t + hours * 3600),
    env.DB.prepare("INSERT INTO race_members (code, discord_id, name, joined_at) VALUES (?, ?, ?, ?)").bind(code, discordId, name, t),
  ]);
  return { code };
}

async function start(env, user, name, body) {
  return (await createRace(env, user.discord_id, name, body.level, body.level_id, body.hours)).error || "";
}

async function join(env, user, name, body) {
  const code = String(body.code || "").toUpperCase().replace(/[\s-]/g, "");
  return joinRace(env, user.discord_id, name, code);
}

/** Into a race by its code: "" or what's wrong. */
export async function joinRace(env, discordId, name, code) {
  const user = { discord_id: discordId };
  if (!CODE.test(code)) return "That isn't a race code: it's 8 letters and numbers.";
  const race = await env.DB.prepare("SELECT ends_at FROM races WHERE code = ?").bind(code).first();
  if (!race || race.ends_at <= now()) return "There's no race with that code (or it's over).";
  const already = await env.DB.prepare("SELECT 1 AS yes FROM race_members WHERE code = ? AND discord_id = ?").bind(code, user.discord_id).first();
  if (already) return "";
  const most = (await big(env, user.discord_id)) ? BIG_ACTIVE : MAX_ACTIVE;
  if ((await activeCount(env, user.discord_id)) >= most) return `You can be in ${most} races at once. Leave one first.`;
  // A race started by a supporter holds twice as many (its first player is the one who started it).
  const first = await env.DB.prepare("SELECT discord_id FROM race_members WHERE code = ? ORDER BY joined_at, rowid LIMIT 1").bind(code).first();
  const room = first && (await big(env, first.discord_id)) ? BIG_MEMBERS : MAX_MEMBERS;
  // (Counted as it's added: two people joining at once can't both take the last place.)
  const done = await env.DB.prepare(
    `INSERT OR IGNORE INTO race_members (code, discord_id, name, joined_at)
     SELECT ?, ?, ?, ? WHERE (SELECT COUNT(*) FROM race_members WHERE code = ?) < ?`)
    .bind(code, user.discord_id, name, now(), code, room).run();
  return done.meta.changes ? "" : `That race is full (${room} players).`;
}

async function leave(env, user, body) {
  const code = String(body.code || "");
  if (!CODE.test(code)) return "That isn't a race code.";
  await env.DB.batch([
    env.DB.prepare("DELETE FROM race_members WHERE code = ? AND discord_id = ?").bind(code, user.discord_id),
    env.DB.prepare("DELETE FROM races WHERE code = ? AND NOT EXISTS (SELECT 1 FROM race_members WHERE code = ?)").bind(code, code),
  ]);
  return "";
}

async function sync(env, user, body) {
  const t = now();
  for (const p of (Array.isArray(body.progress) ? body.progress : []).slice(0, MAX_ACTIVE)) {
    const code = String((p && p.code) || ""), best = p && p.best, attempts = p && p.attempts;
    if (!CODE.test(code) || typeof best !== "number" || !(best >= 0 && best <= 100)) continue;
    if (!Number.isInteger(attempts) || attempts < 0 || attempts > 1_000_000) continue;
    // (Never down, and nothing after the race is over.)
    await env.DB.prepare(
      `UPDATE race_members SET best = MAX(best, ?1), attempts = MAX(attempts, ?2),
              finished_at = CASE WHEN finished_at IS NULL AND ?1 >= 100 THEN ?3 ELSE finished_at END
        WHERE code = ?4 AND discord_id = ?5 AND (best < ?1 OR attempts < ?2)
          AND EXISTS (SELECT 1 FROM races WHERE code = ?4 AND ends_at > ?3)`)
      .bind(best, attempts, t, code, user.discord_id).run();
  }
  return "";
}

const ACTIONS = { "": start, join, leave: (env, user, _name, body) => leave(env, user, body), sync: (env, user, _name, body) => sync(env, user, body) };

export async function races(action, request, env, ctx) {
  const user = await discordUser(env, (request.headers.get("Authorization") || "").replace(/^Bearer\s+/i, "").trim());
  if (!user) return out({ error: "Sign in with Discord first (Settings)." }, 401);
  let body;
  try { body = await request.json(); } catch (_) { return out({ error: "bad json" }, 400); }
  if (!body || typeof body !== "object") return out({ error: "bad json" }, 400);
  const problem = await ACTIONS[action](env, user, clean(user.name, 40) || "Player", body);
  if (problem) return out({ error: problem }, 400);
  const list = await racesOf(env, user.discord_id);
  // Afterwards: the Discord messages of these races, and any race that has ended meanwhile.
  if (ctx) ctx.waitUntil(afterwards(env, list.map((r) => r.code)).catch((err) => console.error("race posts:", String(err && err.message || err))));
  return out({ now: now(), races: list });
}

// ---------------------------------------------------------------- in Discord: /race, its message, the results

export const EDIT_EVERY_S = 20;
const EPHEMERAL = 64;
const reply = (body) => new Response(JSON.stringify(body), { headers: { "Content-Type": "application/json" } });
const say = (content) => reply({ type: 4, data: { content, flags: EPHEMERAL, allowed_mentions: NO_PINGS } });
const pct = (n) => `${Math.floor(Number(n) * 100) / 100}%`;

async function membersOf(env, code) {
  const { results } = await env.DB.prepare("SELECT discord_id, name, best, attempts, finished_at FROM race_members WHERE code = ? ORDER BY best DESC, attempts ASC, joined_at ASC")
    .bind(code).all();
  return results || [];
}

export function raceEmbed(race, members, over) {
  const lines = members.map((m, i) => `**${i + 1}.** ${clean(m.name, 40)} · ${m.best >= 100 ? "beaten" : pct(m.best)} · ${m.attempts.toLocaleString("en-US")} attempts`);
  return {
    author: { name: over ? "Friend race: final standings" : "Friend race" },
    title: `${clean(race.level, 80)}${race.level_id ? ` (ID ${race.level_id})` : ""}`,
    color: over ? 0x3ba55c : 0x5bc0d8,
    description: (over ? `Ended <t:${race.ends_at}:R>.` : `Code **${race.code}** · ends <t:${race.ends_at}:R>`)
      + "\n\n" + (lines.join("\n") || "Nobody yet."),
    footer: { text: over ? "GG!" : "Join here or with the code, then play it in GD Quiet (Friend race add-on, signed in with Discord)" },
  };
}

const joinButton = (code) => [{ type: 1, components: [{ type: 2, style: 1, label: "Join race", custom_id: `race:join:${code}` }] }];

async function editPost(env, code, over) {
  const post = await env.DB.prepare("SELECT * FROM race_posts WHERE code = ?").bind(code).first();
  if (!post || !post.message_id || !env.DISCORD_BOT_TOKEN) return;
  if (!over && now() - post.edited_at < EDIT_EVERY_S) return;
  const race = await env.DB.prepare("SELECT * FROM races WHERE code = ?").bind(code).first();
  if (!race) return;
  await env.DB.prepare("UPDATE race_posts SET edited_at = ? WHERE code = ?").bind(now(), code).run();
  await discord(env, "PATCH", `/channels/${post.channel_id}/messages/${post.message_id}`, {
    embeds: [raceEmbed(race, await membersOf(env, code), over)], components: over ? [] : joinButton(code), allowed_mentions: NO_PINGS,
  }).catch((err) => { if (err.status !== 404) throw err; });   // (deleted in Discord: fine)
}

async function afterwards(env, codes) {
  for (const code of codes) await editPost(env, code, false);
  await finishRaces(env);
}

/** Races that have ended: the final standings in their message, and DMs for those who asked. Once each. */
export async function finishRaces(env) {
  const { results } = await env.DB.prepare(
    `SELECT r.* FROM races r LEFT JOIN race_posts p ON p.code = r.code
      WHERE r.ends_at <= ? AND r.ends_at > ? AND COALESCE(p.finished, 0) = 0 LIMIT 20`).bind(now(), now() - KEEP_S).all();
  let done = 0;
  for (const race of results || []) {
    await env.DB.prepare("INSERT OR IGNORE INTO race_posts (code) VALUES (?)").bind(race.code).run();
    const claim = await env.DB.prepare("UPDATE race_posts SET finished = 1 WHERE code = ? AND finished = 0").bind(race.code).run();
    if (!claim || !claim.meta || claim.meta.changes !== 1) continue;
    done += 1;
    try {
      await editPost(env, race.code, true);
      const members = await membersOf(env, race.code);
      const { results: want } = await env.DB.prepare(
        `SELECT m.discord_id FROM race_members m JOIN discord_links l ON l.discord_id = m.discord_id WHERE m.code = ? AND l.dm_races = 1`).bind(race.code).all();
      for (const w of want || []) {
        await dmUser(env, w.discord_id, { content: `Your Friend race on **${clean(race.level, 80)}** has ended.`, embeds: [raceEmbed(race, members, true)] });
      }
    } catch (err) {
      console.error("race results:", String(err && err.message || err));
    }
  }
  return done;
}

const who = (it) => (it.member && it.member.user) || it.user || {};
const nameOf = (u) => clean(u.global_name || u.username, 40) || "Player";

export async function onRaceCommand(it, env) {
  const u = who(it);
  if (!it.guild_id || !it.channel_id) return say("Start a race in a server channel.");
  const opt = (name) => ((it.data.options || []).find((o) => o.name === name) || {}).value;
  const made = await createRace(env, String(u.id), nameOf(u), opt("level"), opt("level_id"), Number(opt("hours") || 24));
  if (made.error) return say(made.error);
  const race = await env.DB.prepare("SELECT * FROM races WHERE code = ?").bind(made.code).first();
  const msg = await discord(env, "POST", `/channels/${it.channel_id}/messages`, {
    content: `<@${u.id}> started a Friend race!`, embeds: [raceEmbed(race, await membersOf(env, made.code), false)],
    components: joinButton(made.code), allowed_mentions: NO_PINGS,
  });
  await env.DB.prepare("INSERT OR REPLACE INTO race_posts (code, channel_id, message_id, edited_at, finished) VALUES (?, ?, ?, ?, 0)")
    .bind(made.code, String(it.channel_id), String(msg.id), now()).run();
  return say(`Race started (code **${made.code}**). Play it in GD Quiet with the Friend race add-on, signed in with this Discord account: your runs count from now.`);
}

export async function onRaceButton(it, env, ctx) {
  const m = /^race:join:([A-HJKMNP-Z2-9]{8})$/.exec(String(it.data && it.data.custom_id || ""));
  if (!m) return say("That button doesn't do anything any more.");
  const u = who(it);
  const problem = await joinRace(env, String(u.id), nameOf(u), m[1]);
  if (problem) return say(problem);
  ctx.waitUntil(editPost(env, m[1], false).catch((err) => console.error("race post:", String(err && err.message || err))));
  return say("You're in! Open GD Quiet's Friend race add-on, signed in with this Discord account, and play the level: your runs from now count.");
}
