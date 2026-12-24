// The weekly challenge: a level the staff pick (/challenge start), and how far each player gets on it
// while it runs. GD Quiet shows it on the Overview; players who turned on "Weekly challenge" in
// GD Quiet (Settings › Discord & levels) send their best % and attempts on it since it started.
//
//   /challenge start level level_id [days]   (Staff, or Manage Server) posts it in that channel; a new
//                                            one ends the one running
//   /challenge queue level level_id [days]   (Staff) the next one: starts by itself when the one running
//                                            ends (posted in the channel it was queued from)
//   /challenge show                          the standings, and what's queued
//   GET  /v1/challenge                       the one running (or that just ended), with the standings
//   POST /v1/challenge/best  { id, best, attempts }   your numbers since it started (Bearer sign-in)
//
// Its message is edited as the standings change, and says the final standings once it's over
// (checked whenever any of the above runs, and by the daily hook). The numbers are what each
// player's own GD Quiet counted: for fun, not proof. Tables: challenges, challenge_entries.

import { discord, NO_PINGS } from "./bot.js";
import { discordUser, guildRoles } from "./staff.js";
import { dmChallengeEnd } from "./notify.js";

export const DAYS = 7;
const SHOW_ENDED_S = 2 * 86400;   // the app still shows the results this long after
const EDIT_EVERY_S = 60;
const EPHEMERAL = 64;
const MANAGE_GUILD = 0x20n;
const ADMIN = 0x8n;

const now = () => Math.floor(Date.now() / 1000);
const clean = (s, n) => String(s ?? "").replace(/[\u0000-\u001f\u007f\u200b-\u200f\u202a-\u202e\u2066-\u2069]+/g, " ").trim().slice(0, n);
const out = (body, status = 200) => new Response(JSON.stringify(body), {
  status, headers: { "Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store" } });
const reply = (body) => new Response(JSON.stringify(body), { headers: { "Content-Type": "application/json" } });
const say = (content) => reply({ type: 4, data: { content, flags: EPHEMERAL, allowed_mentions: NO_PINGS } });
const pct = (n) => `${Math.floor(Number(n) * 100) / 100}%`;

async function current(env, withEnded = true) {
  return env.DB.prepare(`SELECT * FROM challenges WHERE ends_at > ? ORDER BY id DESC LIMIT 1`)
    .bind(withEnded ? now() - SHOW_ENDED_S : now()).first();
}

async function standings(env, id, limit = 10) {
  const { results } = await env.DB.prepare(
    `SELECT discord_id, name, best, attempts FROM challenge_entries WHERE challenge_id = ? AND (best > 0 OR attempts > 0)
      ORDER BY best DESC, attempts ASC, updated_at ASC LIMIT ?`).bind(id, limit).all();
  return results || [];
}

export function challengeEmbed(c, rows, over) {
  const lines = rows.map((r, i) => `**${i + 1}.** ${clean(r.name, 40)} · ${r.best >= 100 ? "beaten" : pct(r.best)} · ${r.attempts.toLocaleString("en-US")} attempts`);
  return {
    author: { name: over ? "Weekly challenge: final standings" : "Weekly challenge" },
    title: `${clean(c.level, 80)}${c.level_id ? ` (ID ${c.level_id})` : ""}`,
    color: over ? 0x3ba55c : 0x5bc0d8,
    description: (over ? `Ended <t:${c.ends_at}:R>.` : `Ends <t:${c.ends_at}:R>. Your best % and attempts since it started count.`)
      + "\n\n" + (lines.join("\n") || "Nobody's on the board yet."),
    footer: { text: over ? "Thanks for playing!" : "To take part: GD Quiet › Settings › Discord & levels › Weekly challenge" },
  };
}

async function editPost(env, c, over = false) {
  if (!c.channel_id || !c.message_id || !env.DISCORD_BOT_TOKEN) return;
  await discord(env, "PATCH", `/channels/${c.channel_id}/messages/${c.message_id}`, { embeds: [challengeEmbed(c, await standings(env, c.id), over)], allowed_mentions: NO_PINGS });
  await env.DB.prepare("UPDATE challenges SET edited_at = ? WHERE id = ?").bind(now(), c.id).run();
}

/** A new challenge (/challenge start: it already ended the one running), posted in its channel. */
async function startChallenge(env, level, levelId, days, channel, by) {
  const t = now();
  const row = await env.DB.prepare("INSERT INTO challenges (level, level_id, starts_at, ends_at, channel_id, created_by) VALUES (?, ?, ?, ?, ?, ?) RETURNING id")
    .bind(level, levelId, t, t + days * 86400, channel, by).first();
  const c = { id: row.id, level, level_id: levelId, starts_at: t, ends_at: t + days * 86400, channel_id: channel };
  await postChallenge(env, c);
  return c;
}

async function postChallenge(env, c) {
  if (!c.channel_id || !env.DISCORD_BOT_TOKEN) return;
  const msg = await discord(env, "POST", `/channels/${c.channel_id}/messages`, { embeds: [challengeEmbed(c, [], false)], allowed_mentions: NO_PINGS });
  if (msg && msg.id) await env.DB.prepare("UPDATE challenges SET message_id = ?, edited_at = ? WHERE id = ?").bind(String(msg.id), now(), c.id).run();
}

/** Nothing running: the next queued challenge starts. Started by one guarded statement (it only adds
 *  the challenge while none is running, and D1 runs writes one at a time), so two requests at the same
 *  moment can't both start one; only the one that did takes it off the queue. */
async function startNext(env) {
  const next = await env.DB.prepare("SELECT * FROM challenge_queue ORDER BY id LIMIT 1").first();
  if (!next) return null;
  const t = now();
  const row = await env.DB.prepare(
    `INSERT INTO challenges (level, level_id, starts_at, ends_at, channel_id, created_by)
     SELECT ?, ?, ?, ?, ?, ? WHERE NOT EXISTS (SELECT 1 FROM challenges WHERE finished = 0 AND ends_at > ?) RETURNING id`)
    .bind(next.level, next.level_id, t, t + next.days * 86400, next.channel_id, next.created_by, t).first();
  if (!row) return null;   // (one is running: started just now by another request, or not over yet)
  await env.DB.prepare("DELETE FROM challenge_queue WHERE id = ?").bind(next.id).run();
  const c = { id: row.id, level: next.level, level_id: next.level_id, starts_at: t, ends_at: t + next.days * 86400, channel_id: next.channel_id };
  await postChallenge(env, c);
  return c;
}

async function queued(env) {
  const { results } = await env.DB.prepare("SELECT level FROM challenge_queue ORDER BY id LIMIT 5").all();
  return (results || []).map((r) => clean(r.level, 60));
}

/** Challenges that are over: the final standings, once (claimed first, so only one request posts them);
 *  then the next queued one starts. */
export async function finishChallenges(env) {
  const done = await finishEnded(env);
  await startNext(env).catch((err) => console.error("challenge queue:", String(err && err.message || err)));
  return done;
}

async function finishEnded(env) {
  const { results } = await env.DB.prepare("SELECT * FROM challenges WHERE finished = 0 AND ends_at <= ?").bind(now()).all();
  let done = 0;
  for (const c of results || []) {
    const claim = await env.DB.prepare("UPDATE challenges SET finished = 1 WHERE id = ? AND finished = 0").bind(c.id).run();
    if (!claim || !claim.meta || claim.meta.changes !== 1) continue;
    done += 1;
    try {
      await editPost(env, c, true);
      await dmChallengeEnd(env, c, await standings(env, c.id, 100)).catch((err) => console.error("challenge DMs:", String(err)));
      const top = (await standings(env, c.id, 3)).filter((r) => r.best > 0);
      if (top.length && c.channel_id && env.DISCORD_BOT_TOKEN) {
        await discord(env, "POST", `/channels/${c.channel_id}/messages`, {
          content: `The weekly challenge on **${clean(c.level, 80)}** is over! ${top.map((r, i) => `${["First", "Second", "Third"][i]}: <@${r.discord_id}> (${r.best >= 100 ? "beaten" : pct(r.best)})`).join(" · ")}`,
          message_reference: c.message_id ? { message_id: c.message_id, fail_if_not_exists: false } : undefined,
          allowed_mentions: NO_PINGS,
        });
      }
    } catch (err) {
      console.error("challenge results:", String(err && err.message || err));
    }
  }
  return done;
}

// ---------------------------------------------------------------- the app

export async function challengeNow(request, env) {
  await finishChallenges(env).catch((err) => console.error("challenge finish:", String(err && err.message || err)));
  const c = await current(env);
  if (!c) return out({ challenge: null });
  const token = (request.headers.get("Authorization") || "").replace(/^Bearer\s+/i, "").trim();
  const user = token ? await discordUser(env, token).catch(() => null) : null;
  const rows = await standings(env, c.id);
  const mine = user ? await env.DB.prepare("SELECT best, attempts FROM challenge_entries WHERE challenge_id = ? AND discord_id = ?").bind(c.id, user.discord_id).first() : null;
  return out({ now: now(), challenge: {
    id: c.id, level: c.level, level_id: c.level_id, starts_at: c.starts_at, ends_at: c.ends_at, over: c.ends_at <= now(),
    standings: rows.map((r) => ({ name: r.name, best: r.best, attempts: r.attempts, you: Boolean(user && r.discord_id === user.discord_id) })),
    you: mine ? { best: mine.best, attempts: mine.attempts } : null,
  } });
}

export async function challengeBest(request, env, ctx) {
  const token = (request.headers.get("Authorization") || "").replace(/^Bearer\s+/i, "").trim();
  const user = await discordUser(env, token);
  if (!user) return out({ error: "Sign in with Discord first (Settings)." }, 401);
  let body;
  try { body = await request.json(); } catch (_) { return out({ error: "bad json" }, 400); }
  const id = Number(body && body.id), best = body && body.best, attempts = body && body.attempts;
  if (!Number.isInteger(id) || typeof best !== "number" || !(best >= 0 && best <= 100)
      || !Number.isInteger(attempts) || attempts < 0 || attempts > 1_000_000) return out({ error: "bad numbers" }, 400);
  const c = await env.DB.prepare("SELECT * FROM challenges WHERE id = ? AND ends_at > ?").bind(id, now()).first();
  if (!c) return out({ error: "That challenge is over." }, 409);
  // (Never down: a PC that knows less, or a second PC, can't lower what was sent.)
  await env.DB.prepare(`INSERT INTO challenge_entries (challenge_id, discord_id, name, best, attempts, updated_at) VALUES (?1, ?2, ?3, ?4, ?5, ?6)
     ON CONFLICT(challenge_id, discord_id) DO UPDATE SET name = excluded.name, best = MAX(best, excluded.best),
       attempts = MAX(attempts, excluded.attempts),
       updated_at = CASE WHEN excluded.best > best THEN excluded.updated_at ELSE updated_at END`)
    .bind(id, user.discord_id, clean(user.name, 40) || "Player", best, attempts, now()).run();
  if (ctx && now() - c.edited_at >= EDIT_EVERY_S) ctx.waitUntil(editPost(env, c).catch((err) => console.error("challenge edit:", String(err && err.message || err))));
  return out({ ok: true });
}

// ---------------------------------------------------------------- /challenge

async function mayStart(env, it) {
  let perms = 0n;
  try { perms = BigInt((it.member && it.member.permissions) || "0"); } catch (_) { perms = 0n; }
  if (perms & (ADMIN | MANAGE_GUILD)) return true;
  const held = new Set((it.member && it.member.roles) || []);
  return (await guildRoles(env)).some((r) => held.has(r.id) && (r.name === "Staff" || r.name === "Developer"));
}

export async function onChallengeCommand(it, env) {
  await finishChallenges(env).catch(() => 0);
  const sub = ((it.data && it.data.options) || [])[0] || {};
  const opt = (name) => String(((sub.options || []).find((o) => o.name === name) || {}).value ?? "").trim();
  if (sub.name === "start" || sub.name === "queue") {
    if (!it.guild_id) return say("Do that in a server.");
    if (!(await mayStart(env, it))) return say("Only staff can start or queue a challenge.");
    const level = clean(opt("level"), 80), levelId = opt("level_id");
    const days = Math.min(14, Math.max(1, Math.floor(Number(opt("days")) || DAYS)));
    if (!level || !/^\d{1,12}$/.test(levelId)) return say("Give the level's name and its ID (the number on its page in Geometry Dash).");
    const by = String((it.member && it.member.user && it.member.user.id) || "");
    const channel = String(it.channel_id || "");
    if (sub.name === "queue") {
      const n = await env.DB.prepare("SELECT COUNT(*) AS n FROM challenge_queue").first();
      if (n && n.n >= 20) return say("That's 20 queued already.");
      await env.DB.prepare("INSERT INTO challenge_queue (level, level_id, days, channel_id, created_by, created_at) VALUES (?, ?, ?, ?, ?, ?)")
        .bind(level, levelId, days, channel, by, now()).run();
      const running = await current(env, false);
      if (!running) {
        await startNext(env);
        return say(`Nothing was running, so **${level}** started now, for ${days} day${days === 1 ? "" : "s"}.`);
      }
      return say(`Queued: **${level}** (${days} day${days === 1 ? "" : "s"}), number ${(n ? n.n : 0) + 1} in line. It starts by itself in this channel when the ones before it end.`);
    }
    // A new one ends the one running (its final standings go out first; the queue waits behind it).
    await env.DB.prepare("UPDATE challenges SET ends_at = ? WHERE ends_at > ? AND finished = 0").bind(now(), now()).run();
    await finishEnded(env);
    await startChallenge(env, level, levelId, days, channel, by);
    return say(`Started: **${level}** for ${days} day${days === 1 ? "" : "s"}. GD Quiet shows it on the Overview.`);
  }
  const c = await current(env);
  const next = await queued(env);
  if (!c) return say(next.length ? `There's no weekly challenge right now. Next up: ${next.join(", ")}.` : "There's no weekly challenge right now.");
  const embed = challengeEmbed(c, await standings(env, c.id), c.ends_at <= now());
  if (next.length) embed.footer = { text: `Next up: ${next.join(", ")}` };
  return reply({ type: 4, data: { embeds: [embed], flags: EPHEMERAL, allowed_mentions: NO_PINGS } });
}
