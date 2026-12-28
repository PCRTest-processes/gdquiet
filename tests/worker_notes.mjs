// Patch notes kept in D1 for every version, and /v1/notes, run under Node (D1 is
// node:sqlite with cloudflare/schema.sql). Run by tests/test_cloudflare.py; prints "ok".
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { DatabaseSync } from "node:sqlite";

const ROOT = new URL("../cloudflare/", import.meta.url);
const worker = (await import(new URL("src/index.js", ROOT))).default;

const sqlite = new DatabaseSync(":memory:");
sqlite.exec(readFileSync(new URL("schema.sql", ROOT), "utf8"));
let writes = 0;
function stmt(sql, args = []) {
  return {
    bind: (...a) => stmt(sql, a),
    first: async () => sqlite.prepare(sql).get(...args) ?? null,
    all: async () => ({ results: sqlite.prepare(sql).all(...args) }),
    run: async () => { const c = sqlite.prepare(sql).run(...args).changes; writes += c; return { meta: { changes: c } }; },
  };
}
const env = { DB: { prepare: (sql) => stmt(sql) }, PUBLISH_KEY: "k", FILES: { list: async () => ({ objects: [], truncated: false }), delete: async () => {} } };
globalThis.caches = { default: { match: async () => undefined, put: async () => {} } };
globalThis.fetch = async () => { throw new Error("no network in this test"); };
const ctx = { waitUntil() {} };

const body = (notes, earlier = "") =>
  `### What's New\n\n${notes}\n\n---\n\n### Install GD Quiet\nDownload it.${earlier ? `\n\n---\n\n### Earlier updates\n\n${earlier}` : ""}`;
const release = (tag, notes, extra = {}) => ({ tag_name: tag, name: tag, body: body(notes, "#### v0.1\n- old"), draft: false,
  prerelease: false, created_at: "2026-12-01T00:00:00Z", published_at: "2026-12-01T00:00:00Z", assets: [], ...extra });

async function push(list) {
  const resp = await worker.fetch(new Request("https://api.example/v1/admin/releases", {
    method: "POST", headers: { Authorization: "Bearer k", "Content-Type": "application/json" }, body: JSON.stringify(list),
  }), env, ctx);
  assert.equal(resp.status, 200, await resp.text());
}
async function notes(query = "") {
  const resp = await worker.fetch(new Request(`https://api.example/v1/notes${query}`), env, ctx);
  assert.equal(resp.status, 200);
  return resp.json();
}

await push([release("v7.5.0", "- Five"), release("v7.6.0", "- Six"), release("v7.7.0", "- Seven"),
  release("v7.8.0-beta.1", "- Beta", { prerelease: true }), release("installer", "- not a version")]);
let all = await notes();
assert.deepEqual(all.map((n) => n.version), ["7.7.0", "7.6.0", "7.5.0"]);   // newest first, no betas
assert.equal(all[0].notes, "- Seven");                                          // only its own notes
assert.deepEqual((await notes("?since=7.5.0&until=7.7.0")).map((n) => n.version), ["7.7.0", "7.6.0"]);
assert.deepEqual((await notes("?since=7.6.0&betas=1")).map((n) => n.version), ["7.8.0-beta.1", "7.7.0"]);

// with_since=1: the version you have too, at the end (so GD Quiet can tell none are missing).
assert.deepEqual((await notes("?since=7.5.0&until=7.7.0&with_since=1")).map((n) => n.version), ["7.7.0", "7.6.0", "7.5.0"]);
// Kept for good: a later list without the old versions doesn't remove their notes,
// and pushing the same notes again writes nothing.
await push([release("v7.7.0", "- Seven"), release("v7.9.0", "- Nine")]);
writes = 0;
await push([release("v7.7.0", "- Seven"), release("v7.9.0", "- Nine")]);
const releaseCacheWrites = 1;
assert.equal(writes, releaseCacheWrites);
assert.deepEqual((await notes()).map((n) => n.version), ["7.9.0", "7.7.0", "7.6.0", "7.5.0"]);
// Edited notes are updated.
await push([release("v7.9.0", "- Nine, fixed")]);
assert.equal((await notes("?since=7.8.0"))[0].notes, "- Nine, fixed");

const bad = await worker.fetch(new Request("https://api.example/v1/notes?since=1;drop"), env, ctx);
assert.equal(bad.status, 400);
// A version with no notes is kept too (shown as "No notes for this version"), not left out.
await push([release("v7.6.1", "")]);
const empty = (await notes("?since=7.6.0&until=7.7.0")).find((n) => n.version === "7.6.1");
assert.equal(empty && empty.notes, "");

// What else there is to know about a version goes under its notes (not when it's "None").
const info = (text) => ({ body: `### What's New\n\n- Ten\n\n---\n\n### Install GD Quiet\nDownload it.\n\n### Additional information\n\n${text}\n\n<!-- gdquiet-site {"terms": []} -->` });
await push([release("v8.0.0", "", info("- **New tab:** Replay.\n- **New installer:** yours keeps working.")), release("v8.0.1", "", info("None"))]);
assert.deepEqual((await notes("?since=7.9.0")).map((n) => n.notes),
  ["- Ten", "- Ten\n\n**Additional information**\n- **New tab:** Replay.\n- **New installer:** yours keeps working."]);

console.log("ok");
