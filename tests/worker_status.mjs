// GET /v1/status on the Cloudflare helper, run under Node: D1 is SQLite (node:sqlite,
// with cloudflare/schema.sql) and the status page's summary.json is a stub.
// Run by tests/test_known_problems.py; prints "ok" or exits non-zero.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { DatabaseSync } from "node:sqlite";

const ROOT = new URL("../cloudflare/", import.meta.url);
const mod = await import(new URL("src/index.js", ROOT));
const worker = mod.default;
const { openIncidents, STATUS_PAGE } = mod;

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
const env = { DB: { prepare: (sql) => stmt(sql) } };

let summary = { page: { status: "HASISSUES" }, activeIncidents: [
  { id: "a", name: "Screen reading mutes early", status: "IDENTIFIED", impact: "DEGRADEDPERFORMANCE",
    url: `${STATUS_PAGE}/abc`, started: "2026-12-13T10:00:00Z" },
  { id: "b", name: "Old one", status: "RESOLVED", impact: "MINOROUTAGE", url: "https://evil.example/x" },
] };
let asked = 0;
globalThis.fetch = async (url) => {
  asked += 1;
  assert.equal(String(url), `${STATUS_PAGE}/summary.json`);
  if (summary === null) return new Response("down", { status: 503 });
  return new Response(JSON.stringify(summary), { headers: { "Content-Type": "application/json" } });
};

sqlite.prepare("INSERT INTO status_flags (component, status, message, updated_at) VALUES (?, ?, ?, ?)")
  .run("screen-reading", "problems", "Mutes a little early. Update to 7.4.1.", 1765620000);

const get = async () => (await worker.fetch(new Request("https://x/v1/status"), env, { waitUntil() {} })).json();
let body = await get();
assert.equal(body.page, STATUS_PAGE);
assert.deepEqual(body.flagged.map((f) => [f.component, f.status, f.message]),
  [["screen-reading", "problems", "Mutes a little early. Update to 7.4.1."]]);
assert.equal(body.incidents.length, 1, "resolved incidents are left out");
assert.equal(body.incidents[0].name, "Screen reading mutes early");
assert.equal(body.incidents[0].status, "IDENTIFIED");
assert.equal(body.incidents[0].url, `${STATUS_PAGE}/abc`);

// Cached for a minute: a second ask doesn't fetch the summary again.
await get();
assert.equal(asked, 1);

// Links that aren't the status page's become the status page.
assert.equal(openIncidents({ activeIncidents: [{ name: "x", status: "INVESTIGATING", url: "https://evil.example/" }] })[0].url, STATUS_PAGE);
// Maintenance shows too; nonsense is ignored.
assert.equal(openIncidents({ activeMaintenances: [{ name: "Server move", status: "INPROGRESS" }] })[0].status, "MAINTENANCE");
assert.deepEqual(openIncidents(null), []);
assert.deepEqual(openIncidents({ activeIncidents: "no" }), []);

console.log("ok");
