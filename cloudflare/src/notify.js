// DMs for players who asked for them in GD Quiet (Settings > Discord & levels), so they hear about
// things even with GD Quiet closed: someone answered their help question, the weekly challenge ended
// (with their place), a new GD Quiet version, news posted in #announcements. (Add-on updates and race
// results: src/link.js and src/races.js.) Kept in dm_more, set through POST /v1/discord/link.
//
// Answers in #help and new #announcements posts happen in Discord, which only tells the bot about
// commands and buttons, so the Worker looks every few minutes (its cron, wrangler.toml), and also
// wraps up ended races and challenges then, and deletes resolved bug reports still in Discord.

import { discord, NO_PINGS, recheckStatus } from "./bot.js";
import { dmUser } from "./link.js";
import { finishRaces } from "./races.js";
import { finishChallenges } from "./challenge.js";
import { clearResolvedBugs } from "./community.js";
import { tidyInbox } from "./friends.js";

export const KINDS = ["help", "challenge", "updates", "news"];
export const DM_MAX = 200;      // DMs sent for one post at most
const HELP_THREADS_MAX = 20;    // threads looked at each run
const HELP_KEEP_S = 30 * 86400;
const now = () => Math.floor(Date.now() / 1000);
const clean = (s, n) => String(s ?? "").replace(/[\u0000-\u0008\u000b-\u001f]+/g, " ").trim().slice(0, n);

/** Which of these a player wants (from GD Quiet's link body). */
export async function saveDmPrefs(env, discordId, body) {
  const want = Object.fromEntries(KINDS.map((k) => [k, body && body[`dm_${k}`] === true ? 1 : 0]));
  await env.DB.prepare(`INSERT INTO dm_more (discord_id, help, challenge, updates, news, updated_at) VALUES (?, ?, ?, ?, ?, ?)
     ON CONFLICT(discord_id) DO UPDATE SET help = excluded.help, challenge = excluded.challenge, updates = excluded.updates,
       news = excluded.news, updated_at = excluded.updated_at`)
    .bind(discordId, want.help, want.challenge, want.updates, want.news, now()).run();
}

export async function wants(env, kind, discordId) {
  if (!KINDS.includes(kind)) return false;
  const row = await env.DB.prepare(`SELECT ${kind} AS on_ FROM dm_more WHERE discord_id = ?`).bind(discordId).first();
  return Boolean(row && row.on_);
}

async function everyone(env, kind) {
  const { results } = await env.DB.prepare(`SELECT discord_id FROM dm_more WHERE ${kind} = 1 LIMIT ${DM_MAX}`).all();
  return (results || []).map((r) => r.discord_id);
}

/** A new GD Quiet version (bot.js announceReleases): DMed to those who asked. */
export async function dmUpdate(env, embed) {
  let sent = 0;
  for (const id of await everyone(env, "updates")) {
    if (await dmUser(env, id, { content: "A new version of GD Quiet is out. It updates itself when you open it.", embeds: [embed] })) sent += 1;
  }
  return sent;
}

/** New posts in #announcements since the last look: DMed to those who asked (the first look only remembers). */
export async function checkNews(env) {
  if (!env.DISCORD_BOT_TOKEN || !env.ANNOUNCEMENTS_CHANNEL_ID) return 0;
  const msgs = (await discord(env, "GET", `/channels/${env.ANNOUNCEMENTS_CHANNEL_ID}/messages?limit=5`)) || [];
  if (!msgs.length) return 0;
  const newest = String(msgs[0].id);
  const seen = await env.DB.prepare("SELECT value FROM bot_state WHERE key = 'news_dmed'").first();
  await env.DB.prepare("INSERT INTO bot_state (key, value) VALUES ('news_dmed', ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value").bind(newest).run();
  if (!seen) return 0;
  const fresh = msgs.filter((m) => BigInt(m.id) > BigInt(seen.value)).reverse();
  if (!fresh.length) return 0;
  const people = await everyone(env, "news");
  let sent = 0;
  for (const m of fresh.slice(-3)) {
    const e = (m.embeds || [])[0] || {};
    const text = clean(m.content || [e.title, e.description].filter(Boolean).join("\n"), 1800);
    if (!text) continue;
    const link = `https://discord.com/channels/${env.DISCORD_GUILD_ID}/${env.ANNOUNCEMENTS_CHANNEL_ID}/${m.id}`;
    for (const id of people) {
      if (await dmUser(env, id, { content: `News from the GD Quiet Discord:\n${text}\n-# ${link}` })) sent += 1;
    }
  }
  return sent;
}

/** Answers in the help threads of players who asked for a DM: someone other than them and the bot. */
export async function checkHelpAnswers(env) {
  if (!env.DISCORD_BOT_TOKEN) return 0;
  const { results } = await env.DB.prepare(
    `SELECT h.thread_id, h.discord_id, h.title, s.last_message FROM help_threads h
       JOIN dm_more d ON d.discord_id = h.discord_id AND d.help = 1
       LEFT JOIN help_seen s ON s.thread_id = h.thread_id
       LEFT JOIN help_solved v ON v.thread_id = h.thread_id
      WHERE h.created_at > ? AND v.thread_id IS NULL ORDER BY h.created_at DESC LIMIT ${HELP_THREADS_MAX}`).bind(now() - HELP_KEEP_S).all();
  let sent = 0;
  for (const t of results || []) {
    try {
      const thread = await discord(env, "GET", `/channels/${t.thread_id}`);
      const last = String((thread && thread.last_message_id) || "");
      if (!last || last === t.last_message) continue;
      const remember = () => env.DB.prepare("INSERT INTO help_seen (thread_id, last_message) VALUES (?, ?) ON CONFLICT(thread_id) DO UPDATE SET last_message = excluded.last_message")
        .bind(t.thread_id, last).run();
      if (!t.last_message) { await remember(); continue; }   // (the first look: only remembered)
      const msgs = (await discord(env, "GET", `/channels/${t.thread_id}/messages?after=${t.last_message}&limit=10`)) || [];
      const theirs = msgs.filter((m) => m && m.author && !m.author.bot && String(m.author.id) !== String(t.discord_id)
                                         && String(m.author.id) !== String(env.DISCORD_APPLICATION_ID));
      await remember();
      if (!theirs.length) continue;
      const m = theirs.sort((a, b) => (BigInt(a.id) < BigInt(b.id) ? -1 : 1)).pop();
      const who = clean(m.author.global_name || m.author.username, 60) || "Someone";
      if (await dmUser(env, t.discord_id, {
        content: `${who} answered your question "${clean(t.title, 80)}" in the GD Quiet Discord:\n${clean(m.content, 1500) || "(see the thread)"}\n-# https://discord.com/channels/${env.DISCORD_GUILD_ID}/${t.thread_id} · GD Quiet shows it too`,
      })) sent += 1;
    } catch (err) {
      console.error("help answers:", String(err && err.message || err));
    }
  }
  return sent;
}

/** The weekly challenge ended: each player who asked gets their place (challenge.js). */
export async function dmChallengeEnd(env, c, rows) {
  let sent = 0;
  for (const [i, r] of rows.entries()) {
    if (!(await wants(env, "challenge", r.discord_id))) continue;
    const pct = r.best >= 100 ? "beat it" : `got ${Math.floor(r.best * 100) / 100}%`;
    if (await dmUser(env, r.discord_id, { content: `The weekly challenge on **${clean(c.level, 80)}** is over: you came **${i + 1}** of ${rows.length} (you ${pct} in ${r.attempts.toLocaleString("en-US")} attempts).` })) sent += 1;
  }
  return sent;
}

/** Every few minutes (the Worker's cron): races and challenges that ended, help answers, news, resolved bugs,
 *  and the status channel while an incident is open or only just changed. */
export async function everyFewMinutes(env) {
  const out = {};
  for (const [name, job] of [["races", finishRaces], ["challenges", finishChallenges], ["help", checkHelpAnswers], ["news", checkNews],
                             ["bugs", clearResolvedBugs], ["status", recheckStatus], ["inbox", tidyInbox]]) {
    try {
      out[name] = await job(env);
    } catch (err) {
      console.error(`cron ${name}:`, String(err && err.message || err));
      out[name] = "failed";
    }
  }
  return out;
}
