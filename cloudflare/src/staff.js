// Staff in the app: someone with the Staff role (or Developer) in the GD Quiet Discord server is
// staff in GD Quiet too. The app sends its Supabase sign-in token; Supabase says which Discord
// account it belongs to, and the bot asks Discord whether that member has the role.
//
//   GET  /v1/staff/me                  { staff, developer, beta_tester, member, booster, perks, roles, ... } } Bearer the app's
//   POST /v1/addons/confidence/staff   a staff member's confidence in a beta    } Supabase access
//                                      add-on (counts as 1), or taking it back  } token
//
// Settings (wrangler.toml [vars]): SUPABASE_URL and SUPABASE_KEY (the project's publishable
// key, the one the app ships with), DISCORD_GUILD_ID (the GD Quiet server). The bot token is
// the DISCORD_BOT_TOKEN secret.

import { discord } from "./bot.js";

export const STAFF_ROLES = ["Staff", "Developer"];
// Supporting GD Quiet: boosting the GD Quiet server (Discord says since when), the perks given as a gift
// (perk_grants, by the developer through /v1/admin/perks), or a role given for it some other way (a
// "Supporter" role, say for a server subscription later). Supporters get the perks; nothing anyone had
// before is ever taken away for not being one.
// Roles that give the perks are known by their IDs, never their names (anyone who can manage roles
// could make a role with the same name): TEAM_ROLE_IDS, the team's roles (Developer, Staff and Beta
// Tester, as a thank-you; not "gifted": no "you've got the perks" banner or Selected tag, those stay for
// perk_grants), and SUPPORTER_ROLE_IDS, any role given for supporting (a server subscription, say).
// Both in wrangler.toml [vars], comma-separated; GET /v1/admin/roles lists the server's role IDs.
const idSet = (text) => new Set(String(text || "").split(",").map((x) => x.trim()).filter((x) => /^\d{1,25}$/.test(x)));
// The perks: online_saves (Save backup's online copies), history (levels and settings history),
// accent (the app's own accent colour), overlay_styles (the OBS overlay's extra looks), profile_color
// (the /profile card's colour), big_races (bigger Friend races), save_insights (Save backup's "What's in your save").
export const PERKS = ["online_saves", "history", "accent", "overlay_styles", "profile_color", "big_races", "save_insights"];
const CACHE_MS = 5 * 60_000;
const ADDON_ID = /^[a-z][a-z0-9_]{0,39}$/;
const tokenCache = new Map();   // sha256(token) -> { at, user }
const memberCache = new Map();  // discord id -> { at, result }
let rolesCache = { at: 0, list: [] };
let ownerCache = { at: 0, id: "" };

const out = (body, status = 200) => new Response(JSON.stringify(body), {
  status, headers: { "Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store" } });

async function sha256(text) {
  const bytes = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(String(text)));
  return [...new Uint8Array(bytes)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

/** The Discord account behind an app sign-in token (asked from Supabase), or null. */
export async function discordUser(env, token) {
  if (!token || !env.SUPABASE_URL || !env.SUPABASE_KEY) return null;
  const k = await sha256(token);
  const hit = tokenCache.get(k);
  if (hit && Date.now() - hit.at < CACHE_MS) return hit.user;
  const resp = await fetch(`${env.SUPABASE_URL}/auth/v1/user`, {
    headers: { "apikey": env.SUPABASE_KEY, "Authorization": `Bearer ${token}`, "User-Agent": "GDQuiet-API" },
    signal: AbortSignal.timeout(5000),   // (a slow Supabase mustn't hold up the request it's part of)
  });
  if (!resp.ok) return null;
  const u = await resp.json().catch(() => null);
  if (!u) return null;
  // Only the Discord identity Supabase made at the Discord sign-in: user_metadata is the user's
  // own to write (PUT /auth/v1/user), so a provider_id there could claim anyone's Discord account.
  const identity = (u.identities || []).find((i) => i && i.provider === "discord");
  const data = (identity && identity.identity_data) || {};
  const id = String(data.provider_id || data.sub || identity?.id || "");
  if (!/^\d{5,25}$/.test(id)) return null;
  const meta = u.user_metadata || {};
  // (The name others see, in a race or #completions: what Discord gave at the sign-in first;
  // user_metadata is the user's own to edit, so only a fallback.)
  const name = data.custom_claims?.global_name || data.full_name || data.name
    || meta.custom_claims?.global_name || meta.full_name || meta.name || "";
  const user = { discord_id: id, name: String(name).slice(0, 80) };
  tokenCache.set(k, { at: Date.now(), user });
  if (tokenCache.size > 500) tokenCache.delete(tokenCache.keys().next().value);
  return user;
}

/** The GD Quiet server's roles ({ id, name, position, managed }), kept a few minutes. */
export async function guildRoles(env) {
  if (Date.now() - rolesCache.at < CACHE_MS && rolesCache.list.length) return rolesCache.list;
  const list = ((await discord(env, "GET", `/guilds/${env.DISCORD_GUILD_ID}/roles`)) || []).filter((r) => r && r.id);
  rolesCache = { at: Date.now(), list };
  return list;
}

/** The GD Quiet server's owner (an Administrator whatever their roles), kept a few minutes. */
async function guildOwner(env) {
  if (Date.now() - ownerCache.at < CACHE_MS && ownerCache.id) return ownerCache.id;
  const g = await discord(env, "GET", `/guilds/${env.DISCORD_GUILD_ID}`).catch(() => null);
  ownerCache = { at: Date.now(), id: String((g && g.owner_id) || "") };
  return ownerCache.id;
}

/** Whether this Discord account has Staff (or Developer) in the GD Quiet server, and its roles
 *  there (their names, top one first, for the app's account card). */
export async function staffStatus(env, discordId) {
  const hit = memberCache.get(discordId);
  if (hit && Date.now() - hit.at < CACHE_MS) return hit.result;
  let result = { staff: false, developer: false, beta_tester: false, member: false, admin: false, booster: false, gifted: false, perks: [], roles: [] };
  if (env.DISCORD_BOT_TOKEN && env.DISCORD_GUILD_ID) {
    try {
      const [member, roles] = await Promise.all([
        discord(env, "GET", `/guilds/${env.DISCORD_GUILD_ID}/members/${discordId}`),
        guildRoles(env),
      ]);
      const mine = new Set((member && member.roles) || []);
      // (Not @everyone, whose id is the server's, nor the bots' own roles.)
      const held = roles.filter((r) => mine.has(r.id) && r.id !== env.DISCORD_GUILD_ID && !r.managed)
        .sort((a, b) => (b.position || 0) - (a.position || 0));
      const have = new Set(held.map((r) => r.name));
      const booster = Boolean(member && member.premium_since);
      // Administrator: a role with that permission, or owning the server (decides Staff applications).
      let admin = roles.some((r) => mine.has(r.id) && (BigInt(r.permissions || "0") & 0x8n));
      if (!admin) admin = (await guildOwner(env)) === discordId;
      const gifted = Boolean(env.DB && await env.DB.prepare("SELECT 1 AS yes FROM perk_grants WHERE discord_id = ?").bind(discordId).first().catch(() => null));
      const byRole = [...idSet(env.TEAM_ROLE_IDS), ...idSet(env.SUPPORTER_ROLE_IDS)].some((id) => mine.has(id));
      const supporter = booster || gifted || byRole;
      result = { staff: STAFF_ROLES.some((n) => have.has(n)), developer: have.has("Developer"), beta_tester: have.has("Beta Tester"), member: true,
                 admin, booster, gifted, perks: supporter ? PERKS.slice() : [], roles: held.map((r) => String(r.name).slice(0, 60)).slice(0, 25) };
    } catch (err) {
      if (err.status !== 404) throw err;   // (404: not in the server)
    }
  }
  memberCache.set(discordId, { at: Date.now(), result });
  if (memberCache.size > 500) memberCache.delete(memberCache.keys().next().value);
  return result;
}

function bearer(request) {
  return (request.headers.get("Authorization") || "").replace(/^Bearer\s+/i, "").trim();
}

export async function staffMe(request, env) {
  const user = await discordUser(env, bearer(request));
  if (!user) return out({ error: "not signed in" }, 401);
  return out({ ...(await staffStatus(env, user.discord_id)), ...user });
}

/** A staff member's confidence (1 each), kept as staff "discord:<id>" in addon_confidence. */
export async function staffConfidence(request, env, after) {
  const user = await discordUser(env, bearer(request));
  if (!user) return out({ error: "not signed in" }, 401);
  const who = await staffStatus(env, user.discord_id);
  if (!who.staff) return out({ error: "Only staff in the GD Quiet Discord can give confidence." }, 403);
  let body;
  try { body = await request.json(); } catch (_) { return out({ error: "bad json" }, 400); }
  const addon = String(body && body.addon || "");
  if (!ADDON_ID.test(addon)) return out({ error: "bad add-on" }, 400);
  const staff = `discord:${user.discord_id}`;
  if (body.confident === false) {
    await env.DB.prepare("DELETE FROM addon_confidence WHERE addon = ? AND staff = ?").bind(addon, staff).run();
  } else {
    await env.DB.prepare("INSERT INTO addon_confidence (addon, staff, weight, version, updated_at) VALUES (?, ?, 1, ?, ?) " +
      "ON CONFLICT(addon, staff) DO UPDATE SET version = excluded.version, updated_at = excluded.updated_at")
      .bind(addon, staff, String(body.version || "").slice(0, 20), Math.floor(Date.now() / 1000)).run();
  }
  return after(env, user.discord_id);
}

/** POST /v1/admin/perks { username | discord_id, remove } (Bearer ADMIN_KEY, checked by index.js): the
 *  booster perks given to a member without boosting, or taken back. A username is looked up among the
 *  GD Quiet server's members. GET lists who has them. */
export async function adminPerks(request, env) {
  const out2 = (body, status = 200) => out(body, status);
  if (request.method === "GET") {
    const { results } = await env.DB.prepare("SELECT discord_id, granted_at FROM perk_grants ORDER BY granted_at").all();
    return out2({ grants: results || [] });
  }
  let body;
  try { body = await request.json(); } catch (_) { return out2({ error: "bad json" }, 400); }
  let id = /^\d{5,25}$/.test(String(body && body.discord_id || "")) ? String(body.discord_id) : "";
  const username = String(body && body.username || "").trim().toLowerCase().replace(/^@/, "");
  if (!id && /^[a-z0-9_.]{2,32}$/.test(username)) {
    const found = (await discord(env, "GET", `/guilds/${env.DISCORD_GUILD_ID}/members/search?query=${encodeURIComponent(username)}&limit=10`)) || [];
    const m = found.find((x) => x && x.user && String(x.user.username).toLowerCase() === username);
    if (!m) return out2({ error: `Nobody called ${username} is in the GD Quiet server.` }, 404);
    id = String(m.user.id);
  }
  if (!id) return out2({ error: "Give a username or a Discord ID." }, 400);
  if (body.remove === true) {
    await env.DB.prepare("DELETE FROM perk_grants WHERE discord_id = ?").bind(id).run();
  } else {
    await env.DB.prepare("INSERT OR IGNORE INTO perk_grants (discord_id, granted_at) VALUES (?, ?)").bind(id, Math.floor(Date.now() / 1000)).run();
  }
  forgetMember(id);
  return out2({ ok: true, discord_id: id, gifted: body.remove !== true });
}

/** GET /v1/admin/roles (Bearer ADMIN_KEY, checked by index.js): the server's roles and their IDs,
 *  top first, for TEAM_ROLE_IDS and SUPPORTER_ROLE_IDS. */
export async function adminRoles(env) {
  const roles = (await guildRoles(env)).slice().sort((a, b) => (b.position || 0) - (a.position || 0));
  return out({ roles: roles.map((r) => ({ id: String(r.id), name: String(r.name), position: r.position || 0, managed: Boolean(r.managed) })) });
}

/** After the bot changed someone's roles: asked again next time. */
export function forgetMember(discordId) {
  memberCache.delete(discordId);
}

/** (For the tests.) */
export function forgetStaffCache() {
  tokenCache.clear();
  memberCache.clear();
  rolesCache = { at: 0, list: [] };
  ownerCache = { at: 0, id: "" };
}
