// The server's side of the Staff console's `server` command (cloudflare/src/console.js): the list of
// the developer's endpoints is complete, and its jobs run only with the admin key.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { DatabaseSync } from "node:sqlite";

const ROOT = new URL("../cloudflare/", import.meta.url);
const worker = (await import(new URL("src/index.js", ROOT))).default;
const { ENDPOINTS, JOBS } = await import(new URL("src/console.js", ROOT));

const sqlite = new DatabaseSync(":memory:");
sqlite.exec(readFileSync(new URL("schema.sql", ROOT), "utf8"));
const stmt = (sql, args = []) => ({
  bind: (...a) => stmt(sql, a),
  first: async () => sqlite.prepare(sql).get(...args) ?? null,
  all: async () => ({ results: sqlite.prepare(sql).all(...args) }),
  run: async () => ({ meta: { changes: sqlite.prepare(sql).run(...args).changes } }),
});
const env = { DB: { prepare: (sql) => stmt(sql) }, ADMIN_KEY: "admin" };
globalThis.fetch = async (url) => { throw new Error("asked " + url); };
const ask = (method, path, body, key = "admin") => worker.fetch(new Request("https://x" + path, {
  method, headers: key ? { Authorization: `Bearer ${key}` } : {}, ...(body ? { body: JSON.stringify(body) } : {}) }), env, { waitUntil() {} });

// Every /v1/admin path index.js answers is in the list, and nothing else.
const source = readFileSync(new URL("src/index.js", ROOT), "utf8").split("async function route")[1].split("\n}\n")[0];
const inCode = new Set([...source.matchAll(/"(\/v1\/admin[^"]*)"/g)].map((m) => m[1]));
for (const m of source.matchAll(/\^(\\\/v1\\\/admin\S*?)\$\//g)) {
  let n = 0;
  inCode.add(m[1].replaceAll("\\/", "/").replace(/\([^)]*\)/g, () => ["<1>", "<2>"][n++]));
}
const plain = (p) => { let n = 0; return p.replace(/<\w+>/g, () => ["<1>", "<2>"][n++]); };
assert.deepEqual([...new Set(ENDPOINTS.map(([, p]) => plain(p)))].sort(), [...inCode].sort());

for (const key of ["", "wrong"]) {
  assert.equal((await ask("GET", "/v1/admin", null, key)).status, 401);
  assert.equal((await ask("POST", "/v1/admin/run", { job: "tables" }, key)).status, 401);
}
const list = await (await ask("GET", "/v1/admin")).json();
assert.deepEqual(list.jobs.map(([n]) => n), Object.keys(JOBS));
assert.ok(list.jobs.every(([, what]) => what) && list.endpoints.every((e) => e.length === 3 && e[2]));

const ran = await (await ask("POST", "/v1/admin/run", { job: "tables" })).json();
assert.equal(ran.result.bot_incidents, 0);
assert.ok(Object.keys(ran.result).length > 20);
for (const job of ["nope", "constructor", "", null]) assert.equal((await ask("POST", "/v1/admin/run", { job })).status, 400, String(job));
assert.equal((await ask("POST", "/v1/admin/run")).status, 400, "nothing sent");
assert.deepEqual((await (await ask("POST", "/v1/admin/run", { job: "status" })).json()).result, { posted: false }, "no bot token here: nothing to do");

console.log("ok");
