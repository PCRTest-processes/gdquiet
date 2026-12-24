// Online save backups (cloudflare/src/saves.js), a perk for boosting the GD Quiet Discord, run under
// Node: D1 is SQLite, R2 a Map, Supabase and Discord fakes. Run by tests/test_known_problems.py.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { DatabaseSync } from "node:sqlite";

const ROOT = new URL("../cloudflare/", import.meta.url);
const worker = (await import(new URL("src/index.js", ROOT))).default;
const staff = await import(new URL("src/staff.js", ROOT));
const saves = await import(new URL("src/saves.js", ROOT));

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
  FILES: { put: async (k, v) => { r2.set(k, new Uint8Array(v)); }, get: async (k) => (r2.has(k) ? { body: r2.get(k) } : null), delete: async (k) => { r2.delete(k); } },
  DISCORD_BOT_TOKEN: "bot", DISCORD_GUILD_ID: "555555", SUPABASE_URL: "https://proj.supabase.co", SUPABASE_KEY: "k",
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
  const m = /^\/guilds\/555555\/members\/(\d+)$/.exec(path);
  if (m) return MEMBERS[m[1]] ? Response.json(MEMBERS[m[1]]) : new Response("{}", { status: 404 });
  throw new Error("unexpected fetch " + url);
};
const call = (method, path, token, body, extra = {}) => worker.fetch(new Request("https://x" + path, { method, body,
  headers: { ...(token ? { Authorization: "Bearer " + token } : {}), ...extra } }), env, ctx);
const zip = (n) => { const b = new Uint8Array(200 + n); b.set([0x50, 0x4b, 3, 4]); return b; };

// The perk: boosting (Discord's premium_since).
let r = await (await call("GET", "/v1/staff/me", "tok-booster")).json();
assert.deepEqual([r.booster, r.perks], [true, ["online_saves"]]);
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
console.log("ok");
