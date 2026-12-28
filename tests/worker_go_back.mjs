// Going back to an older version (src/go_back.js), run under Node: the newest version held back, and the
// one to go back to offered instead. Run by tests/test_cloudflare.py; prints "ok" or exits non-zero.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { DatabaseSync } from "node:sqlite";

const ROOT = new URL("../cloudflare/", import.meta.url);
const worker = (await import(new URL("src/index.js", ROOT))).default;
const sqlite = new DatabaseSync(":memory:");
sqlite.exec(readFileSync(new URL("schema.sql", ROOT), "utf8"));
const stmt = (sql, args = []) => ({
  bind: (...a) => stmt(sql, a),
  first: async () => sqlite.prepare(sql).get(...args) ?? null,
  all: async () => ({ results: sqlite.prepare(sql).all(...args) }),
  run: async () => ({ meta: { changes: sqlite.prepare(sql).run(...args).changes } }),
});
globalThis.caches = { default: { match: async () => undefined, put: async () => {} } };
globalThis.fetch = async () => { throw new Error("no network in this test"); };
const env = { ADMIN_KEY: "k3y", DB: { prepare: (sql) => stmt(sql), batch: async (all) => { for (const x of all) await x.run(); } }, FILES: { get: async () => null, head: async () => ({}), put: async () => {} } };
const rel = (tag, day, name = "GDQuiet-App.zip", more = {}) => ({ tag_name: tag, name: tag, body: "", draft: false, prerelease: false, created_at: `2026-12-${day}T00:00:00Z`,
  assets: [{ name, size: 1, digest: "sha256:" + "a".repeat(64), browser_download_url: `https://github.com/PCRTest-processes/gdquiet/releases/download/${tag}/${name}` }], ...more });
const LIST = [rel("v9.9.9-lights", 23, "GDQuiet-Addon-lights-9.9.9.zip", { prerelease: true }), rel("v8.9.5", 22), rel("v8.9.4", 21), rel("v8.9.3", 20), rel("v8.9.2", 19, "other.zip")];
const put = (list) => { sqlite.exec("DELETE FROM release_cache"); sqlite.prepare("INSERT INTO release_cache (id, at, pushed, body) VALUES (1, ?, 1, ?)").run(Math.floor(Date.now() / 1000), JSON.stringify(list)); };
put(LIST);
const ask = async (path, body, key = "k3y") => {
  const resp = await worker.fetch(new Request("https://api.example" + path, body === undefined ? { headers: { Authorization: `Bearer ${key}` } }
    : { method: "POST", headers: { Authorization: `Bearer ${key}` }, body: typeof body === "string" ? body : JSON.stringify(body) }), env, { waitUntil() {} });
  return [resp.status, await resp.json()];
};
const tags = async (q = "?lite=1&links=2") => (await ask("/v1/releases" + q))[1].map((r) => r.tag_name);
const latest = async () => (await ask("/v1/releases/latest"))[1];

// Nothing approved: everything's offered.
assert.deepEqual(await ask("/v1/admin/go-back"), [200, { on: null, newest: "v8.9.5", held: [] }]);
assert.equal((await latest()).tag_name, "v8.9.5");
// Only with the key, and only a version there is, older than the newest, with the whole app.
assert.equal((await ask("/v1/admin/go-back", undefined, "nope"))[0], 401);
assert.equal((await ask("/v1/admin/go-back", { to: "v8.9.3" }, "nope"))[0], 401);
const F = { from: "v8.9.5" };
for (const bad of ["{", { ...F, to: "v8.9.5" }, { ...F, to: "v8.9.2" }, { ...F, to: "v1.2.3" }, { ...F, to: "v9.9.9-lights" }, F, {}, [],
  { to: "v8.9.3" }, { from: "v8.9.4", to: "v8.9.3" }]) assert.equal((await ask("/v1/admin/go-back", bad))[0], 400, JSON.stringify(bad));
assert.equal(sqlite.prepare("SELECT COUNT(*) AS n FROM go_back").get().n, 0);

// Approved: the broken one, and the one between them, aren't offered; the add-ons still are.
const [status, set] = await ask("/v1/admin/go-back", { from: "v8.9.5", to: "v8.9.3", message: "It doesn't\nunmute." });
assert.equal(status, 200);
assert.deepEqual([set.on.good, set.on.bad, set.on.message], ["v8.9.3", "v8.9.5", "It doesn't unmute."]);
assert.deepEqual(set.held.map((r) => [r.tag_name, r.assets[0].name]), [["v8.9.5", "GDQuiet-App.zip"], ["v8.9.4", "GDQuiet-App.zip"]]);   // (Creator tools still installs them)
assert.deepEqual(await tags(), ["v9.9.9-lights", "v8.9.3", "v8.9.2"]);
assert.deepEqual([(await latest()).tag_name, (await latest()).go_back], ["v8.9.3", { from: "v8.9.5", message: "It doesn't unmute." }]);
assert.deepEqual((await ask("/v1/releases?lite=1"))[1][1].go_back, { from: "v8.9.5", message: "It doesn't unmute." });
assert.equal((await ask("/health"))[1].latest, "v8.9.3");

// Marked as pre-releases on GitHub too: they still count as the newest here, and what's said can be changed.
put(LIST.map((r) => (["v8.9.5", "v8.9.4"].includes(r.tag_name) ? { ...r, prerelease: true } : r)));
assert.equal((await ask("/v1/admin/go-back"))[1].newest, "v8.9.5");
assert.equal((await latest()).tag_name, "v8.9.3");
assert.equal((await ask("/v1/admin/go-back", { from: "v8.9.5", to: "v8.9.3", message: "It doesn't unmute." }))[1].on.bad, "v8.9.5");

// Five players crash on the version they went back to: that's the newest one they can have, so it counts.
sqlite.exec("DELETE FROM crash_alerts");
for (let i = 0; i < 5; i++) {
  const waits = [];
  const r = await worker.fetch(new Request("https://api.example/v1/report", { method: "POST", headers: { "CF-Connecting-IP": `1.2.3.${i}` },
    body: JSON.stringify({ kind: "crash", app_version: "8.9.3", report: "Traceback (most recent call last):\nValueError: made up" }) }), env, { waitUntil: (x) => waits.push(x) });
  assert.equal(r.status, 200);
  await Promise.all(waits);
}
assert.equal(sqlite.prepare("SELECT COUNT(*) AS n FROM crash_alerts WHERE app_version = '8.9.3'").get().n, 1);

// The database doesn't answer for a moment: never "nothing is held back".
const good = env.DB.prepare;
env.DB.prepare = (sql) => { if (/FROM go_back/.test(sql)) throw new Error("D1_ERROR: Network connection lost."); return good(sql); };
for (const path of ["/v1/admin/go-back", "/v1/releases", "/v1/releases/latest"]) assert.ok((await ask(path))[0] >= 500, path);
env.DB.prepare = good;

// The fix comes out: everyone gets it, with this still on.
put([rel("v8.9.6", 24), ...LIST]);
assert.equal((await latest()).tag_name, "v8.9.6");
assert.equal((await latest()).go_back, undefined);
// Approved from a page loaded before that: the fix is never held back.
const [late, why] = await ask("/v1/admin/go-back", { from: "v8.9.5", to: "v8.9.3", message: "x" });
assert.deepEqual([late, why.error], [400, "v8.9.6 is the newest version now, not v8.9.5"]);
assert.equal((await latest()).tag_name, "v8.9.6");
// What the ones held back changed is in the fix's notes too, though they're pre-releases on GitHub meanwhile.
for (const [tag, pre] of [["v8.9.6", 0], ["v8.9.5", 1], ["v8.9.4", 1], ["v8.9.3", 0], ["v9.0.0-beta.1", 1]]) {
  sqlite.prepare("INSERT OR REPLACE INTO release_notes (tag, prerelease, published_at, notes) VALUES (?, ?, '', ?)").run(tag, pre, "- " + tag);
}
const said = (await ask("/v1/notes?since=8.9.3&until=8.9.6&with_since=1"))[1];
assert.deepEqual(said.map((n) => [n.version, n.prerelease]), [["8.9.6", false], ["8.9.5", false], ["8.9.4", false], ["8.9.3", false]]);
assert.deepEqual(await tags(), ["v8.9.6", "v9.9.9-lights", "v8.9.3", "v8.9.2"]);

// The good one isn't in the list any more: nothing is held back (never an empty list).
put([rel("v8.9.5", 22), rel("v8.9.4", 21)]);
assert.deepEqual(await tags(), ["v8.9.5", "v8.9.4"]);
// Off again.
put(LIST);
assert.deepEqual(await ask("/v1/admin/go-back", { off: true }), [200, { on: null, newest: "v8.9.5", held: [] }]);
assert.equal((await latest()).tag_name, "v8.9.5");
// Without the table (the server before its database): as before.
sqlite.exec("DROP TABLE go_back");
assert.equal((await latest()).tag_name, "v8.9.5");
console.log("ok");
