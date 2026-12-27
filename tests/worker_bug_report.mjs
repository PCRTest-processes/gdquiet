// "Report a bug" on the Cloudflare helper, run for real under Node: D1 is SQLite
// (node:sqlite, with cloudflare/schema.sql), R2 is a Map, Discord is a stub.
// Run by tests/test_bug_report.py; exits non-zero on the first failed check.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { DatabaseSync } from "node:sqlite";

const ROOT = new URL("../cloudflare/", import.meta.url);
const worker = (await import(new URL("src/index.js", ROOT))).default;
const { imageTypeOf } = await import(new URL("src/index.js", ROOT));

// ---- D1 on SQLite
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
const DB = {
  prepare: (sql) => stmt(sql),
  batch: async (list) => Promise.all(list.map((s) => (/^\s*SELECT/i.test(s.sql) ? s.all() : s.run()))),
};

// ---- R2 as a Map
async function bytesOf(value) {
  if (value instanceof ReadableStream) return new Uint8Array(await new Response(value).arrayBuffer());
  if (typeof value === "string") return new TextEncoder().encode(value);
  return new Uint8Array(value);
}
const store = new Map();
const FILES = {
  async put(key, value, opts = {}) { store.set(key, { bytes: await bytesOf(value), httpMetadata: opts.httpMetadata || {} }); },
  async get(key, opts = {}) {
    const o = store.get(key);
    if (!o) return null;
    const bytes = opts.range ? o.bytes.slice(opts.range.offset, opts.range.offset + opts.range.length) : o.bytes;
    return { body: new Response(bytes).body, httpMetadata: o.httpMetadata, arrayBuffer: async () => bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength) };
  },
  async head(key) { return store.has(key) ? { size: store.get(key).bytes.length } : null; },
  async delete(key) { store.delete(key); },
  async list({ prefix }) { return { objects: [...store.keys()].filter((k) => k.startsWith(prefix)).map((key) => ({ key })), truncated: false }; },
};
globalThis.FixedLengthStream = class { constructor() { const t = new TransformStream(); this.readable = t.readable; this.writable = t.writable; } };

// ---- Discord stub
const posted = [];
globalThis.fetch = async (url, init) => { posted.push({ url, form: init.body }); return Response.json({ id: "555001" }); };

const WEBHOOK = "https://discord.com/api/webhooks/123456/abc-DEF_789";
const baseEnv = { DB, FILES, ADMIN_KEY: "admin-key", REPORT_SALT: "salt", BUG_WEBHOOK_URL: WEBHOOK };
const BASE = "https://gdquiet-api.plugtopower.com";

// Workers' requests keep Content-Length (a fetch Request drops it), so a plain object stands in.
function req(method, path, { body, headers = {}, ip = "1.2.3.4" } = {}) {
  const raw = body === undefined ? undefined : typeof body === "string" || body instanceof Uint8Array ? body : JSON.stringify(body);
  const bytes = raw === undefined ? undefined : typeof raw === "string" ? new TextEncoder().encode(raw) : raw;
  const h = new Headers({ "CF-Connecting-IP": ip, ...headers });
  if (bytes) h.set("Content-Length", String(bytes.length));
  return {
    url: BASE + path, method, headers: h, cf: { country: "CA" },
    body: bytes ? new Response(bytes).body : null,
    text: async () => (bytes ? new TextDecoder().decode(bytes) : ""),
    json: async () => JSON.parse(new TextDecoder().decode(bytes)),
  };
}
async function call(r, env = baseEnv) {
  const waits = [];
  const res = await worker.fetch(r, env, { waitUntil: (p) => waits.push(p) });
  await Promise.all(waits);
  const type = res.headers.get("Content-Type") || "";
  return { status: res.status, body: type.startsWith("application/json") ? await res.json() : new Uint8Array(await res.arrayBuffer()), type };
}

const PNG = new Uint8Array([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a, 1, 2, 3, 4, 5, 6]);
const JPG = new Uint8Array([0xff, 0xd8, 0xff, 0xe0, 9, 9, 9, 9]);
const NOT_IMAGE = new TextEncoder().encode("<html>not an image</html>");

// ---- the file check
assert.equal(imageTypeOf(PNG), "image/png");
assert.equal(imageTypeOf(JPG), "image/jpeg");
assert.equal(imageTypeOf(new TextEncoder().encode("RIFF\0\0\0\0WEBPVP8 ")), "image/webp");
assert.equal(imageTypeOf(new TextEncoder().encode("GIF89a")), "image/gif");
assert.equal(imageTypeOf(NOT_IMAGE), "");

// ---- a report with 2 screenshots
const form = {
  kind: "bug", app_version: "7.2.1", summary: "Spotify doesn't mute at 50% @everyone",
  details: "It stays loud.", steps: "1. Open a level\n2. Pass 50%", often: "every time",
  contact: "player#1", report: "GD Quiet diagnostics\nVersion: 7.2.1", files: 2,
};
let r = await call(req("POST", "/v1/bug", { body: form }));
assert.equal(r.status, 200, JSON.stringify(r.body));
const { ref, token, id } = r.body;
assert.equal(id, ref.slice(0, 8));
assert.match(token, /^[0-9a-f]{48}$/);
assert.equal(r.body.files, 2);
const auth = { Authorization: `Bearer ${token}` };

r = await call(req("PUT", `/v1/bug/${ref}/file/0`, { body: PNG, headers: { ...auth, "Content-Type": "image/png" } }));
assert.equal(r.status, 200, JSON.stringify(r.body));
assert.deepEqual(store.get(`reports/${ref}/0`).bytes, PNG);
// again: kept once
r = await call(req("PUT", `/v1/bug/${ref}/file/0`, { body: PNG, headers: { ...auth, "Content-Type": "image/png" } }));
assert.equal(r.body.stored, "already");
// wrong token, not an image, one more than it said, not an image type, too big
r = await call(req("PUT", `/v1/bug/${ref}/file/1`, { body: JPG, headers: { Authorization: `Bearer ${"0".repeat(48)}`, "Content-Type": "image/jpeg" } }));
assert.equal(r.status, 401);
r = await call(req("PUT", `/v1/bug/${ref}/file/1`, { body: NOT_IMAGE, headers: { ...auth, "Content-Type": "image/png" } }));
assert.equal(r.status, 415);
assert.equal(store.has(`reports/${ref}/1`), false, "a file that isn't an image is deleted");
r = await call(req("PUT", `/v1/bug/${ref}/file/2`, { body: PNG, headers: { ...auth, "Content-Type": "image/png" } }));
assert.equal(r.status, 400);
r = await call(req("PUT", `/v1/bug/${ref}/file/1`, { body: PNG, headers: { ...auth, "Content-Type": "text/html" } }));
assert.equal(r.status, 415);
const big = { ...auth, "Content-Type": "image/png" };
const tooBig = req("PUT", `/v1/bug/${ref}/file/1`, { body: PNG, headers: big });
tooBig.headers.set("Content-Length", String(5 * 1024 * 1024));
r = await call(tooBig);
assert.equal(r.status, 413);
r = await call(req("PUT", `/v1/bug/${ref}/file/1`, { body: JPG, headers: { ...auth, "Content-Type": "image/jpeg" } }));
assert.equal(r.status, 200);

// ---- done: one Discord post with both screenshots and the diagnostics, no pings
r = await call(req("POST", `/v1/bug/${ref}/done`, { headers: auth }));
assert.equal(r.status, 200);
assert.equal(r.body.files, 2);
assert.equal(posted.length, 1);
assert.equal(posted[0].url, `${WEBHOOK}?wait=true`);
assert.deepEqual({ ...sqlite.prepare("SELECT * FROM bug_posts").get() }, { message_id: "555001", report_id: ref, place: "webhook" }, "kept, to delete it once it's resolved");
const payload = JSON.parse(posted[0].form.get("payload_json"));
assert.deepEqual(payload.allowed_mentions, { parse: [] });
const embed = payload.embeds[0];
assert.equal(embed.title, form.summary);
assert.equal(embed.description, "It stays loud.");
assert.equal(embed.url, `${BASE}/admin#report=${id}`);
assert.equal(embed.image.url, "attachment://screenshot-1.png");
assert.deepEqual(payload.attachments.map((a) => a.filename), ["screenshot-1.png", "screenshot-2.jpg", `diagnostics-${id}.txt`]);
const fields = Object.fromEntries(embed.fields.map((f) => [f.name, f.value]));
assert.equal(fields["Version"], "7.2.1");
assert.equal(fields["How often"], "every time");
assert.equal(fields["Diagnostics"], "attached");
assert.equal(fields["Contact"], "player#1");
assert.equal(fields["Screenshots"], "2");
assert.deepEqual(new Uint8Array(await posted[0].form.get("files[0]").arrayBuffer()), PNG);
// a retried "done" doesn't post again
r = await call(req("POST", `/v1/bug/${ref}/done`, { headers: auth }));
assert.equal(r.body.notified, "already");
assert.equal(posted.length, 1);

// ---- the dashboard sees it, with its screenshots
const admin = { Authorization: "Bearer admin-key" };
r = await call(req("GET", `/v1/admin/report/${id}`, { headers: admin }));
assert.equal(r.status, 200);
assert.equal(r.body.files.length, 2);
assert.match(r.body.note, /^Spotify doesn't mute/);
assert.match(r.body.note, /Contact: player#1/);
assert.equal(r.body.report, form.report);
assert.equal(r.body.sender, undefined);
r = await call(req("GET", `/v1/admin/report/${id}/file/0`, { headers: admin }));
assert.equal(r.status, 200);
assert.equal(r.type, "image/png");
assert.deepEqual(r.body, PNG);
r = await call(req("GET", `/v1/admin/report/${id}/file/0`));
assert.equal(r.status, 401);
r = await call(req("GET", "/v1/admin/summary", { headers: admin }));
assert.equal(r.body.reports[0].files, 2);

// ---- without diagnostics, no webhook set: stored, nobody's posted to
const env2 = { ...baseEnv, BUG_WEBHOOK_URL: "" };
r = await call(req("POST", "/v1/bug", { body: { summary: "Crashes on start", report: "", files: 0 }, ip: "5.6.7.8" }), env2);
assert.equal(r.status, 200);
const second = r.body;
r = await call(req("POST", `/v1/bug/${second.ref}/done`, { headers: { Authorization: `Bearer ${second.token}` } }), env2);
assert.equal(r.status, 200);
assert.equal(posted.length, 1);
assert.equal(sqlite.prepare("SELECT notified FROM bug_reports WHERE report_id = ?").get(second.ref).notified, 2);
assert.equal(sqlite.prepare("SELECT report, kind FROM reports WHERE id = ?").get(second.ref).kind, "bug");
assert.match(sqlite.prepare("SELECT report FROM reports WHERE id = ?").get(second.ref).report, /chose not to attach/);

// ---- a webhook that isn't Discord's is never called
r = await call(req("POST", "/v1/bug", { body: { summary: "x y z", files: 0 }, ip: "9.9.9.9" }), { ...baseEnv, BUG_WEBHOOK_URL: "https://evil.example/hook" });
r = await call(req("POST", `/v1/bug/${r.body.ref}/done`, { headers: { Authorization: `Bearer ${r.body.token}` } }), { ...baseEnv, BUG_WEBHOOK_URL: "https://evil.example/hook" });
assert.equal(posted.length, 1);

// ---- the token only works for an hour
sqlite.prepare("UPDATE bug_reports SET created_at = created_at - 7200 WHERE report_id = ?").run(second.ref);
r = await call(req("POST", `/v1/bug/${second.ref}/done`, { headers: { Authorization: `Bearer ${second.token}` } }), env2);
assert.equal(r.status, 401);

// ---- refused: no summary, bad JSON, too many from one address
r = await call(req("POST", "/v1/bug", { body: { summary: "   ", details: "x" }, ip: "7.7.7.7" }));
assert.equal(r.status, 400);
r = await call(req("POST", "/v1/bug", { body: "{not json", ip: "7.7.7.7" }));
assert.equal(r.status, 400);
const statuses = [];
for (let i = 0; i < 6; i++) statuses.push((await call(req("POST", "/v1/bug", { body: { summary: `bug ${i}` }, ip: "8.8.8.8" }))).status);
assert.deepEqual(statuses, [200, 200, 200, 200, 200, 429]);

// Automatic crash reports have a limit of their own: they don't use up the one for reports players write.
const crashes = [];
for (let i = 0; i < 6; i++) crashes.push((await call(req("POST", "/v1/report", { body: { kind: "crash", app_version: "8.5.8", report: `Traceback ${i}` }, ip: "9.9.9.9" }))).status);
assert.deepEqual(crashes, [200, 200, 200, 200, 200, 429]);
assert.equal((await call(req("POST", "/v1/bug", { body: { summary: "after five crashes" }, ip: "9.9.9.9" }))).status, 200);
assert.equal((await call(req("POST", "/v1/report", { body: { kind: "lag", app_version: "8.5.8", report: "slow" }, ip: "9.9.9.9" }))).status, 200);

console.log("ok");
