// Levels and settings history, a perk for players supporting GD Quiet (src/staff.js PERKS: history).
// GD Quiet sends a snapshot of the player's levels (at most once a day) and of their settings (when
// they change, at most every few hours); the newest KEEP of each are kept here, to go back to.
//
//   GET    /v1/history/<kind>        { allowed, items: [{ id, at, size, app_version }] }   (kind: levels | settings)
//   PUT    /v1/history/<kind>        { data, app_version }   a snapshot (the same as the newest: not kept again)
//   GET    /v1/history/<kind>/<id>   { data, at, app_version }
//
// Bearer the app's Supabase sign-in. Only sending needs the perk: what's here can always be read by
// its owner. The files are in R2 (history/<discord id>/<kind>/<id>.json), the list in D1.

import { discordUser, staffStatus } from "./staff.js";

export const KEEP = { levels: 14, settings: 10 };
export const MAX_BYTES = 5 * 1024 * 1024;
const ID = /^[0-9a-f-]{36}$/;

const now = () => Math.floor(Date.now() / 1000);
const out = (body, status = 200) => new Response(JSON.stringify(body), {
  status, headers: { "Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store" } });
const key = (who, kind, id) => `history/${who}/${kind}/${id}.json`;

async function sha256(text) {
  const bytes = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));
  return [...new Uint8Array(bytes)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

async function list(env, who, kind) {
  const { results } = await env.DB.prepare("SELECT id, at, size, sha256, app_version FROM history_snapshots WHERE discord_id = ? AND kind = ? ORDER BY at DESC, rowid DESC")
    .bind(who, kind).all();
  return results || [];
}

export async function history(kind, id, request, env) {
  if (!KEEP[kind]) return out({ error: "not found" }, 404);
  const user = await discordUser(env, (request.headers.get("Authorization") || "").replace(/^Bearer\s+/i, "").trim());
  if (!user) return out({ error: "Sign in with Discord first (Settings › Discord account)." }, 401);
  const who = user.discord_id;
  if (!id && request.method === "GET") {
    const status = await staffStatus(env, who);
    const allowed = (status.perks || []).includes("history");
    return out({ allowed, items: (await list(env, who, kind)).map(({ sha256: _s, ...rest }) => rest) });
  }
  if (!id && request.method === "PUT") {
    const status = await staffStatus(env, who);
    if (!(status.perks || []).includes("history")) return out({ error: "History is a perk for boosting the GD Quiet Discord." }, 403);
    if (Number(request.headers.get("Content-Length") || 0) > MAX_BYTES) return out({ error: "That's too big to keep." }, 413);
    let body;
    try { body = await request.json(); } catch (_) { return out({ error: "bad json" }, 400); }
    if (!body || typeof body.data !== "object" || body.data === null || Array.isArray(body.data)) return out({ error: "bad snapshot" }, 400);
    const text = JSON.stringify(body.data);
    if (text.length > MAX_BYTES) return out({ error: "That's too big to keep." }, 413);
    const hash = await sha256(text);
    const items = await list(env, who, kind);
    if (items[0] && items[0].sha256 === hash) return out({ ok: true, kept: false });   // (nothing changed since the newest)
    const sid = crypto.randomUUID();
    const version = String(body.app_version || "").slice(0, 20);
    await env.FILES.put(key(who, kind, sid), JSON.stringify({ data: body.data, at: now(), app_version: version }), { httpMetadata: { contentType: "application/json" } });
    await env.DB.prepare("INSERT INTO history_snapshots (id, discord_id, kind, at, size, sha256, app_version) VALUES (?, ?, ?, ?, ?, ?, ?)")
      .bind(sid, who, kind, now(), text.length, hash, version).run();
    for (const old of (await list(env, who, kind)).slice(KEEP[kind])) {
      await env.FILES.delete(key(who, kind, old.id));
      await env.DB.prepare("DELETE FROM history_snapshots WHERE id = ? AND discord_id = ?").bind(old.id, who).run();
    }
    return out({ ok: true, kept: true, id: sid });
  }
  if (id && ID.test(id) && request.method === "GET") {
    const row = await env.DB.prepare("SELECT id FROM history_snapshots WHERE id = ? AND discord_id = ? AND kind = ?").bind(id, who, kind).first();
    const obj = row ? await env.FILES.get(key(who, kind, id)) : null;
    if (!obj) return out({ error: "That snapshot wasn't found." }, 404);
    return new Response(obj.body, { headers: { "Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store" } });
  }
  return out({ error: "not found" }, 404);
}
