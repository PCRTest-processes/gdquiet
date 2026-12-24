// /v1/addons/confidence and /v1/admin/addons/confidence on the Cloudflare helper, under Node:
// D1 is SQLite (node:sqlite, with cloudflare/schema.sql). Run by tests/test_addons_tab.py;
// prints "ok" or exits non-zero.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { DatabaseSync } from "node:sqlite";

const ROOT = new URL("../cloudflare/", import.meta.url);
const mod = await import(new URL("src/index.js", ROOT));
const worker = mod.default;

const sqlite = new DatabaseSync(":memory:");
sqlite.exec(readFileSync(new URL("schema.sql", ROOT), "utf8"));
function stmt(sql, args = []) {
  return {
    sql,
    bind: (...a) => stmt(sql, a),
    first: async () => sqlite.prepare(sql).get(...args) ?? null,
    all: async () => ({ results: sqlite.prepare(sql).all(...args) }),
    run: async () => ({ meta: { changes: sqlite.prepare(sql).run(...args).changes } }),
  };
}
const env = { DB: { prepare: (sql) => stmt(sql) }, ADMIN_KEY: "k".repeat(40) };
const call = async (path, init = {}) => worker.fetch(new Request(`https://x${path}`, init), env, { waitUntil() {} });
const post = (body, key = env.ADMIN_KEY) => call("/v1/admin/addons/confidence", {
  method: "POST", headers: { Authorization: `Bearer ${key}`, "Content-Type": "application/json" }, body: JSON.stringify(body) });

let r = await call("/v1/addons/confidence");
assert.deepEqual(await r.json(), { needed: 3, addons: {}, tests: {} });

// Only with the admin key.
r = await post({ addon: "lights", confident: true }, "wrong");
assert.equal(r.status, 401);

// The owner counts as three staff: that's the step passed on its own.
r = await post({ addon: "lights", staff: "owner", confident: true, version: "1.0.1" });
let body = await r.json();
assert.equal(body.addons.lights.total, 3);
assert.equal(body.addons.lights.votes[0].version, "1.0.1");

// A staff member (for later) counts as one; taking it back removes it.
await post({ addon: "voice", staff: "helper-1", confident: true });
body = await (await post({ addon: "voice", staff: "helper-2", confident: true })).json();
assert.equal(body.addons.voice.total, 2);
body = await (await post({ addon: "voice", staff: "helper-1", confident: false })).json();
assert.equal(body.addons.voice.total, 1);

// Giving it again doesn't count twice.
body = await (await post({ addon: "lights", staff: "owner", confident: true, version: "1.0.2" })).json();
assert.equal(body.addons.lights.total, 3);
assert.equal(body.addons.lights.votes[0].version, "1.0.2");

// Nonsense is turned down.
assert.equal((await post({ addon: "../x", confident: true })).status, 400);
assert.equal((await post({ addon: "lights", staff: "Bad Name!", confident: true })).status, 400);

// Everyone can read it (cached a minute): the counts and the owner's vote, not who else voted.
r = await call("/v1/addons/confidence");
assert.match(r.headers.get("Cache-Control"), /max-age=60/);
body = await r.json();
assert.deepEqual(body.addons.lights.votes.map((v) => v.staff), ["owner"]);
assert.equal(body.addons.voice.total, 1);
assert.deepEqual(body.addons.voice.votes, [], "who voted stays private");
console.log("ok");
