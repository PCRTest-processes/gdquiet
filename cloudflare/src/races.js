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
// The numbers are what each player's own GD Quiet counted: for fun between friends, not proof.
// Tables: races, race_members (schema.sql). Old ones are removed when a new race starts.

import { discordUser } from "./staff.js";

export const MAX_ACTIVE = 5;        // races a player can be in at once
export const MAX_MEMBERS = 10;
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

async function start(env, user, name, body) {
  const level = clean(body.level, 80);
  const levelId = /^\d{1,12}$/.test(String(body.level_id || "")) ? String(body.level_id) : "";
  if (!level) return "Pick a level to race on.";
  if (!HOURS.includes(body.hours)) return "Pick how long the race lasts.";
  if ((await activeCount(env, user.discord_id)) >= MAX_ACTIVE) return `You can be in ${MAX_ACTIVE} races at once. Leave one first.`;
  const t = now(), code = newCode(), old = t - KEEP_S;
  await env.DB.batch([
    env.DB.prepare("DELETE FROM race_members WHERE code IN (SELECT code FROM races WHERE ends_at < ?)").bind(old),
    env.DB.prepare("DELETE FROM races WHERE ends_at < ?").bind(old),
    env.DB.prepare("INSERT INTO races (code, level, level_id, created_at, ends_at) VALUES (?, ?, ?, ?, ?)")
      .bind(code, level, levelId, t, t + body.hours * 3600),
    env.DB.prepare("INSERT INTO race_members (code, discord_id, name, joined_at) VALUES (?, ?, ?, ?)").bind(code, user.discord_id, name, t),
  ]);
  return "";
}

async function join(env, user, name, body) {
  const code = String(body.code || "").toUpperCase().replace(/[\s-]/g, "");
  if (!CODE.test(code)) return "That isn't a race code: it's 8 letters and numbers.";
  const race = await env.DB.prepare("SELECT ends_at FROM races WHERE code = ?").bind(code).first();
  if (!race || race.ends_at <= now()) return "There's no race with that code (or it's over).";
  const already = await env.DB.prepare("SELECT 1 AS yes FROM race_members WHERE code = ? AND discord_id = ?").bind(code, user.discord_id).first();
  if (already) return "";
  if ((await activeCount(env, user.discord_id)) >= MAX_ACTIVE) return `You can be in ${MAX_ACTIVE} races at once. Leave one first.`;
  // (Counted as it's added: two people joining at once can't both take the last place.)
  const done = await env.DB.prepare(
    `INSERT OR IGNORE INTO race_members (code, discord_id, name, joined_at)
     SELECT ?, ?, ?, ? WHERE (SELECT COUNT(*) FROM race_members WHERE code = ?) < ?`)
    .bind(code, user.discord_id, name, now(), code, MAX_MEMBERS).run();
  return done.meta.changes ? "" : `That race is full (${MAX_MEMBERS} players).`;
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

export async function races(action, request, env) {
  const user = await discordUser(env, (request.headers.get("Authorization") || "").replace(/^Bearer\s+/i, "").trim());
  if (!user) return out({ error: "Sign in with Discord first (Settings)." }, 401);
  let body;
  try { body = await request.json(); } catch (_) { return out({ error: "bad json" }, 400); }
  if (!body || typeof body !== "object") return out({ error: "bad json" }, 400);
  const problem = await ACTIONS[action](env, user, clean(user.name, 40) || "Player", body);
  if (problem) return out({ error: problem }, 400);
  return out({ now: now(), races: await racesOf(env, user.discord_id) });
}
