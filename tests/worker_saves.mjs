// Online save backups (cloudflare/src/saves.js), a perk for boosting the GD Quiet Discord, run under
// Node: D1 is SQLite, R2 a Map, Supabase and Discord fakes. Run by tests/test_known_problems.py.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { DatabaseSync } from "node:sqlite";

const ROOT = new URL("../cloudflare/", import.meta.url);
const worker = (await import(new URL("src/index.js", ROOT))).default;
const staff = await import(new URL("src/staff.js", ROOT));
const saves = await import(new URL("src/saves.js", ROOT));
const historyMod = await import(new URL("src/history.js", ROOT));

const sqlite = new DatabaseSync(":memory:");
sqlite.exec(readFileSync(new URL("schema.sql", ROOT), "utf8"));
function stmt(sql, args = []) {
  return {
    bind: (...a) => stmt(sql, a),
    first: async () => sqlite.prepare(sql).get(...args) ?? null,
    all: async () => ({ results: sqlite.prepare(sql).all(...args) }),
    run: async () => ({ meta: { changes: sqlite.prepare(sql).run(...args).changes } }),
  };
}
const r2 = new Map();
const env = {
  DB: { prepare: (sql) => stmt(sql), batch: async (l) => Promise.all(l.map((s) => s.run())) },
  FILES: { put: async (k, v) => { r2.set(k, typeof v === "string" ? new TextEncoder().encode(v) : new Uint8Array(v)); }, get: async (k) => (r2.has(k) ? { body: r2.get(k) } : null), delete: async (k) => { r2.delete(k); } },
  DISCORD_BOT_TOKEN: "bot", DISCORD_GUILD_ID: "555555", SUPABASE_URL: "https://proj.supabase.co", SUPABASE_KEY: "k", ADMIN_KEY: "admin-key",
};
const ctx = { waitUntil() {} };
const ID = { booster: "940000000000000001", member: "940000000000000002", stranger: "940000000000000003" };
const TOKENS = { "tok-booster": ID.booster, "tok-member": ID.member, "tok-stranger": ID.stranger };
const MEMBERS = { [ID.booster]: { roles: [], premium_since: "2026-12-01T00:00:00Z" }, [ID.member]: { roles: [], premium_since: null } };
globalThis.fetch = async (url, init = {}) => {
  url = String(url);
  if (url.endsWith("/auth/v1/user")) {
    const id = TOKENS[(init.headers.Authorization || "").replace("Bearer ", "")];
    return id ? Response.json({ identities: [{ provider: "discord", identity_data: { sub: id } }] }) : new Response("{}", { status: 401 });
  }
  const path = url.replace("https://discord.com/api/v10", "");
  if (path === "/guilds/555555/roles") return Response.json([{ id: "555555", name: "@everyone" }]);
  if (path.startsWith("/guilds/555555/members/search?query=")) {
    const q = decodeURIComponent(path.split("query=")[1].split("&")[0]);
    return Response.json(q === "toast_player42" ? [{ user: { id: ID.member, username: "toast_player42" } }, { user: { id: "1", username: "toast_player421" } }] : []);
  }
  const m = /^\/guilds\/555555\/members\/(\d+)$/.exec(path);
  if (m) return MEMBERS[m[1]] ? Response.json(MEMBERS[m[1]]) : new Response("{}", { status: 404 });
  throw new Error("unexpected fetch " + url);
};
const call = (method, path, token, body, extra = {}) => worker.fetch(new Request("https://x" + path, { method, body,
  headers: { ...(token ? { Authorization: "Bearer " + token } : {}), ...extra } }), env, ctx);
const zip = (n) => { const b = new Uint8Array(200 + n); b.set([0x50, 0x4b, 3, 4]); return b; };

// The perk: boosting (Discord's premium_since).
let r = await (await call("GET", "/v1/staff/me", "tok-booster")).json();
assert.deepEqual([r.booster, r.perks], [true, staff.PERKS]);
r = await (await call("GET", "/v1/staff/me", "tok-member")).json();
assert.deepEqual([r.booster, r.perks], [false, []]);

assert.equal((await call("GET", "/v1/saves")).status, 401);
r = await (await call("GET", "/v1/saves", "tok-member")).json();
assert.equal(r.allowed, false);
assert.match(r.reason, /perk for boosting/);
assert.equal((await call("PUT", "/v1/saves", "tok-member", zip(1))).status, 403, "sending needs the perk");
r = await (await call("GET", "/v1/saves", "tok-stranger")).json();
assert.match(r.reason, /Join the GD Quiet Discord/);

assert.equal((await call("PUT", "/v1/saves", "tok-booster", new Uint8Array(500))).status, 400, "not a zip");
const ids = [];
for (let i = 0; i < saves.KEEP + 2; i++) {
  r = await (await call("PUT", "/v1/saves", "tok-booster", zip(i), { "X-Save-Progress": String(100 * i) })).json();
  assert.equal(r.ok, true);
  ids.push(r.id);
  sqlite.prepare("UPDATE save_backups SET at = ? WHERE id = ?").run(1000 + i, r.id);   // (in order)
}
r = await (await call("GET", "/v1/saves", "tok-booster")).json();
assert.equal(r.backups.length, saves.KEEP, "the newest 10 kept");
assert.deepEqual(r.backups.map((b) => b.progress), Array.from({ length: saves.KEEP }, (_, j) => 100 * (saves.KEEP + 1 - j)), "each with its progress, for the add-on to compare");
assert.equal(r2.size, saves.KEEP, "and only theirs in R2");
const newest = r.backups[0].id;
const got = await call("GET", `/v1/saves/${newest}`, "tok-booster");
assert.equal(got.headers.get("Content-Type"), "application/zip");
assert.equal((await got.arrayBuffer()).byteLength, 200 + saves.KEEP + 1, "the newest one");
assert.equal((await call("GET", `/v1/saves/${newest}`, "tok-member")).status, 404, "nobody else's");
assert.equal((await call("DELETE", `/v1/saves/${newest}`, "tok-member")).status, 404);
// Not boosting any more: what's there can still be downloaded and deleted.
MEMBERS[ID.booster].premium_since = null;
staff.forgetStaffCache();
assert.equal((await call("PUT", "/v1/saves", "tok-booster", zip(1))).status, 403);
assert.equal((await call("GET", `/v1/saves/${newest}`, "tok-booster")).status, 200);
r = await (await call("DELETE", `/v1/saves/${newest}`, "tok-booster")).json();
assert.equal(r.backups.length, saves.KEEP - 1);
assert.equal((await call("GET", "/v1/saves/not-an-id", "tok-booster")).status, 404);
// At most 150 MB in all: big copies push the oldest out, however few there are.
MEMBERS[ID.booster].premium_since = "2026-12-01T00:00:00Z";
staff.forgetStaffCache();
const big = () => { const b = new Uint8Array(35 * 1024 * 1024); b.set([0x50, 0x4b, 3, 4]); return b; };
for (let i = 0; i < 5; i++) {
  r = await (await call("PUT", "/v1/saves", "tok-booster", big())).json();
  assert.equal(r.ok, true);
  sqlite.prepare("UPDATE save_backups SET at = ? WHERE id = ?").run(5000 + i, r.id);
}
r = await (await call("GET", "/v1/saves", "tok-booster")).json();
const total = r.backups.reduce((n, b) => n + b.size, 0);
assert.ok(total <= saves.TOTAL_BYTES, `kept within the cap (${total})`);
assert.equal(r.backups.filter((b) => b.size > 1000).length, 4, "four 35 MB copies fit, the small old ones went first");
assert.equal(r2.size, r.backups.length, "and R2 holds only those");
// ---- levels and settings history (the history perk)
MEMBERS[ID.booster].premium_since = "2026-12-01T00:00:00Z";
staff.forgetStaffCache();
const hist = (method, path, tok, body) => worker.fetch(new Request("https://x/v1/history/" + path, { method,
  body: body === undefined ? undefined : JSON.stringify(body), headers: { Authorization: `Bearer ${tok}` } }), env, ctx);
assert.equal((await hist("PUT", "levels", "tok-member", { data: { a: 1 } })).status, 403, "sending needs the perk");
assert.equal((await hist("PUT", "nothing", "tok-booster", { data: {} })).status, 404);
assert.equal((await hist("PUT", "settings", "tok-booster", { data: [1, 2] })).status, 400);
for (let i = 0; i < historyMod.KEEP.settings + 2; i++) {
  r = await (await hist("PUT", "settings", "tok-booster", { data: { theme: "dark", n: i }, app_version: "8.6.3" })).json();
  assert.equal(r.kept, true);
  sqlite.prepare("UPDATE history_snapshots SET at = ? WHERE id = ?").run(9000 + i, r.id);
}
r = await (await hist("PUT", "settings", "tok-booster", { data: { theme: "dark", n: historyMod.KEEP.settings + 1 } })).json();
assert.equal(r.kept, false, "the same as the newest: not kept again");
r = await (await hist("GET", "settings", "tok-booster")).json();
assert.equal(r.allowed, true);
assert.equal(r.items.length, historyMod.KEEP.settings, "the newest 10");
assert.ok(!("sha256" in r.items[0]));
const snap = await (await hist("GET", `settings/${r.items[0].id}`, "tok-booster")).json();
assert.deepEqual([snap.data.n, snap.app_version], [historyMod.KEEP.settings + 1, "8.6.3"]);
assert.equal((await hist("GET", `settings/${r.items[0].id}`, "tok-member")).status, 404, "nobody else's");
assert.equal((await hist("GET", `levels/${r.items[0].id}`, "tok-booster")).status, 404, "by its kind");
r = await (await hist("GET", "levels", "tok-member")).json();
assert.deepEqual([r.allowed, r.items], [false, []]);

// ---- the perks given without boosting: by username, only with the admin key, and taken back the same way
const perks = (key, body) => worker.fetch(new Request("https://x/v1/admin/perks", { method: body ? "POST" : "GET",
  body: body ? JSON.stringify(body) : undefined, headers: { Authorization: `Bearer ${key}` } }), env, ctx);
assert.equal((await perks("nope", { username: "toast_player42" })).status, 401);
assert.equal((await perks("tok-member", { username: "toast_player42" })).status, 401, "a sign-in isn't the admin key");
assert.equal((await perks("admin-key", { username: "nobody_here" })).status, 404);
r = await (await perks("admin-key", { username: "@Toast_Player42" })).json();
assert.deepEqual(r, { ok: true, discord_id: ID.member, gifted: true }, "the exact username, not a longer one");
r = await (await call("GET", "/v1/staff/me", "tok-member")).json();
assert.deepEqual([r.booster, r.gifted, r.perks], [false, true, staff.PERKS], "the perks, without boosting");
assert.equal((await call("PUT", "/v1/saves", "tok-member", zip(1))).status, 200, "online copies work");
assert.deepEqual((await (await perks("admin-key")).json()).grants.map((g) => g.discord_id), [ID.member]);
await perks("admin-key", { discord_id: ID.member, remove: true });
r = await (await call("GET", "/v1/staff/me", "tok-member")).json();
assert.deepEqual([r.gifted, r.perks], [false, []], "taken back");

console.log("ok");
