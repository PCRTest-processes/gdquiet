// Online save backups (the Save backup add-on, addons/savebackup): a perk for players supporting
// GD Quiet (boosting the GD Quiet Discord: src/staff.js PERKS). Bearer the app's Supabase sign-in.
//
//   GET    /v1/saves         { allowed, reason, backups: [{ id, at, size, progress }] }   your copies
//   PUT    /v1/saves         one backup (a zip, at most MAX_BYTES; X-Save-Progress: its attempts in all,
//                            which the add-on compares so an emptier save isn't sent by itself);
//                            the newest KEEP are kept, and at most TOTAL_BYTES in all (the oldest go
//                            first), so the storage can't fill up however many players boost
//   GET    /v1/saves/<id>    one of your copies (the zip)
//   DELETE /v1/saves/<id>
//
// The add-on takes the Geometry Dash login out of the save before sending it. The files are in R2
// (saves/<discord id>/<id>.zip), the list in D1 (save_backups). Only sending needs the perk: copies
// already here can always be listed, downloaded and deleted by their owner, perk or not.

import { discordUser, staffStatus } from "./staff.js";

export const MAX_BYTES = 40 * 1024 * 1024;
export const KEEP = 10;
export const TOTAL_BYTES = 150 * 1024 * 1024;
const ID = /^[0-9a-f-]{36}$/;

const now = () => Math.floor(Date.now() / 1000);
const out = (body, status = 200) => new Response(JSON.stringify(body), {
  status, headers: { "Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store" } });
const key = (discordId, id) => `saves/${discordId}/${id}.zip`;

async function sha256(buf) {
  const bytes = await crypto.subtle.digest("SHA-256", buf);
  return [...new Uint8Array(bytes)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

async function list(env, discordId) {
  const { results } = await env.DB.prepare("SELECT id, at, size, progress FROM save_backups WHERE discord_id = ? ORDER BY at DESC, id DESC").bind(discordId).all();
  return results || [];
}

export async function saves(id, request, env) {
  const user = await discordUser(env, (request.headers.get("Authorization") || "").replace(/^Bearer\s+/i, "").trim());
  if (!user) return out({ error: "Sign in with Discord first (Settings › Discord account)." }, 401);
  const method = request.method;
  if (!id && method === "GET") {
    const who = await staffStatus(env, user.discord_id);
    const allowed = (who.perks || []).includes("online_saves");
    return out({ allowed, reason: allowed ? "" : who.member ? "Online copies are a perk for boosting the GD Quiet Discord." : "Join the GD Quiet Discord and boost it to keep copies online.",
                 backups: await list(env, user.discord_id) });
  }
  if (!id && method === "PUT") {
    const who = await staffStatus(env, user.discord_id);
    if (!(who.perks || []).includes("online_saves")) return out({ error: "Online copies are a perk for boosting the GD Quiet Discord." }, 403);
    const size = Number(request.headers.get("Content-Length") || 0);
    if (size > MAX_BYTES) return out({ error: "That backup is too big to keep online." }, 413);
    const body = await request.arrayBuffer();
    const head = new Uint8Array(body.slice(0, 4));
    if (body.byteLength < 100 || body.byteLength > MAX_BYTES || head[0] !== 0x50 || head[1] !== 0x4b || head[2] !== 3 || head[3] !== 4) {
      return out({ error: "That isn't a backup." }, 400);
    }
    const bid = crypto.randomUUID();
    await env.FILES.put(key(user.discord_id, bid), body, { httpMetadata: { contentType: "application/zip" } });
    const progress = Math.max(0, Math.min(1e12, Math.floor(Number(request.headers.get("X-Save-Progress")) || 0)));
    await env.DB.prepare("INSERT INTO save_backups (id, discord_id, at, size, sha256, progress) VALUES (?, ?, ?, ?, ?, ?)")
      .bind(bid, user.discord_id, now(), body.byteLength, await sha256(body), progress).run();
    // The newest KEEP stay, within TOTAL_BYTES (the new one always does).
    let total = 0;
    const mine = await list(env, user.discord_id);
    for (const [i, b] of mine.entries()) {
      total += b.size;
      if (i === 0 || (i < KEEP && total <= TOTAL_BYTES)) continue;
      await env.FILES.delete(key(user.discord_id, b.id));
      await env.DB.prepare("DELETE FROM save_backups WHERE id = ? AND discord_id = ?").bind(b.id, user.discord_id).run();
    }
    return out({ ok: true, id: bid, backups: await list(env, user.discord_id) });
  }
  if (!id || !ID.test(id)) return out({ error: "not found" }, 404);
  const row = await env.DB.prepare("SELECT id FROM save_backups WHERE id = ? AND discord_id = ?").bind(id, user.discord_id).first();
  if (!row) return out({ error: "That copy wasn't found." }, 404);
  if (method === "GET") {
    const obj = await env.FILES.get(key(user.discord_id, id));
    if (!obj) return out({ error: "That copy wasn't found." }, 404);
    return new Response(obj.body, { headers: { "Content-Type": "application/zip", "Cache-Control": "no-store" } });
  }
  if (method === "DELETE") {
    await env.FILES.delete(key(user.discord_id, id));
    await env.DB.prepare("DELETE FROM save_backups WHERE id = ? AND discord_id = ?").bind(id, user.discord_id).run();
    return out({ ok: true, backups: await list(env, user.discord_id) });
  }
  return out({ error: "not found" }, 404);
}
