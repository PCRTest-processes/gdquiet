// Staff in the app (cloudflare/src/staff.js), run under Node: D1 is SQLite (cloudflare/schema.sql),
// Supabase (sign-in tokens) and Discord (the server's roles) are fakes.
// Run by tests/test_known_problems.py; prints "ok" or exits non-zero.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { DatabaseSync } from "node:sqlite";

const ROOT = new URL("../cloudflare/", import.meta.url);
const worker = (await import(new URL("src/index.js", ROOT))).default;
const staff = await import(new URL("src/staff.js", ROOT));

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
const env = { DB: { prepare: (sql) => stmt(sql) }, DISCORD_BOT_TOKEN: "bot", DISCORD_GUILD_ID: "555555",
              SUPABASE_URL: "https://proj.supabase.co", SUPABASE_KEY: "sb_publishable_x" };
const ctx = { waitUntil() {} };

// Sign-in tokens -> Discord accounts; Discord members and roles.
const TOKENS = { "tok-staff": "910000000000000001", "tok-member": "910000000000000002", "tok-dev": "910000000000000003", "tok-stranger": "910000000000000004" };
const MEMBERS = { "910000000000000001": ["801"], "910000000000000002": ["805"], "910000000000000003": ["802"] };   // 1004 isn't in the server
const ROLES = [{ id: "801", name: "Staff" }, { id: "802", name: "Developer" }, { id: "805", name: "Updates" }];
let supabaseCalls = 0;
globalThis.fetch = async (url, init = {}) => {
  url = String(url);
  if (url === "https://proj.supabase.co/auth/v1/user") {
    supabaseCalls += 1;
    assert.equal(init.headers.apikey, "sb_publishable_x");
    const tok = (init.headers.Authorization || "").replace("Bearer ", "");
    if (tok === "tok-claimer") {
      // An account without a Discord sign-in that wrote a staff member's id into its own metadata.
      return Response.json({ id: "uuid-x", user_metadata: { provider_id: "910000000000000001", sub: "910000000000000001" }, identities: [] });
    }
    const id = TOKENS[tok];
    if (!id) return new Response('{"msg":"invalid JWT"}', { status: 401 });
    return Response.json({ id: "uuid-" + id, user_metadata: { full_name: "player" + id, provider_id: id },
                           identities: [{ provider: "discord", identity_data: { sub: id, provider_id: id } }] });
  }
  const path = url.replace("https://discord.com/api/v10", "");
  if (path === "/guilds/555555/roles") return Response.json(ROLES);
  const m = /^\/guilds\/555555\/members\/(\d+)$/.exec(path);
  if (m) return MEMBERS[m[1]] ? Response.json({ user: { id: m[1] }, roles: MEMBERS[m[1]] }) : new Response('{"code":10007}', { status: 404 });
  throw new Error("unexpected fetch " + url);
};
const me = (token) => worker.fetch(new Request("https://x/v1/staff/me", { headers: token ? { Authorization: "Bearer " + token } : {} }), env, ctx);
const vote = (token, body) => worker.fetch(new Request("https://x/v1/addons/confidence/staff", { method: "POST", body: JSON.stringify(body),
  headers: { Authorization: "Bearer " + token } }), env, ctx);

// ---- who's staff
assert.equal((await me("")).status, 401);
assert.equal((await me("tok-bad")).status, 401);
let r = await (await me("tok-staff")).json();
assert.deepEqual([r.staff, r.developer, r.member, r.discord_id, r.name], [true, false, true, "910000000000000001", "player910000000000000001"]);
r = await (await me("tok-member")).json();
assert.deepEqual([r.staff, r.member], [false, true]);
r = await (await me("tok-dev")).json();
assert.deepEqual([r.staff, r.developer], [true, true], "the Developer role counts as staff");
r = await (await me("tok-stranger")).json();
assert.deepEqual([r.staff, r.member], [false, false], "not in the server: not staff");
// Kept a few minutes: asking again doesn't ask Supabase again.
const before = supabaseCalls;
await me("tok-staff");
assert.equal(supabaseCalls, before);

// user_metadata is the user's own to write: an id there isn't a Discord account.
assert.equal((await me("tok-claimer")).status, 401);
assert.equal((await vote("tok-claimer", { addon: "lights" })).status, 401);

// ---- staff confidence: 1 each, only staff
assert.equal((await vote("tok-member", { addon: "lights", version: "1.0.2" })).status, 403);
assert.equal((await vote("tok-bad", { addon: "lights" })).status, 401);
assert.equal((await vote("tok-staff", { addon: "../x" })).status, 400);
let c = await (await vote("tok-staff", { addon: "lights", version: "1.0.2" })).json();
assert.equal(c.addons.lights.total, 1);
assert.deepEqual(c.addons.lights.votes.map((v) => [v.staff, v.weight]), [["discord:910000000000000001", 1]]);
c = await (await vote("tok-staff", { addon: "lights", version: "1.0.3" })).json();
assert.equal(c.addons.lights.total, 1, "voting again doesn't count twice");
c = await (await vote("tok-dev", { addon: "lights" })).json();
assert.equal(c.addons.lights.total, 2);
assert.deepEqual(c.addons.lights.votes.map((v) => v.staff), ["discord:910000000000000003"], "a voter only gets their own vote back");

// Who voted stays private: everyone gets the counts, a signed-in viewer only their own vote.
const read = (token) => worker.fetch(new Request("https://x/v1/addons/confidence", { headers: token ? { Authorization: "Bearer " + token } : {} }), env, ctx);
let pub = await read();
let text = await pub.text();
assert.equal(JSON.parse(text).addons.lights.total, 2);
assert.deepEqual(JSON.parse(text).addons.lights.votes, [], "no one's votes for everyone");
assert.ok(!text.includes("9100000000000000"), "no Discord ids for everyone");
assert.match(pub.headers.get("Cache-Control"), /public/);
pub = await read("tok-staff");
assert.deepEqual((await pub.json()).addons.lights.votes.map((v) => v.staff), ["discord:910000000000000001"], "your own vote");
assert.match(pub.headers.get("Cache-Control"), /private/);
assert.deepEqual((await (await read("tok-bad")).json()).addons.lights.votes, [], "a bad sign-in sees what everyone sees");

c = await (await vote("tok-staff", { addon: "lights", confident: false })).json();
assert.equal(c.addons.lights.total, 1, "taken back");
assert.deepEqual(c.addons.lights.votes, [], "taken back");

// ---- the role is checked each time (after the few minutes)
MEMBERS["910000000000000001"] = ["805"];   // Staff taken away
staff.forgetStaffCache();
assert.equal((await vote("tok-staff", { addon: "lights" })).status, 403);

console.log("ok");
