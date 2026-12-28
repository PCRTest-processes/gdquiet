// GD Quiet and its Discord server, together (the bot's parts that the app talks to).
//
//   POST /v1/addons/test        a Beta Tester (or staff): "works on my PC" or not, for a beta add-on;
//                               posted in #beta-feedback. Enough "works" (TESTS_NEEDED) ticks the add-on's
//                               Tested step (GET /v1/addons/confidence carries the counts)
//   GET  /v1/news               the newest posts in #announcements, for the app's notifications
//   POST /v1/share/completion   a level beaten, posted in #completions (only for players who turned it on)
//   GET  /v1/bug/<ref>/reply    what the staff answered on a bug report, and the whole conversation (Bearer the report's token)
//   POST /v1/bug/<ref>/answer-back   the player's answer to it (same token): in the inbox, and open again for the staff
//   bug reports also go to a staff inbox channel with Fixed / Need more info / Can't reproduce buttons;
//                               a resolved one's posts are deleted again (table bug_posts)
//   /mystats, /level, /leaderboard  the player's synced levels, read from Supabase through a function
//                               that only answers with the BOT_DATA_SECRET (see supabase_bot.sql)
//
// Settings (wrangler.toml [vars]): BETA_FEEDBACK_CHANNEL_ID, ANNOUNCEMENTS_CHANNEL_ID,
// COMPLETIONS_CHANNEL_ID, BUG_INBOX_CHANNEL_ID, DISCORD_GUILD_ID. Secret: BOT_DATA_SECRET.

import { discord, NO_PINGS } from "./bot.js";
import { discordUser, staffStatus } from "./staff.js";
import { roleIds } from "./applications.js";

export const TESTS_NEEDED = 3;
const ADDON_ID = /^[a-z][a-z0-9_]{0,39}$/;
const EPHEMERAL = 64;
const now = () => Math.floor(Date.now() / 1000);
const clean = (s, n) => String(s ?? "").replace(/[\u0000-\u0008\u000b-\u001f]+/g, " ").trim().slice(0, n);
const out = (body, status = 200, headers = {}) => new Response(JSON.stringify(body), {
  status, headers: { "Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store", ...headers } });
const reply = (body) => new Response(JSON.stringify(body), { headers: { "Content-Type": "application/json" } });
const say = (content) => reply({ type: 4, data: { content, flags: EPHEMERAL, allowed_mentions: NO_PINGS } });
const bearer = (request) => (request.headers.get("Authorization") || "").replace(/^Bearer\s+/i, "").trim();
export const DIFF_NAMES = {
  auto: "Auto", easy: "Easy", normal: "Normal", hard: "Hard", harder: "Harder", insane: "Insane",
  easy_demon: "Easy Demon", medium_demon: "Medium Demon", hard_demon: "Hard Demon", insane_demon: "Insane Demon",
  extreme_demon: "Extreme Demon", unrated: "Unrated",
};
const DIFF_RANK = ["unrated", "auto", "easy", "normal", "hard", "harder", "insane", "easy_demon", "medium_demon", "hard_demon", "insane_demon", "extreme_demon"];

// ---------------------------------------------------------------- beta testing

/** How many testers said each add-on works (and doesn't). */
// How many Beta Testers said each add-on works on their PC. Who said it stays private: votes
// only holds the viewer's own answer (their Discord id), or every answer with all (the admin key).
// versions: add-on -> its newest version. An answer about an older one doesn't count for it (nor
// does the viewer's own: they're asked again). An add-on not in there: every answer counts.
export async function testCounts(env, viewer = "", all = false, versions = {}) {
  let results = [];
  try {
    ({ results } = await env.DB.prepare("SELECT addon, tester, version, works FROM addon_tests").all());
  } catch (err) {
    // (No table yet, or D1 trouble: the confidence answer still works, without the counts.)
    console.error("addon tests:", String(err && err.message || err));
    return {};
  }
  const tests = {};
  for (const r of results || []) {
    const t = tests[r.addon] || (tests[r.addon] = { works: 0, broken: 0, needed: TESTS_NEEDED, votes: [] });
    const old = Boolean(versions[r.addon]) && r.version !== versions[r.addon];
    if (!old) { if (r.works) t.works += 1; else t.broken += 1; }
    if (old && !all) continue;
    if (all || (viewer && r.tester === viewer)) t.votes.push({ tester: r.tester, works: Boolean(r.works), version: r.version });
  }
  return tests;
}

export async function addonTest(request, env, ctx, versions = {}) {
  const user = await discordUser(env, bearer(request));
  if (!user) return out({ error: "not signed in" }, 401);
  const who = await staffStatus(env, user.discord_id);
  if (!who.beta_tester && !who.staff) return out({ error: "Only Beta Testers in the GD Quiet Discord can send test results." }, 403);
  let body;
  try { body = await request.json(); } catch (_) { return out({ error: "bad json" }, 400); }
  const addon = String(body && body.addon || "");
  if (!ADDON_ID.test(addon) || typeof body.works !== "boolean") return out({ error: "bad add-on or answer" }, 400);
  const version = clean(body.version, 20);
  const note = clean(body.note, 500);
  const pc = { windows: clean(body.pc && body.pc.windows, 60), app: clean(body.pc && body.pc.app, 20) };
  const old = await env.DB.prepare("SELECT works, version FROM addon_tests WHERE addon = ? AND tester = ?").bind(addon, user.discord_id).first();
  await env.DB.prepare(`INSERT INTO addon_tests (addon, tester, version, works, note, pc, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)
     ON CONFLICT(addon, tester) DO UPDATE SET version = excluded.version, works = excluded.works, note = excluded.note,
       pc = excluded.pc, updated_at = excluded.updated_at`)
    .bind(addon, user.discord_id, version, body.works ? 1 : 0, note, JSON.stringify(pc), now()).run();
  // In #beta-feedback (not again when nothing changed: the same answer for the same version, no note).
  const same = old && Boolean(old.works) === body.works && old.version === version && !note;
  if (!same && env.DISCORD_BOT_TOKEN && env.BETA_FEEDBACK_CHANNEL_ID) {
    const name = clean(body.name || addon, 60);
    ctx.waitUntil(discord(env, "POST", `/channels/${env.BETA_FEEDBACK_CHANNEL_ID}/messages`, {
      embeds: [{
        title: `${name} ${version}: ${body.works ? "works on my PC" : "doesn't work on my PC"}`,
        color: body.works ? 0x3ba55c : 0xed4245,
        description: note || undefined,
        fields: [
          { name: "Tester", value: `<@${user.discord_id}>`, inline: true },
          { name: "Windows", value: pc.windows || "?", inline: true },
          { name: "GD Quiet", value: pc.app || "?", inline: true },
        ],
        footer: { text: "Sent from GD Quiet's Add-ons tab" },
        timestamp: new Date().toISOString(),
      }],
      allowed_mentions: NO_PINGS,
    }).catch((err) => console.error("beta feedback post:", String(err && err.message || err))));
  }
  return out({ ok: true, tests: await testCounts(env, user.discord_id, false, versions) });
}

// ---------------------------------------------------------------- news

let newsCache = { at: 0, items: [] };

/** A Discord message as plain text: mentions and markdown links made readable. */
export function plainText(text) {
  return String(text || "")
    .replace(/<@&?\d+>/g, "")
    .replace(/<#\d+>/g, "")
    .replace(/<a?:(\w+):\d+>/g, ":$1:")
    .replace(/<t:(\d+)(:[a-zA-Z])?>/g, (_, t) => new Date(Number(t) * 1000).toISOString().slice(0, 10))
    .replace(/\[([^\]]+)\]\((https?:\/\/[^)]+)\)/g, "$1 ($2)")
    .replace(/^-#\s*/gm, "")
    .replace(/[ \t]+\n/g, "\n")
    .trim();
}

export async function news(env) {
  if (Date.now() - newsCache.at < 5 * 60_000) return out({ items: newsCache.items }, 200, { "Cache-Control": "public, max-age=300" });
  let items = newsCache.items;
  if (env.DISCORD_BOT_TOKEN && env.ANNOUNCEMENTS_CHANNEL_ID) {
    try {
      const msgs = (await discord(env, "GET", `/channels/${env.ANNOUNCEMENTS_CHANNEL_ID}/messages?limit=10`)) || [];
      items = msgs.map((m) => {
        const e = (m.embeds || [])[0] || {};
        const text = plainText(m.content || [e.title, e.description].filter(Boolean).join("\n"));
        return { id: String(m.id), at: m.timestamp, text: text.slice(0, 600),
                 url: `https://discord.com/channels/${env.DISCORD_GUILD_ID}/${env.ANNOUNCEMENTS_CHANNEL_ID}/${m.id}` };
      }).filter((n) => n.text).slice(0, 5);
    } catch (err) {
      console.error("news:", String(err && err.message || err));
    }
  }
  newsCache = { at: Date.now(), items };
  return out({ items }, 200, { "Cache-Control": "public, max-age=300" });
}

/** (For the tests.) */
export function forgetNews() { newsCache = { at: 0, items: [] }; }

// ---------------------------------------------------------------- completions

export const SHARES_PER_DAY = 20;

/** A player's own text (a level's name), as plain text in a Discord message: "[text](link)" or a
 *  bare address in it is shown as typed, never as something to click. */
export const plainInDiscord = (s) => String(s).replace(/([\\*_~`|<>[\]()#])/g, "\\$1").replace(/:\/\//g, ":\\/\\/");

export async function shareCompletion(request, env) {
  const user = await discordUser(env, bearer(request));
  if (!user) return out({ error: "not signed in" }, 401);
  const who = await staffStatus(env, user.discord_id);
  if (!who.member) return out({ error: "Join the GD Quiet Discord to share your completions there." }, 403);
  if (!env.DISCORD_BOT_TOKEN || !env.COMPLETIONS_CHANNEL_ID) return out({ error: "not set up" }, 503);
  let body;
  try { body = await request.json(); } catch (_) { return out({ error: "bad json" }, 400); }
  const level = clean(body.level, 80);
  if (!level) return out({ error: "which level?" }, 400);
  const levelId = /^\d{1,12}$/.test(String(body.level_id || "")) ? String(body.level_id) : "";
  const key = levelId || level.toLowerCase();
  const day = now() - 86400;
  const recent = await env.DB.prepare("SELECT level FROM bot_shares WHERE discord_id = ? AND at > ?").bind(user.discord_id, day).all();
  const rows = recent.results || [];
  if (rows.some((r) => r.level === key)) return out({ ok: true, posted: false, reason: "already shared today" });
  if (rows.length >= SHARES_PER_DAY) return out({ error: "That's a lot of levels today! Shared again tomorrow." }, 429);
  const diff = DIFF_NAMES[body.difficulty] || "";
  const attempts = Math.max(0, Math.floor(Number(body.attempts) || 0));
  const stars = Math.max(0, Math.floor(Number(body.stars) || 0));
  await discord(env, "POST", `/channels/${env.COMPLETIONS_CHANNEL_ID}/messages`, {
    embeds: [{
      description: `<@${user.discord_id}> beat **${plainInDiscord(level)}**${diff ? ` (${diff})` : ""}${attempts ? ` after ${attempts.toLocaleString("en-US")} attempts` : ""}!`,
      color: String(body.difficulty || "").endsWith("_demon") ? 0xed4245 : 0x5bc0d8,
      fields: [
        ...(levelId ? [{ name: "Level ID", value: levelId, inline: true }] : []),
        ...(stars ? [{ name: "Stars", value: `★${stars}`, inline: true }] : []),
      ],
      footer: { text: "Shared from GD Quiet" },
      timestamp: new Date().toISOString(),
    }],
    allowed_mentions: NO_PINGS,
  });
  await env.DB.prepare("INSERT INTO bot_shares (discord_id, level, at) VALUES (?, ?, ?)").bind(user.discord_id, key, now()).run();
  return out({ ok: true, posted: true });
}

// ---------------------------------------------------------------- bug reports: the staff inbox

const BUG_ANSWERS = {
  fixed: ["Fixed", 0x3ba55c, "Fixed in (version), or what changed"],
  info: ["Need more info", 0xf0b232, "What do you need to know?"],
  norepro: ["Can't reproduce", 0x99aab5, "What you tried (and what might help)"],
};

// Resolved: off the staff's open list, and gone from Discord. ("Need more info" waits for the player.)
const RESOLVED = ["fixed", "norepro"];
// (In a query on bug_reports b.) The player wrote since the last answer: it's open again.
const PLAYER_SINCE = `EXISTS (SELECT 1 FROM bug_messages m
             WHERE m.report_id = b.report_id AND m.who = 'player' AND m.at >= COALESCE(b.replied_at, 0))`;

const answerField = (status, text, by, at) => ({ name: BUG_ANSWERS[status][0], value: `${text || "(no message)"}\n-# by <@${by}> <t:${at}:R>` });

/** The developer's own webhook for bug reports ("": not set, or not one of Discord's). */
export function bugWebhook(env) {
  const url = String(env.BUG_WEBHOOK_URL || "").trim();
  return /^https:\/\/(?:canary\.|ptb\.)?(?:discord|discordapp)\.com\/api\/webhooks\/\d+\/[\w-]+$/.test(url) ? url : "";
}

/** A post about a report, kept to delete it once the report is resolved. `place`: inbox | webhook. */
export async function rememberBugPost(env, ref, message, place) {
  if (message && message.id) await env.DB.prepare("INSERT OR IGNORE INTO bug_posts (message_id, report_id, place) VALUES (?, ?, ?)").bind(String(message.id), ref, place).run();
}

/** Post a bug report in the staff inbox: a new one (from index.js's bugDone), or one that's open again after it was
 *  resolved (`last`: its row, for when it was sent and what the staff answered). Its message's ID, or "". */
export async function postBugToInbox(env, ref, meta, rep, last = null) {
  if (!env.DISCORD_BOT_TOKEN || !env.BUG_INBOX_CHANNEL_ID) return "";
  const short = ref.slice(0, 8);
  const msg = await discord(env, "POST", `/channels/${env.BUG_INBOX_CHANNEL_ID}/messages`, {
    embeds: [{
      title: clean(meta.summary, 250) || "Bug report",
      description: clean(meta.details, 1500) || undefined,
      color: 0x2d7e8f,
      fields: [
        { name: "Version", value: clean(rep.app_version, 40) || "?", inline: true },
        { name: "How often", value: meta.often || "not said", inline: true },
        ...(meta.steps ? [{ name: "Steps", value: clean(meta.steps, 1000) }] : []),
        ...(last && last.status ? [answerField(last.status, last.reply, last.replied_by, last.replied_at)] : []),
      ],
      footer: { text: `Report ${short} · diagnostics and screenshots on /admin` },
      timestamp: (last ? new Date(last.created_at * 1000) : new Date()).toISOString(),
    }],
    components: bugButtons(ref),
    allowed_mentions: NO_PINGS,
  });
  if (!msg || !msg.id) return "";
  await rememberBugPost(env, ref, msg, "inbox");
  await env.DB.prepare("UPDATE bug_reports SET inbox_message = ? WHERE report_id = ?").bind(String(msg.id), ref).run();
  return String(msg.id);
}

/** Delete one post about a report (already deleted by hand is fine). */
async function deleteBugPost(env, id, place) {
  if (place === "webhook") {
    const webhook = bugWebhook(env);
    const resp = webhook ? await fetch(`${webhook}/messages/${id}`, { method: "DELETE" }) : null;   // (no webhook any more: not ours to delete)
    if (resp && !resp.ok && resp.status !== 404) throw new Error(`Discord said ${resp.status}`);
    return;
  }
  try {
    await discord(env, "DELETE", `/channels/${env.BUG_INBOX_CHANNEL_ID}/messages/${id}`);
  } catch (err) {
    if (err.status !== 404) throw err;
  }
}

/** A resolved report goes away from Discord: its message in the staff inbox, the player's answers under it, and the
 *  copy the developer's webhook posted. (It stays in GD Quiet, Staff > Bugs, and on /admin.) */
async function clearBugPosts(env, ref) {
  const { results } = await env.DB.prepare(
    `SELECT message_id, place FROM bug_posts WHERE report_id = ?1
      UNION SELECT inbox_message, 'inbox' FROM bug_reports WHERE report_id = ?1 AND inbox_message IS NOT NULL`).bind(ref).all();
  let gone = 0;
  for (const p of results || []) {
    try {
      await deleteBugPost(env, p.message_id, p.place);
      await env.DB.batch([
        env.DB.prepare("DELETE FROM bug_posts WHERE message_id = ?").bind(p.message_id),
        env.DB.prepare("UPDATE bug_reports SET inbox_message = NULL WHERE report_id = ? AND inbox_message = ?").bind(ref, p.message_id),
      ]);
      gone += 1;
    } catch (err) {   // (still written down: clearResolvedBugs tries again)
      console.error("bug post not deleted:", String(err && err.message || err));
    }
  }
  return gone;
}

/** The Worker's cron: resolved reports that are still in Discord (from before they went away by themselves, or Discord
 *  didn't answer at the time). */
export async function clearResolvedBugs(env) {
  const { results } = await env.DB.prepare(
    `SELECT b.report_id FROM bug_reports b
      WHERE b.status IN (${RESOLVED.map((s) => `'${s}'`).join(", ")}) AND NOT ${PLAYER_SINCE}
        AND (b.inbox_message IS NOT NULL OR EXISTS (SELECT 1 FROM bug_posts p WHERE p.report_id = b.report_id))
      ORDER BY b.replied_at DESC LIMIT 5`).all();
  let gone = 0;
  for (const r of results || []) gone += await clearBugPosts(env, r.report_id);
  return gone;
}

function bugButtons(ref) {
  return [{ type: 1, components: [
    { type: 2, style: 3, label: "Fixed", custom_id: `bug:fixed:${ref}` },
    { type: 2, style: 1, label: "Need more info", custom_id: `bug:info:${ref}` },
    { type: 2, style: 2, label: "Can't reproduce", custom_id: `bug:norepro:${ref}` },
  ] }];
}

async function isStaffMember(env, it) {
  let perms = 0n;
  try { perms = BigInt((it.member && it.member.permissions) || "0"); } catch (_) { perms = 0n; }
  if (perms & 0x8n) return true;
  const ids = await roleIds(env, String(it.guild_id || ""));
  return Boolean(ids.staff && (it.member && it.member.roles || []).includes(ids.staff));
}

/** A button on an inbox message: a form for the answer. */
export async function onBugButton(it, env) {
  const m = /^bug:(fixed|info|norepro):([0-9a-f-]{36})$/.exec(String(it.data && it.data.custom_id || ""));
  if (!m) return say("That button doesn't do anything any more.");
  if (!(await isStaffMember(env, it))) return say("Only staff can answer bug reports.");
  const [label, , placeholder] = BUG_ANSWERS[m[1]];
  return reply({ type: 9, data: {
    custom_id: `bugform:${m[1]}:${m[2]}`,
    title: label,
    components: [{ type: 1, components: [{ type: 4, custom_id: "text", label: "Your answer (the player sees it)", style: 2,
      required: m[1] !== "fixed", max_length: 800, placeholder }] }],
  } });
}

/** The answer was sent: kept for the app to show, the inbox message says it (or goes away: resolved), a DM if we know who. */
export async function onBugForm(it, env, ctx) {
  const m = /^bugform:(fixed|info|norepro):([0-9a-f-]{36})$/.exec(String(it.data && it.data.custom_id || ""));
  if (!m) return say("That form didn't come through.");
  if (!(await isStaffMember(env, it))) return say("Only staff can answer bug reports.");
  const text = clean(((((it.data.components || [])[0] || {}).components || [])[0] || {}).value, 800);
  const by = String((it.member && it.member.user && it.member.user.id) || "");
  const done = await answerBug(env, ctx, m[2], m[1], text, by, it.message || null, it.channel_id);
  if (!done) return say("That report wasn't found.");
  const off = RESOLVED.includes(m[1]) ? " It's off this channel now, and still in GD Quiet under Staff > Bugs." : "";
  return reply({ type: 4, data: { content: `Answered (${BUG_ANSWERS[m[1]][0]}). The player sees it in GD Quiet${done.dm ? " and by DM" : ""}.${off}`, flags: EPHEMERAL } });
}

/** A staff answer to a bug report (from Discord's buttons or the app's Staff tab): kept for the app that sent it, a DM
 *  if the player was signed in. Resolved (Fixed, Can't reproduce): its posts in Discord are deleted; Need more info: the
 *  inbox message says what was asked. Null: no such report. */
export async function answerBug(env, ctx, ref, status, text, by, message = null, channel = null) {
  const [label] = BUG_ANSWERS[status];
  const row = await env.DB.prepare("SELECT * FROM bug_reports WHERE report_id = ?").bind(ref).first();
  if (!row) return null;
  await env.DB.batch([
    env.DB.prepare("UPDATE bug_reports SET status = ?, reply = ?, replied_by = ?, replied_at = ? WHERE report_id = ?").bind(status, text, by, now(), ref),
    env.DB.prepare("INSERT INTO bug_messages (report_id, at, who, status, text, by) VALUES (?, ?, 'staff', ?, ?, ?)").bind(ref, now(), status, text, by),
  ]);
  ctx.waitUntil((async () => {
    try {
      if (RESOLVED.includes(status)) await clearBugPosts(env, ref);
      else await showInInbox(env, ref, row, answerField(status, text, by, now()), BUG_ANSWERS[status][1], message, channel);
    } catch (err) {   // (the player still hears about it)
      console.error("bug inbox:", String(err && err.message || err));
    }
    if (row.discord_id) {
      try {
        const dm = await discord(env, "POST", "/users/@me/channels", { recipient_id: row.discord_id });
        let summary = "";
        try { summary = JSON.parse(row.meta).summary || ""; } catch (_) {}
        await discord(env, "POST", `/channels/${dm.id}/messages`, {
          content: `About your GD Quiet bug report "${clean(summary, 100)}": **${label}**${text ? `\n${text}` : ""}`,
          allowed_mentions: NO_PINGS,
        });
      } catch (_) { /* DMs closed: GD Quiet shows it anyway */ }
    }
  })().catch((err) => console.error("bug answer:", String(err && err.message || err))));
  return { dm: Boolean(row.discord_id) };
}

/** An answer on the inbox message (the one the button was on, or the report's own). */
async function showInInbox(env, ref, row, field, color, message, channel) {
  const chan = channel || env.BUG_INBOX_CHANNEL_ID;
  let msg = message;
  if (!msg && row.inbox_message && chan && env.DISCORD_BOT_TOKEN) {
    msg = await discord(env, "GET", `/channels/${chan}/messages/${row.inbox_message}`).catch(() => null);
  }
  if (!msg || !msg.id || !chan) return;
  const embed = { ...((msg.embeds && msg.embeds[0]) || {}) };
  embed.color = color;
  embed.fields = [...(embed.fields || []).filter((f) => !Object.values(BUG_ANSWERS).some(([l]) => f.name === l)), field];
  await discord(env, "PATCH", `/channels/${chan}/messages/${msg.id}`, { embeds: [embed], components: bugButtons(ref), allowed_mentions: NO_PINGS });
}

// ---------------------------------------------------------------- the app's Staff tab: bug reports

const STAFF_BUGS_MAX = 100;

async function staffOnly(request, env) {
  const user = await discordUser(env, bearer(request));
  if (!user) return [null, out({ error: "not signed in" }, 401)];
  const who = await staffStatus(env, user.discord_id);
  // (An Administrator counts too, as in the app's Staff tab.)
  if (!who.staff && !who.admin) return [null, out({ error: "Only staff in the GD Quiet Discord can see bug reports." }, 403)];
  return [user, null];
}

/** GET /v1/staff/bugs[?show=all]: the reports staff may read (what the inbox shows: the title, what
 *  happened, steps, how often, the version; not the contact, diagnostics or screenshots). Open first. */
export async function staffBugs(request, env) {
  const [, refused] = await staffOnly(request, env);
  if (refused) return refused;
  const all = new URL(request.url).searchParams.get("show") === "all";
  const { results } = await env.DB.prepare(
    `SELECT b.report_id, b.created_at, b.meta, b.status, b.reply, b.replied_by, b.replied_at, b.discord_id, r.app_version
       FROM bug_reports b LEFT JOIN reports r ON r.id = b.report_id
      WHERE b.notified >= 1 ${all ? "" : `AND (b.status IS NULL OR ${PLAYER_SINCE})`}
      ORDER BY b.created_at DESC LIMIT ${STAFF_BUGS_MAX}`).all();
  const talk = await conversations(env, (results || []).map((r) => r.report_id));
  const bugs = (results || []).map((r) => {
    let meta = {};
    try { meta = JSON.parse(r.meta) || {}; } catch (_) {}
    return {
      id: r.report_id, short: r.report_id.slice(0, 8), at: r.created_at, version: clean(r.app_version, 40),
      summary: clean(meta.summary, 250) || "Bug report", details: clean(meta.details, 1500), steps: clean(meta.steps, 1000),
      often: clean(meta.often, 40), signed_in: Boolean(r.discord_id),
      status: r.status || "", label: r.status ? BUG_ANSWERS[r.status][0] : "", reply: r.reply || "", replied_at: r.replied_at || null,
      messages: talk.get(r.report_id) || [],
    };
  });
  return out({ bugs, answers: Object.entries(BUG_ANSWERS).map(([id, [label, , hint]]) => ({ id, label, hint })) });
}

/** POST /v1/staff/bugs/<ref>/answer { status: fixed | info | norepro, text } */
export async function staffBugAnswer(ref, request, env, ctx) {
  const [user, refused] = await staffOnly(request, env);
  if (refused) return refused;
  let body;
  try { body = await request.json(); } catch (_) { return out({ error: "bad json" }, 400); }
  const status = String(body && body.status || "");
  if (!BUG_ANSWERS[status]) return out({ error: "Pick Fixed, Need more info or Can't reproduce." }, 400);
  const text = clean(body.text, 800);
  if (status !== "fixed" && !text) return out({ error: "Say a few words for the player." }, 400);
  const done = await answerBug(env, ctx, ref, status, text, user.discord_id);
  if (!done) return out({ error: "That report wasn't found." }, 404);
  return out({ ok: true, dm: done.dm });
}

async function sha256Hex(text) {
  const bytes = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(String(text)));
  return [...new Uint8Array(bytes)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

/** Each report's conversation, oldest first: { report id: [{ who, label, text, at }] }. */
async function conversations(env, refs) {
  const map = new Map();
  if (!refs.length) return map;
  const { results } = await env.DB.prepare(
    `SELECT report_id, at, who, status, text FROM bug_messages WHERE report_id IN (SELECT value FROM json_each(?)) ORDER BY at, rowid`)
    .bind(JSON.stringify(refs)).all();
  for (const m of results || []) {
    const list = map.get(m.report_id) || [];
    list.push({ who: m.who, label: m.status && BUG_ANSWERS[m.status] ? BUG_ANSWERS[m.status][0] : "", text: m.text, at: m.at });
    map.set(m.report_id, list);
  }
  return map;
}

async function withToken(ref, request, env, fields) {
  const given = bearer(request);
  if (!/^[0-9a-f]{48}$/.test(given)) return null;
  const row = await env.DB.prepare(`SELECT token_hash, ${fields} FROM bug_reports WHERE report_id = ?`).bind(ref).first();
  return row && row.token_hash === (await sha256Hex(given)) ? row : null;
}

/** GET /v1/bug/<ref>/reply: the staff's answer, and the conversation, for the app that sent the report (its token). */
export async function bugReply(ref, request, env) {
  const row = await withToken(ref, request, env, "status, reply, replied_at");
  if (!row) return out({ error: "unauthorized" }, 401);
  return out({ status: row.status || "", label: row.status ? BUG_ANSWERS[row.status][0] : "", reply: row.reply || "", replied_at: row.replied_at || null,
               messages: (await conversations(env, [ref])).get(ref) || [] });
}

export const ANSWER_BACK_PER_DAY = 10;

/** POST /v1/bug/<ref>/answer-back { text }: the player answers the staff (it opens again for them). */
export async function bugAnswerBack(ref, request, env, ctx) {
  const row = await withToken(ref, request, env, "status");
  if (!row) return out({ error: "unauthorized" }, 401);
  if (!row.status) return out({ error: "Nobody has answered this report yet." }, 409);
  let body;
  try { body = await request.json(); } catch (_) { return out({ error: "bad json" }, 400); }
  const text = clean(body && body.text, 1500);
  if (!text) return out({ error: "Write something first." }, 400);
  const sent = await env.DB.prepare("SELECT COUNT(*) AS n FROM bug_messages WHERE report_id = ? AND who = 'player' AND at > ?").bind(ref, now() - 86400).first();
  if (sent && sent.n >= ANSWER_BACK_PER_DAY) return out({ error: "That's a lot of answers today. Carry on tomorrow." }, 429);
  await env.DB.prepare("INSERT INTO bug_messages (report_id, at, who, text) VALUES (?, ?, 'player', ?)").bind(ref, now(), text).run();
  if (env.DISCORD_BOT_TOKEN && env.BUG_INBOX_CHANNEL_ID) {
    ctx.waitUntil(answerBackToInbox(env, ref, text).catch((err) => console.error("bug answer-back:", String(err && err.message || err))));
  }
  return out({ ok: true, messages: (await conversations(env, [ref])).get(ref) || [] });
}

/** The player's answer in the staff inbox, under its report (posted there again if it was resolved, so gone). */
async function answerBackToInbox(env, ref, text) {
  const row = await env.DB.prepare("SELECT b.*, r.app_version FROM bug_reports b LEFT JOIN reports r ON r.id = b.report_id WHERE b.report_id = ?").bind(ref).first();
  let meta = {};
  try { meta = JSON.parse(row.meta) || {}; } catch (_) {}
  const under = row.inbox_message || await postBugToInbox(env, ref, meta, row, row);
  const msg = await discord(env, "POST", `/channels/${env.BUG_INBOX_CHANNEL_ID}/messages`, {
    embeds: [{ author: { name: "The player answered" }, description: text, color: 0x2d7e8f, footer: { text: `Report ${ref.slice(0, 8)}` } }],
    ...(under ? { message_reference: { message_id: under, fail_if_not_exists: false } } : {}),
    components: bugButtons(ref),
    allowed_mentions: NO_PINGS,
  });
  await rememberBugPost(env, ref, msg, "inbox");
}

/** The player's Discord account on a new bug report (they were signed in): for the DM later. */
export async function bugAccount(env, ref, token) {
  const user = await discordUser(env, token).catch(() => null);
  if (user) await env.DB.prepare("UPDATE bug_reports SET discord_id = ? WHERE report_id = ?").bind(user.discord_id, ref).run();
}

// ---------------------------------------------------------------- /mystats, /level, /leaderboard

export async function rpc(env, fn, args) {
  if (!env.SUPABASE_URL || !env.SUPABASE_KEY || !env.BOT_DATA_SECRET) throw new Error("not set up");
  const resp = await fetch(`${env.SUPABASE_URL}/rest/v1/rpc/${fn}`, {
    method: "POST",
    headers: { "apikey": env.SUPABASE_KEY, "Content-Type": "application/json", "User-Agent": "GDQuiet-Bot" },
    body: JSON.stringify({ p_secret: env.BOT_DATA_SECRET, ...args }),
  });
  if (!resp.ok) throw new Error(`Supabase said ${resp.status}`);
  return resp.json();
}

const num = (v) => (typeof v === "number" && Number.isFinite(v) ? v : Number(v) || 0);
export const bestOf = (p) => Math.max(num(p.gd_best), num(p.best_percent));
export const attemptsOf = (p) => Math.max(num(p.gd_attempts), num(p.attempts));

/** A player's synced levels, summed up. */
export function statsOf(levels) {
  const list = Object.values(levels || {}).filter((p) => p && typeof p === "object" && p.name);
  const beaten = list.filter((p) => bestOf(p) >= 100);
  const demons = beaten.filter((p) => String(p.difficulty || "").endsWith("_demon"));
  const rank = (p) => DIFF_RANK.indexOf(String(p.difficulty || "")) * 100 + num(p.stars);
  const hardest = beaten.slice().sort((a, b) => rank(b) - rank(a)).slice(0, 3);
  return { levels: list.length, beaten: beaten.length, demons: demons.length,
           attempts: list.reduce((s, p) => s + attemptsOf(p), 0), hardest };
}

const fmt = (n) => Math.round(n).toLocaleString("en-US");
const NOT_SYNCED = "No GD Quiet levels are synced for your Discord account yet. In GD Quiet, sign in with Discord (Settings › Discord account) and your levels sync.";

export async function onStatsCommand(it, env) {
  const name = it.data && it.data.name;
  const user = (it.member && it.member.user) || it.user || {};
  try {
    if (name === "leaderboard") {
      const rows = ((await rpc(env, "gdquiet_bot_leaderboard", {})) || []).slice(0, 10);
      // (Boosting the GD Quiet Discord: a mark by the name. Asked per player, kept a few minutes.)
      const boosting = await Promise.all(rows.map((r) => staffStatus(env, String(r.discord_id)).then((w) => w.booster).catch(() => false)));
      const lines = rows.map((r, i) => `**${i + 1}.** <@${r.discord_id}>${boosting[i] ? " (Booster)" : ""} · ${fmt(r.demons)} demons · ${fmt(r.beaten)} levels beaten`);
      return reply({ type: 4, data: { embeds: [{
        title: "GD Quiet leaderboard", color: 0x5bc0d8,
        description: lines.join("\n") || "Nobody is on it yet.",
        footer: { text: "Only players who turned on \"Show me on the leaderboard\" in GD Quiet (Settings › Discord & levels)." },
      }], allowed_mentions: NO_PINGS } });
    }
    const data = await rpc(env, "gdquiet_bot_levels", { p_discord_id: String(user.id || "") });
    if (!data || !data.levels) return say(NOT_SYNCED);
    if (name === "mystats") {
      const s = statsOf(data.levels);
      if (!s.levels) return say(NOT_SYNCED);
      const hard = s.hardest.map((p) => `**${clean(p.name, 60)}** (${DIFF_NAMES[p.difficulty] || "?"})`).join(", ");
      return reply({ type: 4, data: { embeds: [{
        author: { name: clean(user.global_name || user.username || "Your stats", 80) },
        title: "GD Quiet stats", color: 0x5bc0d8,
        fields: [
          { name: "Levels beaten", value: fmt(s.beaten), inline: true },
          { name: "Demons beaten", value: fmt(s.demons), inline: true },
          { name: "Attempts", value: fmt(s.attempts), inline: true },
          ...(hard ? [{ name: "Hardest", value: hard }] : []),
        ],
        footer: { text: `${fmt(s.levels)} levels synced from GD Quiet` },
      }], allowed_mentions: NO_PINGS } });
    }
    if (name === "level") {
      const q = String(((it.data.options || []).find((o) => o.name === "name") || {}).value || "").trim().toLowerCase();
      const list = Object.values(data.levels).filter((p) => p && p.name);
      const found = list.find((p) => String(p.name).toLowerCase() === q) || list.find((p) => String(p.name).toLowerCase().includes(q));
      if (!found) return say(`"${clean(q, 60)}" isn't one of your synced levels.`);
      const best = bestOf(found);
      return reply({ type: 4, data: { embeds: [{
        title: clean(found.name, 100), color: String(found.difficulty || "").endsWith("_demon") ? 0xed4245 : 0x5bc0d8,
        description: [DIFF_NAMES[found.difficulty] && `${num(found.stars) ? `★${num(found.stars)} ` : ""}${DIFF_NAMES[found.difficulty]}`,
                      found.level_id && `ID ${clean(found.level_id, 12)}`].filter(Boolean).join(" · ") || undefined,
        fields: [
          { name: "Best", value: best >= 100 ? "100% (beaten)" : `${Math.floor(best * 100) / 100}%`, inline: true },
          { name: "Attempts", value: fmt(attemptsOf(found)), inline: true },
          ...(num(found.gd_practice_best) ? [{ name: "Practice", value: `${num(found.gd_practice_best)}%`, inline: true }] : []),
        ],
        footer: { text: `${clean(user.global_name || user.username || "", 80)} · synced from GD Quiet` },
      }], allowed_mentions: NO_PINGS } });
    }
  } catch (err) {
    console.error("stats command:", name, String(err && err.message || err));
    return say("Couldn't read your levels just now. Try again in a minute.");
  }
  return say("That isn't something I know.");
}
