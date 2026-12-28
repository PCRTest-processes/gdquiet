// /v1/releases after the GitHub account was renamed, run under Node: launchers before
// 7.5.1 only install links under the old name; newer ones ask with links=2.
// Run by tests/test_cloudflare.py; prints "ok" or exits non-zero.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { DatabaseSync } from "node:sqlite";

const ROOT = new URL("../cloudflare/", import.meta.url);
const worker = (await import(new URL("src/index.js", ROOT))).default;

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
globalThis.caches = { default: { match: async () => undefined, put: async () => {} } };
globalThis.fetch = async () => { throw new Error("no network in this test"); };

const NEW = "https://github.com/PCRTest-processes/gdquiet/releases/download/";
const OLD = "https://github.com/old-name/gdquiet/releases/download/";
const asset = (tag, base) => ({ name: "GDQuiet-App.zip", size: 1, digest: "sha256:" + "a".repeat(64),
  browser_download_url: `${base}${tag}/GDQuiet-App.zip` });
const release = (tag, base) => ({ tag_name: tag, name: tag, body: "", draft: false, prerelease: false,
  created_at: `2026-12-1${tag.slice(-1)}T00:00:00Z`, assets: [asset(tag, base)] });
// One release synced before the rename, one after.
sqlite.prepare("INSERT INTO release_cache (id, at, pushed, body) VALUES (1, ?, 1, ?)")
  .run(Math.floor(Date.now() / 1000), JSON.stringify([release("v7.5.1", NEW), release("v7.5.0", OLD)]));

async function links(env, query) {
  const ctx = { waitUntil() {} };
  const resp = await worker.fetch(new Request(`https://api.example/v1/releases?per_page=30&lite=1${query}`), env, ctx);
  assert.equal(resp.status, 200);
  return (await resp.json()).map((r) => r.assets[0].browser_download_url);
}
const DB = { prepare: (sql) => stmt(sql) };

// Older launchers: every link in the old form.
assert.deepEqual(await links({ DB, OLD_DOWNLOAD_PREFIX: OLD }, ""),
  [`${OLD}v7.5.1/GDQuiet-App.zip`, `${OLD}v7.5.0/GDQuiet-App.zip`]);
// Newer launchers: every link in the new form.
assert.deepEqual(await links({ DB, OLD_DOWNLOAD_PREFIX: OLD }, "&links=2"),
  [`${NEW}v7.5.1/GDQuiet-App.zip`, `${NEW}v7.5.0/GDQuiet-App.zip`]);
// Without the secret (or a bad one): links as stored.
assert.deepEqual(await links({ DB, OLD_DOWNLOAD_PREFIX: "https://evil.example/" }, ""),
  [`${NEW}v7.5.1/GDQuiet-App.zip`, `${OLD}v7.5.0/GDQuiet-App.zip`]);
// A round of add-on releases after it: the app's newest versions are still in the list.
const many = [...Array(40).keys()].map((i) => ({ ...release(`v1.0.${i % 10}-addon${i}`, NEW), prerelease: true, created_at: "2026-12-20T00:00:00Z" }));
sqlite.prepare("UPDATE release_cache SET body = ?").run(JSON.stringify([...many, release("v7.5.1", NEW), release("v7.5.0", NEW)]));
const got = await links({ DB }, "");
assert.equal(got.length, 32);
assert.deepEqual(got.slice(-2), [`${NEW}v7.5.1/GDQuiet-App.zip`, `${NEW}v7.5.0/GDQuiet-App.zip`]);

// A browser (a web page, or the address opened by hand) never gets a link to where it's built.
sqlite.prepare("UPDATE release_cache SET body = ?").run(JSON.stringify([{ ...release("v7.5.1", NEW), html_url: "https://github.com/x/y/releases/tag/v7.5.1",
  body: "### What's New\n- A thing\n\n[All of it](https://github.com/x/y/compare/a...b) and https://raw.githubusercontent.com/x/y/main/z." }]));
for (const headers of [{ "Sec-Fetch-Mode": "navigate" }, { Origin: "https://plugtopower.com" }]) {
  for (const path of ["/v1/releases", "/v1/releases/latest", "/v1/releases?lite=1&links=2"]) {
    const resp = await worker.fetch(new Request("https://api.example" + path, { headers }), { DB }, { waitUntil() {} });
    const text = await resp.text(), rel = [].concat(JSON.parse(text))[0];
    assert.ok(!/github/i.test(text), path + " " + text);
    assert.deepEqual([rel.tag_name, rel.assets[0].name, /A thing/.test(rel.body)], ["v7.5.1", "GDQuiet-App.zip", !path.includes("lite")]);
    assert.ok(rel.assets[0].mirror_url.startsWith("https://api.example/dl/v7.5.1/"));
  }
}
assert.ok((await (await worker.fetch(new Request("https://api.example/v1/releases/latest"), { DB }, { waitUntil() {} })).json()).assets[0].browser_download_url, "the app still gets it");

// A file that isn't copied yet is passed on, never a redirect that shows where it is.
const FILES = { get: async () => null, head: async () => null, put: async () => {}, delete: async () => {} };
const file = async (method) => worker.fetch(new Request("https://api.example/dl/v7.5.1/GDQuiet-App.zip", { method }), { DB, FILES }, { waitUntil: (p) => p.catch(() => {}) });
assert.equal((await file("GET")).status, 502, "GitHub down: the app falls back by itself");
globalThis.fetch = async (url) => { assert.equal(url, `${NEW}v7.5.1/GDQuiet-App.zip`); return new Response("Z", { headers: { "Content-Length": "1", "X-From": "github.com" } }); };
for (const method of ["GET", "HEAD"]) {
  const resp = await file(method);
  assert.deepEqual([resp.status, resp.headers.get("Location"), resp.headers.get("Content-Length"), await resp.text()], [200, null, "1", method === "GET" ? "Z" : ""]);
  assert.ok(!/github/i.test(JSON.stringify([...resp.headers])));
}
console.log("ok");
